"""Check function-purpose docstrings without executing tutorial code."""

import ast
import io
import re
import tokenize

if __package__:
    from .python_gates import parse_example, python_blocks
else:
    from python_gates import parse_example, python_blocks


def check_function_docstrings(lines, scanner):
    """Return PY106 findings for complete custom Python function examples."""
    findings = []
    for block in python_blocks(lines, scanner):
        tree, shift = parse_example(block["code"])
        if tree is None:
            # PY000 already handles unparsable code; do not infer functions from text.
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if shift and node.name == "__fragment__":
                continue
            first = node.body[0]
            is_string = (isinstance(first, ast.Expr)
                         and isinstance(first.value, ast.Constant)
                         and isinstance(first.value.value, str))
            # Signature-only fragments, overloads, Protocol methods and pure stubs
            # have no implementation whose purpose needs documenting here.
            if len(node.body) == 1 and (isinstance(first, ast.Pass) or (
                    isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and first.value.value is Ellipsis)):
                continue
            detail = None
            if not is_string or not ast.get_docstring(node, clean=True).strip():
                detail = f'{node.name}() 缺少非空函数用途docstring；在函数体首条语句使用 """..."""，#注释和路由说明不能替代'
            else:
                source = ast.get_source_segment(block["code"], first.value)
                strings = ([token.string for token in tokenize.generate_tokens(io.StringIO(source).readline)
                            if token.type == tokenize.STRING] if source else [])
                if len(strings) != 1 or not re.match(r'(?i)^[ru]?"""', strings[0]):
                    detail = f'{node.name}() 的函数用途docstring须使用三双引号 """..."""，不能用普通引号、三单引号或拼接字符串代替'
            if detail:
                reason = block["ignores"].get("PY106")
                level = "INFO" if reason else "ERROR"
                if reason:
                    detail = f"仅此代码块：{reason}；{detail}"
                findings.append((level, block["line"] + node.lineno - shift, "PY106", detail))
    return findings
