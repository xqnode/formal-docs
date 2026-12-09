#!/usr/bin/env python3
"""formal-docs 自检：机械规则、阅读负担候选与默认交付闸门。

用法：
    python check_notes.py path/to/doc.md [more.md ...]
    python check_notes.py doc.md --config .formal-docs.json
    python check_notes.py doc.md --space        # 强制开启中英文空格检查
    python check_notes.py doc.md --no-space     # 强制关闭配置中的空格检查
    python check_notes.py doc.md --scan-only --reading-report reading.json
    python check_notes.py doc.md --reading-review reading.json

按 ERROR / WARN / INFO 分级输出并带行号；存在 ERROR 时退出码为 1。
阅读候选与开头默认需复核，否则退出码为 1；--scan-only 仅诊断，不表示交付通过。
markdown/md 围栏扫描文风，原始输出和代码围栏跳过文风。阅读负担只是启发式候选；语义、图解是否有效、路径/链接与内容自足性仍需人工判断。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import textwrap
from pathlib import Path

if __package__:
    from . import check_minimal as minimal_gate
    from .code_comments import check_code_comments
    from .code_complexity import check_code_complexity
    from .diagram_variety import check_diagram_variety
    from .doc_complexity import analyze_doc_complexity, check_doc_complexity, format_doc_profile
    from .function_docstrings import check_function_docstrings
    from .evidence_framing import check_evidence_framing
    from .frontend_gates import check_frontend_practices
    from .java_gates import check_java_practices
    from .python_gates import check_python_practices
    from .sql_gates import check_sql_practices
    from .reading_burden import (
        BARE_URL_RE,
        INLINE_LINK_RE,
        PROSE_HTML_TAG_RE,
        REF_LINK_RE,
        _inline_code_ranges,
        _yaml_frontmatter_end,
        analyze as analyze_reading,
        analyze_prose_readability,
        check_burden_gates,
        check_prose_readability,
        document_report,
        normalized_source,
        report_template,
        review_errors,
    )
    from .carry import carry_minimal, carry_reading, summary as carry_summary
else:
    import check_minimal as minimal_gate
    from code_comments import check_code_comments
    from code_complexity import check_code_complexity
    from diagram_variety import check_diagram_variety
    from doc_complexity import analyze_doc_complexity, check_doc_complexity, format_doc_profile
    from function_docstrings import check_function_docstrings
    from evidence_framing import check_evidence_framing
    from frontend_gates import check_frontend_practices
    from java_gates import check_java_practices
    from python_gates import check_python_practices
    from sql_gates import check_sql_practices
    from reading_burden import (
        BARE_URL_RE,
        INLINE_LINK_RE,
        PROSE_HTML_TAG_RE,
        REF_LINK_RE,
        _inline_code_ranges,
        _yaml_frontmatter_end,
        analyze as analyze_reading,
        analyze_prose_readability,
        check_burden_gates,
        check_prose_readability,
        document_report,
        normalized_source,
        report_template,
        review_errors,
    )
    from carry import carry_minimal, carry_reading, summary as carry_summary

# ---- 规则与 Markdown 结构 ---------------------------------------------------

RULES_PATH = Path(__file__).resolve().parents[1] / "references" / "default-rules.json"
DEFAULT_ALLOW = [r"INSERT\s+INTO", r"VALUES\s*\("]
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
HTML_TAG = re.compile(r"<[^>]+>")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
THEMATIC_BREAK = re.compile(r"^ {0,3}(?:(?:\* *){3,}|(?:- *){3,}|(?:_ *){3,})[ \t]*$")
HEADING_2 = re.compile(r"^##\s+(\d+)\.\s")
HEADING_3 = re.compile(r"^###\s+(\d+)\.(\d+)\s")
RAW_BR_TAG = re.compile(r"<br(?=\s|/|>)[^>]*>", re.I)
GFM_TABLE_DIVIDER = re.compile(r"^(?=.*\|)\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
SCREENSHOT_COMMENT_PLACEHOLDER = re.compile(
    r"(?<!等)待(?:补)?截图|(?<!等)待(?:补|配)图|此处(?:截图|配图|补图)|(?:截图|图片)占位"
    r"|(?:TODO|FIXME)\s*[:：]?\s*(?:补?截图|配图)",
    re.I,
)
SCREENSHOT_PROSE_PLACEHOLDER = re.compile(
    r"!\[[^\]\n]*\]\(\s*(?:<>)?\s*\)"
    r"|!\[\s*(?:(?<!等)待(?:补)?截图|此处(?:截图|配图|补图)|待(?:补|配)图)(?:[\s:：|][^\]\n]*)?\]\("
    r"|(?:【|\[|\(|（)\s*(?:(?<!等)待(?:补)?截图|此处(?:截图|配图|补图)|待(?:补|配)图)(?:[\s:：|][^】\]\)）\n]*)?\s*(?:】|\]|\)|）)"
    r"|(?:^|[：:]\s*)(?<!等)待(?:补)?截图(?:\s*(?:[：:|]|S\d+)|$)"
    r"|(?<!等)待补截图",
    re.I,
)


def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


class Finding:
    def __init__(self, level, line, kind, detail):
        self.level, self.line, self.kind, self.detail = level, line, kind, detail


def load_config_with_dir(path_arg, doc_path: Path) -> tuple[dict, Path | None]:
    """Load nearest .formal-docs.json and return (config_dict, config_dir)."""
    if path_arg:
        candidates = [Path(path_arg)]
        if not candidates[0].is_file():
            raise FileNotFoundError(f"显式指定的配置文件不存在：{candidates[0]}")
    else:
        doc_path = doc_path.resolve()
        candidates = [parent / ".formal-docs.json" for parent in [doc_path.parent, *doc_path.parent.parents]]

    for config_path in candidates:
        if not config_path.is_file():
            continue
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                raise ValueError("配置根节点必须是 JSON 对象")
            return config, config_path.resolve().parent
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"配置文件读取失败 {config_path}: {exc}") from exc
    return {}, None


def strip_inline(line: str) -> str:
    return INLINE_CODE.sub("``", line)


def markdown_lines(lines, *, normalized=False):
    """Share fence state across checks, retaining the quote/list containers that opened it."""
    containers = []
    marker_char, marker_length, opening_line = "", 0, 0
    in_paragraph = False
    in_comment_block = False
    for number, raw in enumerate(lines, 1):
        line = raw.expandtabs(4)
        matched = []
        for container in containers:
            kind, width, _ = container
            if kind == "quote":
                prefix = re.match(r"^ {0,3}> ?", line)
                if not prefix:
                    break
                line = line[prefix.end():]
            elif not line.strip():
                line = ""
            elif line.startswith(" " * width):
                line = line[width:]
            else:
                break
            matched.append(container)
        if len(matched) != len(containers):
            # A fenced block cannot continue outside its original container.
            marker_char, marker_length = "", 0
            in_paragraph = False
            in_comment_block = False
        containers = matched

        if not marker_char and not in_comment_block:
            while True:
                if THEMATIC_BREAK.fullmatch(line):
                    break
                quote = re.match(r"^ {0,3}> ?", line)
                item = re.match(
                    r"^( {0,3})([-+*]|\d{1,9}[.)])(?:( {1,4})(?=\S)| *$)", line
                )
                if quote:
                    in_paragraph = False
                    containers.append(("quote", 0, number))
                    line = line[quote.end():]
                elif item:
                    in_paragraph = False
                    width = item.end() if item[3] else len(item[1]) + len(item[2]) + 1
                    containers.append(("list", width, number))
                    line = line[item.end():]
                else:
                    break

        if not marker_char and (in_comment_block or re.match(r"^ {0,3}<!--", line)):
            # HTML comment blocks own their complete lines; their fence-like text is literal.
            comment_start = 0 if in_comment_block else line.index("<!--") + 4
            in_comment_block = "-->" not in line[comment_start:]
            in_paragraph = False
            yield number, line if normalized else raw, "comment", ""
            continue

        match = FENCE.match(line)
        if marker_char:
            if match and match[1][0] == marker_char and len(match[1]) >= marker_length and not match[2].strip():
                marker_char, marker_length = "", 0
                in_paragraph = False
                yield number, raw, "close", ""
            else:
                yield number, line if normalized else raw, "body", ""
        elif match and not (match[1][0] == "`" and "`" in match[2]):
            in_paragraph = False
            marker_char, marker_length, opening_line = match[1][0], len(match[1]), number
            info = match[2].strip().split(maxsplit=1)[0].lower() if match[2].strip() else ""
            yield number, raw, "open", info
        else:
            indented_code = line.startswith("    ") and not in_paragraph
            yield number, line if normalized else raw, "code" if indented_code else "text", tuple(containers)
            block_end = (re.match(r"^ {0,3}#{1,6}(?:\s|$)", line) or
                         re.fullmatch(r" {0,3}(?:=+|-+)[ \t]*", line) or
                         THEMATIC_BREAK.fullmatch(line))
            if not line.strip() or indented_code or block_end:
                in_paragraph = False
            else:
                in_paragraph = True
    if marker_char:
        yield opening_line, "", "unclosed", ""


def first_h2_heading(lines: list[str]):
    """Return the first level-2 heading outside fenced blocks, if any."""
    for _, line, kind, _ in markdown_lines(lines):
        if kind != "text":
            continue
        clean = HTML_TAG.sub("", line)
        if clean.startswith("## ") and not clean.startswith("### "):
            return HEADING_2.match(clean)
    return None



def check_h1(lines):
    """Detect rendered H1 forms; leave fenced/inline examples and comments intact."""
    findings, previous, previous_number, in_comment = [], "", 0, False
    previous_context = None
    for number, raw_line, kind, context in markdown_lines(lines, normalized=True):
        if kind != "text":
            if kind == "comment":
                # Block comments are already consumed by the scanner, including their terminator.
                in_comment = False
            continue
        line = strip_inline(raw_line)
        # Ignore HTML comments, including comments continued from previous lines.
        clean = ""
        while line:
            if in_comment:
                end = line.find("-->")
                if end < 0:
                    line = ""
                else:
                    in_comment, line = False, line[end + 3:]
            else:
                start = line.find("<!--")
                if start < 0:
                    clean += line
                    line = ""
                else:
                    clean += line[:start]
                    line, in_comment = line[start + 4:], True
        # Container prefixes were removed by the shared Markdown scanner.
        if clean.startswith(("    ", "\t")):
            previous, previous_number = "", number
            continue
        atx = re.match(r"^ {0,3}#(?:[ \t]+|$)", clean)
        html = re.search(r"<h1(?:\s|>|$)", clean, re.IGNORECASE)
        setext = (re.fullmatch(r" {0,3}=+[ \t]*", clean) and
                  previous_number == number - 1 and previous_context == context and previous.strip() and
                  not re.match(r"^ {0,3}(?:#{1,6}(?:\s|$)|[-+*]\s|\d+[.)]\s)", previous))
        if atx or html or setext:
            findings.append(Finding("ERROR", number, "H1", "正文禁止一级标题；改用 H2/H3，原始代码示例放入围栏"))
        previous, previous_number, previous_context = clean, number, context
    return findings


def _mask_paragraph_inline_code(para: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Mask single- and multi-line inline code spans outside HTML comments."""
    if not para:
        return []
    joined = "\n".join(text for _, text in para)
    if "`" not in joined:
        return para
    code_ranges = _inline_code_ranges(joined)
    if not code_ranges:
        return para
    parts, pos, r_idx = [], 0, 0
    while pos < len(joined):
        c_idx = joined.find("<!--", pos)
        while r_idx < len(code_ranges) and code_ranges[r_idx][0] < pos:
            r_idx += 1
        next_code = code_ranges[r_idx] if r_idx < len(code_ranges) else None
        if next_code and (c_idx < 0 or next_code[0] < c_idx):
            span_start, _, _, span_end = next_code
            parts.append(joined[pos:span_start])
            parts.append("``" + "\n" * joined[span_start:span_end].count("\n"))
            pos = span_end
            r_idx += 1
        elif c_idx >= 0:
            end = joined.find("-->", c_idx + 4)
            end = len(joined) if end < 0 else end + 3
            parts.append(joined[pos:end])
            pos = end
        else:
            parts.append(joined[pos:])
            break
    masked_lines = "".join(parts).split("\n")
    return [(num, masked) for (num, _), masked in zip(para, masked_lines)]


