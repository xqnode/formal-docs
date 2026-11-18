"""Minimal comment gate for teaching examples; never executes document code."""

from __future__ import annotations

import ast
import io
import re
import textwrap
import tokenize
from html.parser import HTMLParser


PYTHON = {"python", "python3", "py"}
WEB = {"javascript", "js", "typescript", "ts", "jsx", "tsx", "vue", "html", "css", "scss"}
MIN_CODE_LINES = 20


def explanatory(comment: str) -> bool:
    """Reject empty markers and tool directives; meaning still needs human review."""
    content = comment.strip().strip("#/*<!-> ").strip()
    if re.match(r"^(?:noqa\b|type:\s*ignore|eslint\b|prettier\b|@ts-|coding[:=]|!|TODO\s*$|FIXME\s*$)", content, re.I):
        return False
    return len(re.findall(r"[\w\u4e00-\u9fff]", content)) >= 2


def python_example(code: str) -> tuple[int, bool, bool]:
    """Count nonblank code lines, excluding imports and actual docstrings."""
    code = textwrap.dedent(code)
    ignored = set()
    tree = None
    try:
        tree = ast.parse(code)
    except SyntaxError:
        # The Python syntax gate owns malformed fragments; still scan their comments.
        pass
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                ignored.update(range(node.lineno, node.end_lineno + 1))
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.body
                if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                    ignored.update(range(body[0].lineno, body[0].end_lineno + 1))

    comments, active = [], set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(code).readline):
            if token.type == tokenize.COMMENT:
                comments.append(token.string)
            elif token.type not in {tokenize.ENCODING, tokenize.ENDMARKER, tokenize.INDENT,
                                    tokenize.DEDENT, tokenize.NEWLINE, tokenize.NL}:
                active.update(range(token.start[0], token.end[0] + 1))
    except (tokenize.TokenError, IndentationError):
        pass

    def configuration(node):
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Pass)):
            return True
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return True
        if isinstance(node, ast.ClassDef):
            return not node.decorator_list and all(configuration(part) for part in node.body)
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            return False
        value = node.value
        # Literal settings and declarative schema fields are configuration, not workflow.
        if value is None:
            return True
        try:
            ast.literal_eval(value)
            return True
        except (ValueError, TypeError):
            return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in {
                "Field", "ConfigDict", "mapped_column", "Column", "UniqueConstraint"
            }

    pure_config = tree is not None and all(configuration(node) for node in tree.body)
    return len(active - ignored), any(explanatory(c) for c in comments), pure_config


def mask_javascript(code: str) -> str:
    """Mask literal text without discarding executable ${...}; preserve source offsets."""
    masked = list(code)

    def blank(start, end):
        for pos in range(start, min(end, len(code))):
            if code[pos] != '\n':
                masked[pos] = ' '

    def quoted(start):
        quote, pos = code[start], start + 1
        while pos < len(code):
            if code[pos] == '\\':
                pos += 2
            elif code[pos] == quote:
                pos += 1
                break
            else:
                pos += 1
        blank(start, pos)
        return pos

    def template(start):
        blank(start, start + 1)
        pos = start + 1
        while pos < len(code):
            if code[pos] == '\\':
                blank(pos, pos + 2)
                pos += 2
            elif code[pos] == '`':
                blank(pos, pos + 1)
                return pos + 1
            elif code.startswith('${', pos):
                blank(pos, pos + 2)
                pos = executable(pos + 2, expression=True)
            else:
                blank(pos, pos + 1)
                pos += 1
        return pos

    def executable(pos, expression=False):
        depth = 0
        while pos < len(code):
            if code.startswith('//', pos) or code.startswith('/*', pos):
                multiline = code.startswith('/*', pos)
                end = code.find('*/' if multiline else '\n', pos + 2)
                stop = len(code) if end < 0 else end + (2 if multiline else 0)
                blank(pos, stop)
                pos = stop
            elif code[pos] in '\'"':
                pos = quoted(pos)
            elif code[pos] == '`':
                pos = template(pos)
            elif code[pos] == '/' and (not ''.join(masked[:pos]).strip() or re.search(r'(?:[=(:,!\[{};?&|]|\breturn)\s*$', ''.join(masked[:pos]))):
                literal = re.match(r'/(?:\\.|\[(?:\\.|[^\]\\])*\]|[^/\\\n])+/[a-z]*', code[pos:])
                if literal:
                    blank(pos, pos + literal.end())
                    pos += literal.end()
                else:
                    pos += 1
            elif code[pos] == '{':
                depth += 1
                pos += 1
            elif code[pos] == '}':
                if expression and depth == 0:
                    blank(pos, pos + 1)
                    return pos + 1
                depth -= 1
                pos += 1
            else:
                pos += 1
        return pos

    executable(0)
    return ''.join(masked)