def _iter_masked_lines(lines):
    """Yield markdown_lines(normalized=True) with paragraph inline code masked across lines."""
    para: list[tuple[int, str]] = []
    para_context = None
    heading_or_break = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")

    def flush():
        if para:
            for num, masked in _mask_paragraph_inline_code(para):
                yield num, masked, "text", para_context
            para.clear()

    for number, raw_line, kind, context in markdown_lines(lines, normalized=True):
        if kind != "text":
            yield from flush()
            yield number, raw_line, kind, context
            continue
        is_break = not raw_line.strip() or bool(heading_or_break.match(raw_line)) or bool(THEMATIC_BREAK.fullmatch(raw_line))
        if is_break or (para and context != para_context):
            yield from flush()
        if is_break:
            masked_single = _mask_paragraph_inline_code([(number, raw_line)])[0][1] if raw_line.strip() else raw_line
            yield number, masked_single, "text", context
        else:
            para_context = context
            para.append((number, raw_line))
    yield from flush()


def check_screenshot_placeholders(lines):
    """Block leftover screenshot placeholder HTML comments and visible placeholder tags."""
    findings = []
    in_comment, is_directive = False, False
    comment_segments: list[tuple[int, str]] = []
    comment_matched = False
    prev_kind, prev_context = None, None
    detail = (
        "正文禁止遗留待截图 HTML 占位注释或占位标记；本地可访问时直接截取高清真实画面并归档为无损 .webp，"
        "缺少环境或凭据仅在对话中用编号清单确认"
    )

    def flush_comment():
        nonlocal in_comment, is_directive, comment_matched
        if not is_directive and not comment_matched and comment_segments:
            joined = "\n".join(seg for _, seg in comment_segments)
            if SCREENSHOT_COMMENT_PLACEHOLDER.search(joined):
                first_line = next((ln for ln, seg in comment_segments if seg.strip()), comment_segments[0][0])
                findings.append(Finding("ERROR", first_line, "截图占位", detail))
        in_comment, is_directive, comment_matched = False, False, False
        comment_segments.clear()

    for number, raw_line, kind, context in _iter_masked_lines(lines):
        if kind not in {"text", "comment"}:
            flush_comment()
            prev_kind, prev_context = kind, context
            continue
        if prev_kind == "comment" and kind == "text":
            # Any block comment owned by markdown_lines ended at its closing tag or container exit.
            flush_comment()
        elif kind == "text" and prev_kind == "text" and context != prev_context:
            flush_comment()
        prev_kind, prev_context = kind, context

        if kind == "comment" and in_comment and raw_line.lstrip().startswith("<!--"):
            # A line-start block comment clears any unclosed inline comment opened on the prior line.
            flush_comment()

        rest = raw_line
        visible_parts = []
        line_reported = False
        while rest:
            if in_comment:
                end = rest.find("-->")
                if end < 0:
                    segment, rest = rest, ""
                else:
                    segment, rest = rest[:end], rest[end + 3:]
                if not is_directive:
                    comment_segments.append((number, segment))
                    if SCREENSHOT_COMMENT_PLACEHOLDER.search(segment):
                        if not line_reported:
                            findings.append(Finding("ERROR", number, "截图占位", detail))
                            line_reported = True
                        comment_matched = True
                if end >= 0:
                    flush_comment()
            else:
                code_match = INLINE_CODE.search(rest) if kind == "comment" else None
                comment_idx = rest.find("<!--")
                if code_match and (comment_idx < 0 or code_match.start() < comment_idx):
                    visible_parts.append(rest[:code_match.start()])
                    visible_parts.append("``")
                    rest = rest[code_match.end():]
                elif comment_idx >= 0:
                    visible_parts.append(rest[:comment_idx])
                    after = rest[comment_idx + 4:]
                    in_comment = True
                    is_directive = bool(re.match(r"^\s*formal-docs:", after, re.I))
                    comment_segments.clear()
                    comment_matched = False
                    rest = after
                else:
                    visible_parts.append(rest)
                    rest = ""

        visible = "".join(visible_parts)
        if not line_reported and visible and SCREENSHOT_PROSE_PLACEHOLDER.search(visible):
            findings.append(Finding("ERROR", number, "截图占位", detail))

    flush_comment()
    return findings


def _strip_comments_for_br(line: str, in_comment: bool) -> tuple[str, bool]:
    """Strip HTML comments from a line whose real inline code spans are already masked."""
    parts = []
    while line:
        if in_comment:
            end = line.find("-->")
            if end < 0:
                return "".join(parts), True
            in_comment = False
            line = line[end + 3:]
        else:
            start = line.find("<!--")
            if start < 0:
                parts.append(line)
                break
            parts.append(line[:start])
            in_comment = True
            line = line[start + 4:]
    return "".join(parts), in_comment


def _row_inline_code_with_comments(line: str, in_comment: bool) -> tuple[list[str], bool]:
    """Return inline code interiors on one Markdown line while tracking HTML comments."""
    code_spans = _inline_code_ranges(line)
    inners: list[str] = []
    pos, idx = 0, 0
    while pos < len(line):
        if in_comment:
            end = line.find("-->", pos)
            if end < 0:
                return inners, True
            in_comment = False
            pos = end + 3
            continue
        while idx < len(code_spans) and code_spans[idx][0] < pos:
            idx += 1
        next_code = code_spans[idx] if idx < len(code_spans) else None
        comment_idx = line.find("<!--", pos)
        if next_code and (comment_idx < 0 or next_code[0] < comment_idx):
            _, inner_start, inner_end, span_end = next_code
            inners.append(line[inner_start:inner_end])
            pos = span_end
            idx += 1
        elif comment_idx >= 0:
            in_comment = True
            pos = comment_idx + 4
        else:
            break
    return inners, in_comment


def check_markdown_rendering(lines) -> list[Finding]:
    """Block raw <br> HTML tags and escaped pipes (\\|) inside Markdown table inline code."""
    findings: list[Finding] = []
    # 1. 检测正文与表格中裸露的 <br> / <br/> 标签（已跳过围栏、缩进代码、HTML 注释与行内反引号）。
    in_comment = False
    prev_context = None
    for number, raw_line, kind, context in _iter_masked_lines(lines):
        if kind != "text":
            if kind == "comment":
                in_comment = False
            continue
        if context != prev_context:
            in_comment = False
            prev_context = context
        visible, in_comment = _strip_comments_for_br(raw_line, in_comment)
        if visible and RAW_BR_TAG.search(visible):
            findings.append(Finding(
                "ERROR",
                number,
                "排版渲染",
                "正文或表格禁止使用原始 <br> 换行标签（在部分预览器与课程站会裸露原标签）；请改用句号、分号或独立列表/段落",
            ))

    # 2. 检测 Markdown 表格行内反引号中的 `\|`（多数渲染器不会剥离反引号内的反斜杠）。
    table_group: list[tuple[int, str, list[str]]] = []
    group_context = None
    in_comment = False
    heading_rx = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")

    def flush_table_group() -> None:
        if len(table_group) < 2:
            table_group.clear()
            return
        divider_idx = next(
            (
                idx for idx in range(1, len(table_group))
                if GFM_TABLE_DIVIDER.fullmatch(table_group[idx][1]) and "|" in table_group[idx - 1][1]
            ),
            None,
        )
        if divider_idx is not None:
            for ln, _, row_spans in table_group[divider_idx - 1:]:
                if any(r"\|" in inner for inner in row_spans):
                    findings.append(Finding(
                        "ERROR",
                        ln,
                        "排版渲染",
                        "表格行内反引号代码内禁止使用 `\\|` 转义竖线（多数渲染器会原样显示反斜杠）；"
                        "请拆成多个反引号片段、改用文字「或」，或移出表格展示",
                    ))
        table_group.clear()

    for number, raw_line, kind, context in markdown_lines(lines, normalized=True):
        if kind != "text":
            if kind == "comment":
                in_comment = False
            flush_table_group()
            continue
        if context != group_context:
            in_comment = False
            flush_table_group()
            group_context = context
        if not raw_line.strip() or heading_rx.match(raw_line) or THEMATIC_BREAK.fullmatch(raw_line):
            flush_table_group()
            _, in_comment = _row_inline_code_with_comments(raw_line, in_comment)
            continue
        inners, in_comment = _row_inline_code_with_comments(raw_line, in_comment)
        table_group.append((number, raw_line, inners))
    flush_table_group()
    return findings


ASCII_TABLE_DIVIDER = re.compile(r"^\s*(?:\+[-=]{2,})+\+?\s*$|^\s*[-=]{3,}\+[-=+]{3,}\s*$")
SERIES_FOLLOWUP_NAME = re.compile(r"^(?:0?[2-9]|[1-9]\d)[\.\-_\s]")
PLAIN_TEXT_FENCE_LANGS = {"", "text", "txt", "plain", "output", "console"}
SHELL_FENCE_LANGS = {"powershell", "pwsh", "ps1", "bash", "sh", "zsh", "shell", "cmd", "bat"}
SHELL_HEREDOC_START = re.compile(r"^\s*@['\"]\s*$|<<-?\s*['\"]?[A-Za-z_][A-Za-z0-9_]*['\"]?")
SHELL_INLINE_SCRIPT = re.compile(r"\b(?:python3?|py|node|psql|mysql)\b[^\n]*\s-(?:c|e)\s+['\"]", re.IGNORECASE)
INLINE_ADDED_TAG = re.compile(r"(?:#|//)\s*(?:[「【\[]\s*新增\s*[」】\]]|新增\s*$)")


def check_text_fence_readability(lines) -> list[Finding]:
    """Flag ASCII tables (FMT301), wide dumps (FMT302), inline shell scripts (FMT303), and added-tag spam (FMT304)."""
    findings: list[Finding] = []
    block_lang: str | None = None
    block_start = 0
    block_lines: list[tuple[int, str]] = []

    def flush_block() -> None:
        nonlocal block_lang, block_start, block_lines
        if block_lang is None:
            return
        non_empty = [ln for _, ln in block_lines if ln.strip()]
        if block_lang in PLAIN_TEXT_FENCE_LANGS and block_lines:
            has_divider = any(ASCII_TABLE_DIVIDER.match(ln) for _, ln in block_lines)
            pipe_rows = sum(1 for _, ln in block_lines if "|" in ln)
            if has_divider and pipe_rows >= 2:
                findings.append(Finding(
                    "ERROR",
                    block_start,
                    "排版渲染",
                    "FMT301 text 代码块禁止粘贴宽 ASCII 表格（在网页端易自动折行碎裂）；请改用标准 Markdown 表格",
                ))
            else:
                max_len = max((len(ln) for ln in non_empty), default=0)
                if len(non_empty) >= 4 and max_len > 92:
                    findings.append(Finding(
                        "WARN",
                        block_start,
                        "排版渲染",
                        f"FMT302 终端/文本输出块较宽（最长行 {max_len} 字符，在文章栏宽内易折行）；"
                        "建议用 scripts/render_terminal_shot.mjs 生成 2× 无损深色终端截图，或改用精简 Markdown 表格",
                    ))
        elif block_lang in SHELL_FENCE_LANGS and len(non_empty) >= 4:
            has_heredoc = any(SHELL_HEREDOC_START.search(ln) for ln in non_empty)
            has_multiline_inline = any(SHELL_INLINE_SCRIPT.search(ln) for ln in non_empty)
            if has_heredoc or has_multiline_inline:
                findings.append(Finding(
                    "ERROR",
                    block_start,
                    "排版渲染",
                    f"FMT303 shell 代码块禁止内嵌多行交互长脚本（{len(non_empty)} 行 here-string/heredoc 或多行 -c/-e，"
                    "网页高亮易整块染红折行且观感差）；请改用工程内 unittest/脚本单行运行、标准 SQL 查询或终端结果截图",
                ))
        if block_lang not in {"diff", "patch"} and block_lines:
            tag_lines = [ln_no for ln_no, ln in block_lines if INLINE_ADDED_TAG.search(ln)]
            has_consecutive = any(b - a == 1 for a, b in zip(tag_lines, tag_lines[1:]))
            if len(tag_lines) >= 3 or has_consecutive:
                findings.append(Finding(
                    "ERROR",
                    tag_lines[0],
                    "排版渲染",
                    f"FMT304 代码块禁止逐行堆叠 `# 「新增」` / `// 「新增」` 增量标记（命中 {len(tag_lines)} 行，易造成版面杂乱与折行）；"
                    "请移除行尾新增标签，改在代码上方用 1 句导读说明相对上一节的改动点并保留正常中文注释",
                ))
        block_lang = None
        block_start = 0
        block_lines = []

    for number, line, kind, _ in markdown_lines(lines, normalized=True):
        if kind == "open":
            flush_block()
            m = FENCE.match(lines[number - 1])
            info = (m.group(2) if m else "").strip().split()
            block_lang = (info[0].lower() if info else "")
            block_start = number
            block_lines = []
        elif kind == "body" and block_lang is not None:
            block_lines.append((number, line))
        elif kind == "close":
            flush_block()
    flush_block()
    return findings