def strip_web(code: str, *, css: bool = False, scss: bool = False) -> tuple[str, list[str]]:
    """Lex JS or CSS without interpreting URLs or quoted data as comments."""
    out, comments, index = [], [], 0
    while index < len(code):
        start = index
        url = re.match(r"url\(", code[index:], re.I) if css else None
        if url:
            # An unquoted CSS URL may contain //; it is data, not a line comment.
            end = re.match(r'url\((?:\\.|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^)"\'\\])*\)', code[index:], re.I)
            if end:
                index += end.end()
                out.append('url("s")' + "\n" * code[start:index].count("\n"))
            else:
                out.append(code[index])
                index += 1
        elif code.startswith("/*", index) or ((not css or scss) and code.startswith("//", index)):
            if code.startswith("/*", index):
                close, width = "*/", 2
            else:
                close, width = "\n", 2
            end = code.find(close, index + width)
            stop = len(code) if end < 0 else end + (0 if close == "\n" else len(close))
            comment = code[index:stop]
            # A JSDoc header alone does not explain the implementation's branches.
            if not comment.startswith("/**"):
                comments.append(comment)
            out.append("\n" * comment.count("\n"))
            index = stop
        elif code[index] in "\"'`":
            quote = code[index]
            index += 1
            while index < len(code):
                if code[index] == "\\":
                    index += 2
                elif code[index] == quote:
                    index += 1
                    break
                else:
                    index += 1
            # Keep a placeholder so string assignments count, but their content does not.
            value = code[start:index]
            marker = "TEMPLATE_EXPR" if quote == "`" and "${" in value else '"s"'
            out.append(marker + "\n" * value.count("\n"))
        elif code[index] == "/" and re.search(r"(?:[=(:,!\[{};?&|]|\breturn)\s*$", "".join(out)):
            # Recognize regex literals before interpreting slash sequences as comments.
            literal = re.match(r"/(?:\\.|\[(?:\\.|[^\]\\])*\]|[^/\\\n])+/[a-z]*", code[index:])
            if literal:
                index += literal.end()
                out.append("REGEX")
            else:
                out.append(code[index])
                index += 1
        else:
            out.append(code[index])
            index += 1

    return "".join(out), comments