def check_series_opening(path: Path, lines) -> list[Finding]:
    """Warn when a numbered follow-up lesson opens with '第 NN 节' instead of '上一节'."""
    if not SERIES_FOLLOWUP_NAME.match(path.name):
        return []
    heading_rx = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")
    for number, raw_line, kind, context in _iter_masked_lines(lines):
        if kind != "text" or context:
            continue
        stripped = raw_line.strip()
        if not stripped:
            continue
        if heading_rx.match(raw_line):
            return []
        if re.match(r"^第\s*\d+\s*节", stripped):
            return [Finding(
                "WARN",
                number,
                "开头衔接",
                "OPN101 编号系列续篇首句建议以「上一节」承接，避免用「第 NN 节」替代固定开篇口吻（见 references/course-notes.md#课程开头与试读）",
            )]
        return []
    return []


MD_IMAGE_LINK = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
UI_VERIFY_CUE = re.compile(
    r"Swagger|/docs\b|Authorize|Execute|打开浏览器|浏览器打开|打开页面|前端页面|界面效果|Network\s*面板|localhost:5173|登录工作台|打开前端工作台|刷新浏览器|智能问答页",
    re.IGNORECASE,
)
RUNTIME_SHOT_IGNORE = re.compile(
    r'^\s*<!--\s*formal-docs:\s*runtime-shot-ignore\s+reason="([^"\n]+)"\s*-->\s*$'
)


def check_missing_runtime_screenshots(path: Path, lines) -> list[Finding]:
    """Block (SHOT101 ERROR) when UI/Swagger verification prose has zero non-SVG runtime screenshots."""
    has_h2 = False
    first_cue: tuple[int, str] | None = None
    runtime_shots = 0
    waived = False

    for number, raw_line, kind, _ in _iter_masked_lines(lines):
        if kind != "code" and RUNTIME_SHOT_IGNORE.match(raw_line):
            waived = True
            continue
        if kind != "text":
            continue
        if raw_line.lstrip().startswith("## "):
            has_h2 = True
        for m in MD_IMAGE_LINK.finditer(raw_line):
            target = m.group(1).split("?", 1)[0].split("#", 1)[0]
            low = target.lower()
            if low.endswith(".svg"):
                continue
            if low.endswith((".webp", ".png", ".jpg", ".jpeg")):
                if not low.startswith(("http://", "https://", "/")):
                    img_path = (path.parent / target).resolve()
                    if img_path.with_suffix(".svg").exists():
                        continue
                runtime_shots += 1
        if first_cue is None:
            cue = UI_VERIFY_CUE.search(raw_line)
            if cue:
                first_cue = (number, cue.group(0))

    if has_h2 and first_cue is not None and runtime_shots == 0 and not waived:
        line_no, cue_text = first_cue
        return [Finding(
            "ERROR",
            line_no,
            "运行截图",
            f"SHOT101 正文包含界面/接口实操验证（命中「{cue_text}」），但全文未检测到真实页面或运行截图"
            "（已排除同名 .svg 生成的原理图）；请按 references/course-notes.md#运行截图 补齐关键运行截图"
            '（确无需截图时可在正文加 <!-- formal-docs: runtime-shot-ignore reason="..." --> 显式豁免）',
        )]
    return []


def check_npm_commands(lines):
    """Keep npm.cmd out of the teaching mainline, with a local troubleshooting exception."""
    token = re.compile(r"(?<![\w.-])npm\.cmd(?![\w.-])", re.IGNORECASE)
    marker = re.compile(
        r'^\s*<!-- formal-docs: npm-cmd-troubleshooting reason="([^"\n]+)" -->\s*$'
    )
    findings = []
    trouble_level, pending, exemption = None, None, None
    in_comment, reported_exception = False, False

    for number, line, kind, context in markdown_lines(lines, normalized=True):
        raw = lines[number - 1]
        if kind != "body":
            exemption = None

        # A quoted heading must not turn the following mainline into an exception area.
        if kind == "text" and not context:
            heading = re.match(r"^ {0,3}(#{1,6})\s+(.+)", line)
            if heading:
                level, title = len(heading[1]), heading[2]
                if trouble_level is not None and level <= trouble_level:
                    trouble_level = None
                if re.search(r"排错|排查|故障|常见问题|报错|troubleshoot", title, re.I):
                    trouble_level = level

        if kind == "comment":
            match = marker.fullmatch(raw)
            pending = (match[1].strip() or None) if match and trouble_level is not None else None
        elif kind == "open":
            # The marker applies only to the next root-level fenced block.
            exemption = pending if FENCE.match(raw) else None
            pending, reported_exception = None, False
        elif kind != "body" and line.strip():
            pending = None

        visible = line
        if kind in {"text", "comment"}:
            # Hide actual HTML comments, keeping rendered text on the same line.
            # Comments inside code blocks remain literal, reader-visible examples.
            visible = ""
            rest = line
            while rest:
                if in_comment:
                    end = rest.find("-->")
                    if end < 0:
                        break
                    in_comment, rest = False, rest[end + 3:]
                else:
                    start = rest.find("<!--")
                    if start < 0:
                        visible += rest
                        break
                    visible += rest[:start]
                    in_comment, rest = True, rest[start + 4:]

        if not token.search(visible):
            continue
        if kind == "body" and exemption:
            if not reported_exception:
                findings.append(Finding("INFO", number, "npm命令闸门",
                                        f"CMD201 仅此排错代码块保留 npm.cmd：{exemption}"))
                reported_exception = True
        else:
            findings.append(Finding(
                "ERROR", number, "npm命令闸门",
                "CMD201 正文与主线命令统一使用 npm；npm.cmd 仅可在排错小节中，"
                "为紧随带非空原因标记的一个围栏代码块保留，不能全篇替换命令"
            ))
    return findings


def check_os_specific_commands(lines):
    """Warn when mainline shell code fences rely on OS-exclusive commands."""
    shell_langs = {"bash", "sh", "shell", "zsh", "powershell", "pwsh", "ps1", "cmd", "bat"}
    token = re.compile(
        r"(?<![\w.-])(?:Set-Clipboard|pbcopy|xclip|wl-copy|Invoke-RestMethod|Invoke-WebRequest|Get-Content|Set-Content)(?![\w.-])",
        re.IGNORECASE,
    )
    findings = []
    trouble_level, fence_lang = None, ""

    for number, line, kind, context in markdown_lines(lines, normalized=True):
        if kind == "text" and not context:
            heading = re.match(r"^ {0,3}(#{1,6})\s+(.+)", line)
            if heading:
                level, title = len(heading[1]), heading[2]
                if trouble_level is not None and level <= trouble_level:
                    trouble_level = None
                if re.search(r"排错|排查|故障|常见问题|报错|troubleshoot", title, re.I):
                    trouble_level = level
        elif kind == "open":
            fence_lang = context
        elif kind in {"close", "unclosed"}:
            fence_lang = ""
        elif kind == "body" and fence_lang in shell_langs and trouble_level is None:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if fence_lang in {"cmd", "bat"} and re.match(r"^(?:rem(?:\s|$)|::)", stripped, re.I):
                continue
            match = token.search(line)
            if match:
                findings.append(Finding(
                    "WARN", number, "跨平台命令",
                    f"CMD202 检测到单系统专属命令“{match.group(0)}”；优先改为 Windows / macOS / Linux "
                    "通用的跨平台命令（如用 uv run --locked python 写系统临时 UTF-8 文件或跨平台 CLI）",
                ))
    return findings


def review_hints(lines, cfg):
    """Optional, non-authoritative reminders for links and troubleshooting references."""
    findings, trouble_level, ordinary, candidates = [], None, [], []
    for number, line, kind, _ in markdown_lines(lines):
        if kind != "text":
            if kind in {"body", "code"} and trouble_level is None:
                ordinary.append(line)
            continue
        heading = re.match(r"^ {0,3}(#{2,6})\s+(.+)", line)
        if heading:
            level, title = len(heading.group(1)), heading.group(2)
            if trouble_level is not None and level <= trouble_level:
                trouble_level = None
            if re.search(r"排错|错误|出错|故障|排查", title):
                trouble_level = level
        if cfg.get("check_link_labels") and not line.startswith(("    ", "\t")):
            prose = strip_inline(line)
            for link in re.finditer(r"(?<!!)\[([^]\n]+)\]\((https?://[^)\s]+)\)", prose):
                label = link.group(1)
                if not re.search(r"官方|英文|中文|English", label, re.I):
                    findings.append(Finding("INFO", number, "外链标注", f"“{label}”：人工确认页面语言和来源，必要时补充标注；不据域名自动判定"))
        if trouble_level is None:
            ordinary.append(line)
        elif cfg.get("check_troubleshooting_identifiers"):
            # Explicit prior-chapter references may be legitimate; reviewers verify the target.
            if re.search(r"第\s*[0-9一二三四五六七八九十]+\s*[篇章节]|前[一两二]篇|上一篇|上一节|参考答案|练习", line):
                continue
            for match in INLINE_CODE.finditer(line):
                identifier = match.group(2)
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_./:\\=-]{0,119}", identifier):
                    candidates.append((number, identifier))
    context, seen = "\n".join(ordinary), set()
    for number, identifier in candidates:
        if identifier not in context and identifier not in seen:
            seen.add(identifier)
            findings.append(Finding("INFO", number, "排错引用", f"`{identifier}` 仅在排错区域出现：核对前篇引用或完整的新失败示例；不自动判错"))
    return findings


def check_fastapi_annotations(lines):
    """Check Python examples without importing or executing document code."""
    helpers = {"Query", "Path", "Depends", "Body", "Header", "Cookie", "File", "Form", "Security"}
    aliases, modules, annotated_names, other_imports = {}, set(), {"Annotated"}, set()
    blocks, body, opening, language, exemption = [], [], 0, "", None
    pending = None
    findings = []
    marker = re.compile(r"^\s*<!-- formal-docs: fastapi-legacy-example reason=\"([^\"\n]+)\" -->\s*$")
    for number, line, kind, info in markdown_lines(lines, normalized=True):
        if language and kind not in {"body", "close", "unclosed"}:
            # Leaving a quote/list also ends its fenced block in markdown_lines.
            if language in {"python", "py", "python3"}:
                blocks.append((opening, textwrap.dedent("\n".join(body)), exemption))
            language = ""
        if kind == "comment":
            match = marker.fullmatch(line)
            pending = match.group(1).strip() if match and match.group(1).strip() else None
        elif kind == "open":
            opening, language, body, exemption = number, info, [], pending
            pending = None
        elif kind == "body":
            body.append(line)
        elif kind in {"close", "unclosed"}:
            if language in {"python", "py", "python3"}:
                blocks.append((opening, textwrap.dedent("\n".join(body)), exemption))
            language = ""
        elif line.strip():
            pending = None

    # Imports may be shown in a separate earlier code block. Resolve aliases once
    # for the document; this is a syntax gate, not Python runtime name resolution.
    parsed = []
    fastapi_context = bool(re.search(r"\bfastapi\b", "\n".join(lines), re.I))
    for opening, code, exemption in blocks:
        tree, shift = None, 0
        for candidate, offset in ((code, 0), (code + "\n    pass", 0),
                                  ("def __fragment__(\n" + code + "\n):\n    pass", 1)):
            try:
                tree = ast.parse(candidate)
                shift = offset
                break
            except SyntaxError:
                continue
        parsed.append((opening, code, exemption, tree, shift))
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module != "fastapi":
                other_imports.update(item.asname or item.name for item in node.names)
            if isinstance(node, ast.ImportFrom) and node.module in {"typing", "typing_extensions"}:
                annotated_names.update(item.asname or item.name for item in node.names if item.name == "Annotated")
            if isinstance(node, ast.ImportFrom) and node.module == "fastapi":
                fastapi_context = True
                for item in node.names:
                    if item.name in helpers:
                        aliases[item.asname or item.name] = item.name
                    elif item.name == "*":
                        aliases.update({name: name for name in helpers})
            elif isinstance(node, ast.Import):
                for item in node.names:
                    if item.name == "fastapi":
                        fastapi_context = True
                        modules.add(item.asname or item.name)
    if not fastapi_context:
        return findings
    # Bare names also occur in signature-only examples whose imports are inherited.
    names = {name: name for name in helpers if name not in other_imports}
    names.update(aliases)

    def helper(call):
        if not isinstance(call, ast.Call):
            return None
        target = call.func
        if isinstance(target, ast.Name):
            return names.get(target.id)
        if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                and target.value.id in modules and target.attr in helpers):
            return target.attr
        return None

    for opening, code, exemption, tree, shift in parsed:
        if exemption:
            findings.append(Finding("INFO", opening, "FastAPI对照豁免", f"仅此代码块：{exemption}"))
            continue
        if tree is None:
            tokens = "|".join(re.escape(name) for name in names)
            if re.search(r"\b(?:" + tokens + r")\s*\(", code):
                findings.append(Finding("ERROR", opening, "FastAPI检查覆盖", "Python 片段无法解析，不能确认参数规范；补全可解析示例，旧写法对照须显式标注原因"))
            continue
        for node in ast.walk(tree):
            declarations = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                positional = node.args.posonlyargs + node.args.args
                declarations.extend(zip(positional[len(positional) - len(node.args.defaults):], node.args.defaults))
                declarations.extend((arg, default) for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults) if default is not None)
            elif isinstance(node, ast.AnnAssign):
                # A single parameter declaration is also valid as AnnAssign syntax.
                value = node.value
                # A trailing comma in a parameter-only snippet parses as a tuple.
                if isinstance(value, ast.Tuple) and len(value.elts) == 1:
                    value = value.elts[0]
                declarations.append((node.target, value))
            for arg, default in declarations:
                name = helper(default)
                if name:
                    parameter = getattr(arg, "arg", getattr(arg, "id", "参数"))
                    detail = f"{parameter} 使用默认值位置的 {name}()；改用 Annotated[类型, {name}(...)]"
                    if name == "Query":
                        detail += "，默认值写在参数的 = 后"
                    elif name == "Path":
                        detail += "，路径参数保持必填"
                    findings.append(Finding("ERROR", opening + default.lineno - shift, "FastAPI参数声明", detail))
            # Putting the default back inside Annotated's Query is invalid FastAPI.
            if isinstance(node, ast.Subscript) and (
                isinstance(node.value, ast.Name) and node.value.id in annotated_names
                or isinstance(node.value, ast.Attribute) and node.value.attr == "Annotated"
            ):
                for part in ast.walk(node.slice):
                    if helper(part) in helpers - {"Depends", "Security"} and any(kw.arg == "default" for kw in part.keywords):
                        findings.append(Finding("ERROR", opening + part.lineno - shift, "FastAPI参数声明", "Annotated 内的参数声明不应设置 default；默认值写在参数的 = 后，路径参数保持必填"))
    return findings


def _compile_scoped_prose_rules(
    items: list,
    default_suggestion: str,
) -> list[tuple[re.Pattern[str], re.Pattern[str] | None, str]]:
    """Compile prose rules with optional compound-word exclude patterns."""
    if not isinstance(items, list):
        raise TypeError("规则列表必须是数组")
    compiled: list[tuple[re.Pattern[str], re.Pattern[str] | None, str]] = []
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("规则项必须是对象")
        rx = re.compile(item["pattern"])
        exclude_raw = item.get("exclude")
        ex_rx = re.compile(exclude_raw) if exclude_raw else None
        suggestion = item.get("suggestion", default_suggestion)
        if not isinstance(suggestion, str):
            raise TypeError("suggestion 必须是字符串")
        compiled.append((rx, ex_rx, suggestion))
    return compiled


STRICT_LINK_REF_DEF_LINE = re.compile(
    r'^\s*\[[^\]\n]+\]:\s*(?:<[^<>\n]+>|(?:https?://|/|(?:\./|\.\./)|#)[^\s]+)'
    r'(?:\s+(?:"[^"\n]*"|\'[^\'\n]*\'|\([^)\n]*\)))?\s*$'
)