def literal_web_config(code: str) -> bool:
    """Only exempt literal settings/imports, never dynamic member access or calls."""
    code = re.sub(
        r'^[ \t]*import\s+(?:[\w$*{},\s]+\s+from\s+)?"s"[ \t]*;?[ \t]*(?=\n|$)',
        '', code, flags=re.M,
    )
    tokens = re.findall(r'"s"|-?\d+(?:\.\d+)?|[A-Za-z_$][\w$]*|[^\s]', code)
    index = 0

    def literal():
        nonlocal index
        if index >= len(tokens):
            return False
        token = tokens[index]
        index += 1
        if token in {'"s"', "true", "false", "null", "undefined"} or re.fullmatch(r"-?\d+(?:\.\d+)?", token):
            return True
        if token not in {"{", "["}:
            return False
        closing = "}" if token == "{" else "]"
        while index < len(tokens) and tokens[index] != closing:
            if token == "{":
                if not re.fullmatch(r'"s"|[A-Za-z_$][\w$]*|\d+', tokens[index]):
                    return False
                index += 1
                if index >= len(tokens) or tokens[index] != ":":
                    return False
                index += 1
            if not literal():
                return False
            if index < len(tokens) and tokens[index] == ",":
                index += 1
            elif index >= len(tokens) or tokens[index] != closing:
                return False
        if index >= len(tokens):
            return False
        index += 1
        return True

    while index < len(tokens):
        if tokens[index] == "export":
            index += 1
        if index < len(tokens) and tokens[index] in {"const", "let", "var"}:
            index += 1
            if index >= len(tokens) or not re.fullmatch(r"[A-Za-z_$][\w$]*", tokens[index]):
                return False
            index += 1
            if index >= len(tokens) or tokens[index] != "=":
                return False
            index += 1
        if not literal():
            return False
        if index < len(tokens) and tokens[index] == ";":
            index += 1
    return True


def markup_example(code: str) -> tuple[str, list[str]]:
    """Parse HTML/Vue text separately from embedded script and style contents."""
    offsets, offset = [], 0
    for line in code.splitlines(keepends=True):
        offsets.append(offset)
        offset += len(line)
    changes, comments = [], []

    class ExampleParser(HTMLParser):
        context = ""

        def position(self):
            line, column = self.getpos()
            return offsets[line - 1] + column

        def handle_starttag(self, tag, attrs):
            if tag in {"script", "style"}:
                self.context = tag

        def handle_endtag(self, tag):
            if tag == self.context:
                self.context = ""

        def handle_comment(self, data):
            start = self.position()
            raw = code[start:start + len(data) + 7]
            comments.append(data)
            changes.append((start, start + len(raw), "\n" * raw.count("\n")))

        def handle_data(self, data):
            if self.context:
                start = self.position()
                stripped, found = strip_web(data, css=self.context == "style")
                comments.extend(found)
                changes.append((start, start + len(data), stripped))

    parser = ExampleParser(convert_charrefs=False)
    parser.feed(code)
    parser.close()
    for start, stop, replacement in sorted(changes, reverse=True):
        code = code[:start] + replacement + code[stop:]
    return code, comments


def web_example(code: str, language: str) -> tuple[int, bool, bool]:
    if language in {"html", "vue"}:
        stripped, comments = markup_example(code)
        pure_config = False
    else:
        stripped, comments = strip_web(code, css=language in {"css", "scss"}, scss=language == "scss")
        pure_config = language not in {"css", "scss"} and literal_web_config(stripped)
    count = sum(bool(line.strip()) for line in stripped.splitlines())
    return count, any(explanatory(c) for c in comments), pure_config


def check_code_comments(lines, markdown_lines):
    """COM201 checks one fenced implementation block at a time."""
    findings, body, language, opening = [], [], "", 0

    def finish():
        if language not in PYTHON | WEB:
            return
        code = "\n".join(body)
        count, has_comment, pure_config = python_example(code) if language in PYTHON else web_example(code, language)
        if count >= MIN_CODE_LINES and not pure_config and not has_comment:
            findings.append(("ERROR", opening, "COM201", f"实现代码块含 {count} 行有效代码但无说明性注释（阈值 {MIN_CODE_LINES}）；补充业务条件、数据来源或异常处理原因。函数用途 docstring 不替代实现注释"))

    for number, line, kind, info in markdown_lines(lines, normalized=True):
        if language and kind not in {"body", "close", "unclosed"}:
            finish()
            language = ""
        if kind == "open":
            body, language, opening = [], info, number
        elif kind == "body":
            body.append(line)
        elif kind in {"close", "unclosed"}:
            finish()
            language = ""
    return findings