def _mask_prose_urls(line: str) -> str:
    """Strip Markdown link/image URL targets, ref targets, bare URLs, and HTML tags."""
    if STRICT_LINK_REF_DEF_LINE.fullmatch(line):
        return ""
    text = line
    # Unwrap nested inline links/images such as [![alt](img)](href) while keeping visible text.
    for _ in range(3):
        updated = INLINE_LINK_RE.sub(r"\1", text)
        if updated == text:
            break
        text = updated
    text = REF_LINK_RE.sub(r"\1", text)
    text = BARE_URL_RE.sub("", text)
    return PROSE_HTML_TAG_RE.sub("", text)


def _check_ai_fluff_and_jargon(
    lines: list[str],
    ai_fluff_rules: list[tuple[re.Pattern[str], re.Pattern[str] | None, str]],
    jargon_rules: list[tuple[re.Pattern[str], re.Pattern[str] | None, str]],
    prose_languages: set[str],
) -> list[Finding]:
    """Check reader-facing prose for empty AI fluff (ERROR) and context-dependent jargon (WARN)."""
    if not ai_fluff_rules and not jargon_rules:
        return []
    frontmatter_end = _yaml_frontmatter_end(lines)

    findings: list[Finding] = []
    scan_text_fence = False
    in_comment = False
    prev_context = None

    for number, raw_line, kind, context in _iter_masked_lines(lines):
        if number <= frontmatter_end:
            continue
        if kind == "open":
            scan_text_fence = context in prose_languages
            in_comment = False
            continue
        if kind == "close":
            scan_text_fence = False
            in_comment = False
            continue
        if kind == "body":
            if not scan_text_fence or not raw_line.strip():
                continue
            visible, in_comment = _strip_comments_for_br(strip_inline(raw_line), in_comment)
        elif kind == "comment":
            visible, in_comment = _strip_comments_for_br(strip_inline(raw_line), in_comment)
        elif kind == "text":
            if context != prev_context:
                in_comment = False
                prev_context = context
            if not raw_line.strip():
                in_comment = False
                continue
            visible, in_comment = _strip_comments_for_br(raw_line, in_comment)
        else:
            in_comment = False
            continue

        if not visible.strip():
            continue
        prose = _mask_prose_urls(visible)
        if not prose.strip():
            continue

        error_spans: list[tuple[int, int]] = []
        for rx, ex_rx, suggestion in ai_fluff_rules:
            ex_spans = [(ex.start(), ex.end()) for ex in ex_rx.finditer(prose)] if ex_rx else []
            for m in rx.finditer(prose):
                start, end = m.start(), m.end()
                if any(max(es, start) < min(ee, end) for es, ee in ex_spans):
                    continue
                if any(max(start, os) < min(end, oe) for os, oe in error_spans):
                    continue
                error_spans.append((start, end))
                findings.append(Finding("ERROR", number, "AI套话", f"“{m.group(0)}” → {suggestion}"))

        warn_spans: list[tuple[int, int]] = []
        for rx, ex_rx, suggestion in jargon_rules:
            ex_spans = [(ex.start(), ex.end()) for ex in ex_rx.finditer(prose)] if ex_rx else []
            for m in rx.finditer(prose):
                start, end = m.start(), m.end()
                if any(max(es, start) < min(ee, end) for es, ee in ex_spans):
                    continue
                if any(max(start, os) < min(end, oe) for os, oe in error_spans):
                    continue
                if any(max(start, os) < min(end, oe) for os, oe in warn_spans):
                    continue
                warn_spans.append((start, end))
                findings.append(Finding("WARN", number, "黑话抽象", f"“{m.group(0)}”：{suggestion}"))

    return findings


def _make_cached_scanner(file_lines: list[str]):
    """Cache markdown_lines() per file for normalized=False/True across all sub-checkers."""
    cache: dict[bool, list] = {}

    def cached_scanner(target_lines, *, normalized=False):
        if target_lines is file_lines or (
            isinstance(target_lines, list)
            and len(target_lines) == len(file_lines)
            and target_lines == file_lines
        ):
            key = bool(normalized)
            if key not in cache:
                cache[key] = list(markdown_lines(file_lines, normalized=key))
            return iter(cache[key])
        return markdown_lines(target_lines, normalized=normalized)

    return cached_scanner


def check_file(path: Path, cfg: dict, space: bool | None, rules: dict | None = None,
               *, person_style: str | None = None, config_dir: Path | None = None,
               profile_out: list[str] | None = None) -> list[Finding]:
    if config_dir is None and isinstance(cfg, dict) and "allow_details" in cfg and path.is_absolute():
        _, config_dir = load_config_with_dir(None, path)
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    scanner = _make_cached_scanner(lines)
    findings: list[Finding] = []
    rules = rules or load_rules()
    findings.extend(check_h1(lines))
    findings.extend(check_npm_commands(lines))
    findings.extend(check_os_specific_commands(lines))
    findings.extend(check_screenshot_placeholders(lines))
    findings.extend(check_markdown_rendering(lines))
    findings.extend(check_text_fence_readability(lines))
    findings.extend(check_series_opening(path, lines))
    findings.extend(check_missing_runtime_screenshots(path, lines))
    findings.extend(check_fastapi_annotations(lines))
    findings.extend(Finding(*item) for item in check_code_comments(lines, scanner))
    findings.extend(Finding(*item) for item in check_frontend_practices(lines, scanner))
    findings.extend(Finding(*item) for item in check_java_practices(lines, scanner))
    findings.extend(Finding(*item) for item in check_sql_practices(lines, scanner))
    findings.extend(Finding(*item) for item in check_python_practices(lines, scanner, cfg))
    findings.extend(Finding(*item) for item in check_code_complexity(lines, scanner, cfg))
    findings.extend(Finding(*item) for item in check_function_docstrings(lines, scanner))
    findings.extend(Finding(*item) for item in check_evidence_framing(lines, scanner))
    findings.extend(Finding(*item) for item in check_burden_gates(text, scanner, cfg, doc_path=path, config_dir=config_dir))
    prose_findings, visual_pressure = analyze_prose_readability(text, scanner)
    findings.extend(Finding(*item) for item in prose_findings)
    findings.extend(Finding(*item) for item in check_diagram_variety(path, text, scanner))
    doc_metrics, doc_findings = analyze_doc_complexity(text, scanner, cfg)
    findings.extend(Finding(*item) for item in doc_findings)
    if profile_out is not None:
        profile_out.append(format_doc_profile(doc_metrics, visual_pressure=visual_pressure))
    findings.extend(Finding("WARN", c["line"], "阅读负担",
                            f'{c["rule"]} {c["reason"]} id={c["id"]}')
                    for c in analyze_reading(text, scanner, cfg)["candidates"])
    for option in ("check_link_labels", "check_troubleshooting_identifiers"):
        if option in cfg and not isinstance(cfg[option], bool):
            findings.append(Finding("WARN", 0, "配置", f"{option} 必须是布尔值；该提示已忽略"))
    hints_cfg = {key: value for key, value in cfg.items() if key not in {"check_link_labels", "check_troubleshooting_identifiers"} or isinstance(value, bool)}
    findings.extend(review_hints(lines, hints_cfg))

    if "\ufffd" in text:
        n = text.count("\ufffd")
        findings.append(Finding("ERROR", 0, "编码", f"发现 {n} 个替换字符 U+FFFD，文件可能被写坏"))

    banned_setting = cfg.get("banned", [])
    if not isinstance(banned_setting, list):
        findings.append(Finding("WARN", 0, "配置", "banned 必须是字符串数组；该项已忽略"))
        banned_setting = []
    elif any(not isinstance(item, str) for item in banned_setting):
        findings.append(Finding("WARN", 0, "配置", "banned 中的非字符串项已忽略"))
    project_banned = [b for b in banned_setting if isinstance(b, str) and b]

    allow_setting = cfg.get("allow_line_patterns", [])
    if not isinstance(allow_setting, list):
        findings.append(Finding("WARN", 0, "配置", "allow_line_patterns 必须是正则字符串数组；该项已忽略"))
        allow_setting = []
    elif any(not isinstance(item, str) for item in allow_setting):
        findings.append(Finding("WARN", 0, "配置", "allow_line_patterns 中的非字符串项已忽略"))
    allow = DEFAULT_ALLOW + [p for p in allow_setting if isinstance(p, str) and p]
    allow_res = []
    for pattern in allow:
        try:
            allow_res.append(re.compile(pattern))
        except re.error as exc:
            findings.append(Finding("WARN", 0, "配置", f"allow_line_patterns 中一项正则无效：{exc}；仅忽略该项"))

    selected_person_style = person_style if person_style is not None else cfg.get("person_style", "neutral")
    if not isinstance(selected_person_style, str) or selected_person_style not in {"neutral", "instructional", "preserve"}:
        findings.append(Finding("WARN", 0, "配置", "person_style 仅接受 neutral / instructional / preserve；按 neutral 处理"))
        selected_person_style = "neutral"

    if space is None:
        space_setting = cfg.get("space_check", False)
        if not isinstance(space_setting, bool):
            findings.append(Finding("WARN", 0, "配置", "space_check 必须是布尔值；按 false 处理"))
            space_setting = False
        space = space_setting

    try:
        hard_rules = [(re.compile(item["pattern"]), item.get("suggestion", "调整或删除")) for item in rules["internal_error"]]
        context_rules = [(re.compile(item["pattern"]), item.get("suggestion", "检查语境")) for item in rules["context_warn"]]
        spoken_rules = [re.compile(re.escape(word)) for word in rules["spoken_warn"]]
        filler_rules = [re.compile(re.escape(word)) for word in rules["filler_info"]]
        ai_fluff_rules = _compile_scoped_prose_rules(rules.get("ai_fluff_error", []), "改为具体实现、规则或可核对结果")
        jargon_rules = _compile_scoped_prose_rules(rules.get("jargon_warn", []), "按语境改用大白话说明具体机制")
        pronoun_pattern = rules.get("pronoun_pattern", "[你我您]")
        if selected_person_style == "instructional":
            pronoun_pattern = r"我(?!们)"
        elif selected_person_style == "preserve":
            pronoun_pattern = r"(?!)"
        pronoun_re = re.compile(pronoun_pattern)
    except (KeyError, TypeError, re.error) as exc:
        findings.append(Finding("ERROR", 0, "规则配置", f"default-rules.json 格式或正则无效：{exc}"))
        return findings

    prose_languages = {lang.lower() for lang in rules.get("prose_fence_languages", [])}
    findings.extend(_check_ai_fluff_and_jargon(lines, ai_fluff_rules, jargon_rules, prose_languages))

    # 自动模式只在文档采用编号标题时启用；片段可用 first_heading_number 指定起始号。
    numbering = cfg.get("numbered_headings", "auto")
    if numbering != "auto" and not isinstance(numbering, bool):
        findings.append(Finding("WARN", 0, "配置", "numbered_headings 仅接受 auto / true / false；按 auto 处理"))
        numbering = "auto"
    first_numbered = first_h2_heading(lines)
    if numbering == "auto":
        numbering = first_numbered is not None
    try:
        first_heading_setting = cfg.get("first_heading_number", 1)
        if isinstance(first_heading_setting, bool) or not isinstance(first_heading_setting, (int, str)):
            raise ValueError("必须是非负整数")
        expected_first = int(first_heading_setting)
        if expected_first < 0:
            raise ValueError("必须大于等于 0")
    except (TypeError, ValueError) as exc:
        findings.append(Finding("WARN", 0, "配置", f"first_heading_number 无效：{exc}；按 1 处理"))
        expected_first = 1
    heading_main = expected_first - 1
    heading_sub = 0

    scan_text_fence = False
    flow_fence_line = 0
    flow_arrow_lines = 0
    blank_run = 0
    quote_styles: dict[str, list[int]] = {"straight": [], "curly": [], "corner": []}

    def scan_prose(line: str, line_no: int, *, in_text_fence: bool = False) -> None:
        prose = HTML_TAG.sub("", strip_inline(line))
        for rx, suggestion in hard_rules:
            match = rx.search(prose)
            if match:
                findings.append(Finding("ERROR", line_no, "内部用语", f"“{match.group(0)}” → {suggestion}"))
        for rx, suggestion in context_rules:
            match = rx.search(prose)
            if match:
                findings.append(Finding("WARN", line_no, "语境用语", f"“{match.group(0)}”：{suggestion}"))
        for rx in spoken_rules:
            match = rx.search(prose)
            if match:
                findings.append(Finding("WARN", line_no, "口播腔", f"“{match.group(0)}”"))
                break
        for rx in filler_rules:
            match = rx.search(prose)
            if match:
                findings.append(Finding("INFO", line_no, "套话", f"检查“{match.group(0)}”是否必要"))
                break
        for word in project_banned:
            if word in prose:
                findings.append(Finding("ERROR", line_no, "项目禁用词", f"“{word}”（按项目配置）"))

        # 人称只做提示：引用块、示例数据和配置允许行不扫描。
        is_quote = line.lstrip().startswith(">")
        is_allowed = any(rx.search(line) for rx in allow_res)
        if not is_quote and not is_allowed:
            match = pronoun_re.search(prose)
            if match:
                findings.append(Finding("WARN", line_no, "人称", f"“{match.group(0)}”（引用/数据除外）"))

        if '"' in prose:
            quote_styles["straight"].append(line_no)
        if "“" in prose or "”" in prose:
            quote_styles["curly"].append(line_no)
        if "「" in prose or "」" in prose:
            quote_styles["corner"].append(line_no)

        if space and not in_text_fence:
            if re.search(r"[\u4e00-\u9fff][A-Za-z0-9]|[A-Za-z0-9][\u4e00-\u9fff]", prose):
                findings.append(Finding("INFO", line_no, "空格", "中英文/数字间可能缺少空格"))

    for i, line, kind, info in markdown_lines(lines):
        if kind == "unclosed":
            findings.append(Finding("ERROR", i, "围栏", "代码围栏未闭合"))
            continue
        if kind == "open":
            scan_text_fence = info in prose_languages
            flow_fence_line = i if info in {"text", "plain", "plaintext"} else 0
            flow_arrow_lines = 0
            if not info:
                findings.append(Finding("INFO", i, "代码围栏", "未标注语言；代码片段可补充语言，纯文本示意可标注 text"))
            continue
        if kind == "close":
            if flow_fence_line and flow_arrow_lines >= 4:
                findings.append(Finding("WARN", flow_fence_line, "流程图", "较长的文字箭头流程可读性有限；建议改用经目标站点验证能渲染的 Mermaid 或图片图解"))
            flow_fence_line, flow_arrow_lines = 0, 0
            scan_text_fence, blank_run = False, 0
            continue
        if kind == "body":
            if flow_fence_line and any(token in line for token in ("→", "─▶", "->")):
                flow_arrow_lines += 1
            if scan_text_fence and line.strip():
                scan_prose(line, i, in_text_fence=True)
            continue
        if kind in {"code", "comment"}:
            # 注释与缩进代码也是正文中的独立块，前后的单个空行不算连续空行。
            blank_run = 0
            continue

        if not line.strip():
            blank_run += 1
            if blank_run >= 2:
                findings.append(Finding("WARN", i, "空行", "连续空行（建议不超过 1 行）"))
            continue
        blank_run = 0

        hard_break = line.endswith("  ") and line[:-2] == line[:-2].rstrip()
        if line != line.rstrip() and not hard_break:
            findings.append(Finding("INFO", i, "行尾空白", "行尾有多余空白"))

        scan_prose(line, i)

        if numbering:
            clean = HTML_TAG.sub("", line)
            if clean.startswith("## ") and not clean.startswith("### ") and not HEADING_2.match(clean):
                findings.append(Finding("WARN", i, "编号", "本篇使用编号标题，但该 H2 标题没有编号"))
            hm = HEADING_2.match(clean)
            if hm:
                num = int(hm.group(1))
                if num != heading_main + 1:
                    findings.append(Finding("WARN", i, "编号", f"标题编号跳到 {num}（期望 {heading_main + 1}）"))
                heading_main, heading_sub = num, 0
            hs = HEADING_3.match(clean)
            if hs:
                parent, sub = int(hs.group(1)), int(hs.group(2))
                if sub != heading_sub + 1 or parent != heading_main:
                    findings.append(Finding("WARN", i, "编号", f"子标题 {parent}.{sub} 与前序不一致"))
                heading_sub = sub

    used_quote_styles = [(name, locations[0]) for name, locations in quote_styles.items() if locations]
    if len(used_quote_styles) > 1:
        detail = "、".join(f"{name}(行 {line})" for name, line in used_quote_styles)
        findings.append(Finding("INFO", used_quote_styles[0][1], "引号", f"引号风格混用：{detail}"))

    return findings


def minimal_implementation_findings(paths, review_path=None, report_path=None, scan_only=False, carry_path=None):
    """Run the built-in formal-docs candidate gate."""
    gate = minimal_gate
    current = gate.analyze(paths)
    if report_path:
        report = gate.template(current)
        if carry_path:
            old = json.loads(Path(carry_path).read_text(encoding="utf-8-sig"))
            report, stats = carry_minimal(old, report, gate.VERSION)
            print(carry_summary(stats))
        with Path(report_path).open("x", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2)
            output.write("\n")
    findings = [Finding("WARN", item["line"], item["rule"],
                        f"{item['file']} {item['description']} id={item['id']}")
                for item in current["candidates"]]
    if not scan_only:
        saved = json.loads(Path(review_path).read_text(encoding="utf-8-sig")) if review_path else None
        findings.extend(Finding("ERROR", 0, "最小实现闸门", error)
                        for error in gate.review_errors(current, saved))
    return findings


def main() -> int:
    try:  # Windows 控制台默认可能是 GBK，统一按 UTF-8 输出
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="formal-docs 文档自检")
    ap.add_argument("files", nargs="+", help="待检查的 Markdown 文件")
    ap.add_argument("--config", help="项目配置 .formal-docs.json 路径")
    ap.add_argument("--scan-only", "--draft", dest="scan_only", action="store_true",
                    help="草稿级：只执行机械规则，候选列为 WARN；用于局部修改与写作中途，不能作为整篇交付依据")
    ap.add_argument("--reading-report", help="生成阅读候选及开头待复核 JSON（仅创建新文件，不覆盖既有记录）")
    ap.add_argument("--reading-review", help="使用与当前文稿匹配的阅读候选及开头复核 JSON 执行默认交付闸门")
    minimal_group = ap.add_mutually_exclusive_group()
    minimal_group.add_argument("--minimal-report", help="创建最小实现候选报告，不覆盖已有记录")
    minimal_group.add_argument("--minimal-review", help="复核最小实现候选；默认阻断未解决候选")
    ap.add_argument("--reading-carry-from", help="从旧阅读报告迁移仍有效的判断到 --reading-report 新报告")
    ap.add_argument("--minimal-carry-from", help="从旧最小实现报告迁移仍有效的判断到 --minimal-report 新报告")
    ap.add_argument("--person-style", choices=("neutral", "instructional", "preserve"),
                    help="人称检查策略；覆盖项目配置")
    space_group = ap.add_mutually_exclusive_group()
    space_group.add_argument("--space", dest="space", action="store_true", help="强制启用中英文空格检查")
    space_group.add_argument("--no-space", dest="space", action="store_false", help="强制关闭中英文空格检查")
    ap.set_defaults(space=None)
    args = ap.parse_args()
    if args.scan_only and args.minimal_review:
        ap.error("--scan-only 不执行最小实现闸门，不能同时使用 --minimal-review")
    if args.scan_only and args.reading_review:
        ap.error("--scan-only 不执行交付闸门，不能同时使用 --reading-review")
    if args.reading_report and args.reading_review:
        ap.error("生成报告与校验复核记录请分开运行，避免覆盖或混淆")
    if args.reading_carry_from and not args.reading_report:
        ap.error("--reading-carry-from 需要同时用 --reading-report 指定新报告文件")
    if args.minimal_carry_from and not args.minimal_report:
        ap.error("--minimal-carry-from 需要同时用 --minimal-report 指定新报告文件")
    review = None
    if args.reading_review:
        try:
            review = json.loads(Path(args.reading_review).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"[error] 阅读复核记录读取失败：{exc}", file=sys.stderr)
            return 1
        if not isinstance(review, dict):
            print("[error] 阅读复核记录根节点必须是对象", file=sys.stderr)
            return 1
    documents = []
    texts: dict[str, str] = {}

    order ={"ERROR": 0, "WARN": 1, "INFO": 2}
    total: dict[str, int] = {"ERROR": 0, "WARN": 0, "INFO": 0}

    try:
        rules = load_rules()
    except Exception as exc:  # noqa: BLE001
        print(f"[error] 默认规则文件读取失败：{exc}", file=sys.stderr)
        return 1

    seen_paths = set()
    for f in args.files:
        p = Path(f)
        if p.is_dir():
            targets = sorted(p.rglob("*.md"))
            if not targets:
                print(f"[error] 目录下没有 Markdown 文件，未执行检查：{p}", file=sys.stderr)
                total["ERROR"] += 1
        else:
            targets = [p]
        for p in targets:
            resolved = p.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            if not p.is_file():
                print(f"[error] 文件不存在：{p}", file=sys.stderr)
                total["ERROR"] += 1
                continue
            profile_lines: list[str] = []
            try:
                cfg, cfg_dir = load_config_with_dir(args.config, p)
                findings = check_file(
                    p, cfg, args.space, rules,
                    person_style=args.person_style, config_dir=cfg_dir, profile_out=profile_lines,
                )
                is_pure_draft = args.scan_only and not args.reading_report and not args.minimal_report
                if not is_pure_draft:
                    text = p.read_bytes().decode("utf-8-sig", errors="replace")
                    document = document_report(p, text, markdown_lines, cfg)
                    documents.append(document)
                    texts[document["path"]] = normalized_source(text)
                    if not args.scan_only:
                        findings.extend(Finding("ERROR", 0, "阅读交付闸门", error)
                                        for error in review_errors(document, review, text))
            except OSError as exc:
                findings = [Finding("ERROR", 0, "读取", f"无法读取文件：{exc}")]
            except ValueError as exc:
                findings = [Finding("ERROR", 0, "配置", str(exc))]
            findings.sort(key=lambda x: (order[x.level], x.line))
            print(f"\n=== {p} ===")
            if profile_lines:
                print(f"  {profile_lines[0]}")
            if not findings:
                print("  通过：未发现机械问题")
            for x in findings:
                total[x.level] += 1
                loc = f"L{x.line:<4}" if x.line else "     "
                print(f"  {x.level:<5} {loc} [{x.kind}] {x.detail}")

    minimal_findings = []
    if documents:
        try:
            minimal_findings = minimal_implementation_findings(
                [document["path"] for document in documents], args.minimal_review,
                args.minimal_report, args.scan_only, args.minimal_carry_from)
        except (OSError, ValueError, TypeError) as exc:
            minimal_findings = [Finding("ERROR", 0, "最小实现闸门", f"MIG000 {exc}")]
        for finding in minimal_findings:
            total[finding.level] += 1
            print(f"  {finding.level:<5} L{finding.line} [{finding.kind}] {finding.detail}")

    if args.reading_report:
        try:
            report = report_template(documents)
            if args.reading_carry_from:
                old = json.loads(Path(args.reading_carry_from).read_text(encoding="utf-8-sig"))
                report, stats = carry_reading(old, report, texts)
                print(carry_summary(stats))
            with Path(args.reading_report).open("x", encoding="utf-8") as report_file:
                json.dump(report, report_file, ensure_ascii=False, indent=2)
                report_file.write("\n")
            print(f"阅读与开头复核报告已生成：{args.reading_report}；未沿用的 review 为 pending，不代表通过")
        except (OSError, ValueError) as exc:
            print(f"[error] 阅读报告创建失败（不覆盖已有文件）：{exc}", file=sys.stderr)
            total["ERROR"] += 1
    if args.scan_only:
        pending = sum(len(d["candidates"]) + int(d["opening"]["required"]) for d in documents)
        pending += sum(1 for finding in minimal_findings if finding.kind.startswith("MIN1"))
        print(f"草稿级：仅执行机械规则；阅读/开头/最小实现候选 {pending} 项未复核；"
              "退出码 0 不表示交付已通过，不能作为整篇交付依据。")
    else:
        print("已执行阅读交付闸门；通过仅表示阅读候选与开头复核记录完备，不保证教学判断正确或已发布。")
    print(f"\n合计：ERROR {total['ERROR']} / WARN {total['WARN']} / INFO {total['INFO']}")
    return 1 if total["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
