#!/usr/bin/env python3
"""Static AST complexity checks for Python tutorial blocks and source files.

Supports two entry points:
1. Markdown integration via `check_code_complexity(lines, scanner, config)` (called by check_notes.py):
   - CX101: per-function own cyclomatic complexity (WARN >= 12, ERROR >= 18)
   - CX102: per-function own effective code lines (WARN >= 50, ERROR >= 80)
   - CX103: per-function own control-flow nesting depth (WARN >= 4, ERROR >= 5)
2. Standalone CLI for project Python source files / directories:
   - python scripts/code_complexity.py backend/app [more paths ...]
   - Adds CX104: single-file effective code lines (WARN >= 300, ERROR >= 500)
   - Skips tests/ and test_*.py when scanning directories unless --include-tests is set.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tokenize

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

if __package__:
    from .python_gates import parse_example, python_blocks
else:
    from python_gates import parse_example, python_blocks


DEFAULT_THRESHOLDS = {
    "cc_warn": 12,
    "cc_error": 18,
    "lines_warn": 50,
    "lines_error": 80,
    "depth_warn": 4,
    "depth_error": 5,
    "file_lines_warn": 300,
    "file_lines_error": 500,
}

SKIP_DIR_NAMES = frozenset({
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "build",
    "dist",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
})

NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
TRY_NODES = tuple(t for t in (ast.Try, getattr(ast, "TryStar", None)) if t is not None)
MATCH_NODE = getattr(ast, "Match", None)
MATCH_CASE = getattr(ast, "match_case", None)
MATCH_AS = getattr(ast, "MatchAs", None)
LOOP_NODES = (ast.For, ast.AsyncFor, ast.While)
NON_CODE_TOKENS = frozenset({
    tokenize.ENCODING,
    tokenize.ENDMARKER,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.COMMENT,
})


def resolve_thresholds(config: dict | None) -> tuple[dict[str, int], list[tuple[str, int, str, str]]]:
    """Validate optional python_complexity config; never allow silent disable."""
    thresholds = dict(DEFAULT_THRESHOLDS)
    errors: list[tuple[str, int, str, str]] = []
    if not isinstance(config, dict) or "python_complexity" not in config:
        return thresholds, errors

    raw = config["python_complexity"]
    if not isinstance(raw, dict):
        errors.append(("ERROR", 0, "代码复杂度配置", "python_complexity 必须是对象，且不支持静默关闭"))
        return thresholds, errors

    unknown = sorted(key for key in raw if key not in DEFAULT_THRESHOLDS)
    if unknown:
        errors.append((
            "ERROR",
            0,
            "代码复杂度配置",
            f"python_complexity 包含不支持的配置项：{', '.join(unknown)}",
        ))

    for key in DEFAULT_THRESHOLDS:
        if key not in raw:
            continue
        val = raw[key]
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            errors.append(("ERROR", 0, "代码复杂度配置", f"python_complexity.{key} 必须是正整数"))
            continue
        thresholds[key] = val

    for prefix in ("cc", "lines", "depth", "file_lines"):
        w_key, e_key = f"{prefix}_warn", f"{prefix}_error"
        if thresholds[w_key] > thresholds[e_key]:
            errors.append((
                "ERROR",
                0,
                "代码复杂度配置",
                f"python_complexity.{w_key} ({thresholds[w_key]}) 不能大于 {e_key} ({thresholds[e_key]})",
            ))
            thresholds[w_key] = DEFAULT_THRESHOLDS[w_key]
            thresholds[e_key] = DEFAULT_THRESHOLDS[e_key]

    return thresholds, errors


def _is_unconditional_case(case_node) -> bool:
    """Return True for unguarded wildcard or irrefutable capture patterns (`case _:` / `case x:`)."""
    if MATCH_AS is None or getattr(case_node, "guard", None) is not None:
        return False
    pattern = getattr(case_node, "pattern", None)
    return isinstance(pattern, MATCH_AS) and pattern.pattern is None


def own_cyclomatic_complexity(fn_node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """Compute McCabe cyclomatic complexity for fn_node's own body (excluding decorators/defaults/nested scopes)."""
    complexity = 1

    def visit(node: ast.AST) -> None:
        nonlocal complexity
        if isinstance(node, NESTED_SCOPES):
            return
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert)):
            complexity += 1
        elif MATCH_CASE is not None and isinstance(node, MATCH_CASE):
            if not _is_unconditional_case(node):
                complexity += 1
        elif isinstance(node, ast.BoolOp):
            complexity += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            complexity += 1 + len(node.ifs)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in fn_node.body:
        visit(stmt)
    return complexity


def _is_elif_node(if_node: ast.If, source_lines: list[str] | None) -> bool:
    if not source_lines or not (1 <= if_node.lineno <= len(source_lines)):
        return True
    return source_lines[if_node.lineno - 1].lstrip().startswith("elif")


def own_control_flow_depth(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    source_lines: list[str] | None = None,
) -> int:
    """Compute max control-flow nesting depth for fn_node's own body.

    Counts if/for/async for/while/try/match. Chained `elif` stays at the same depth
    as its leading `if`, `else:` containing a nested `if` increments depth, and flat
    `with` context managers do not add nesting depth.
    """
    increment_nodes = LOOP_NODES + TRY_NODES + ((MATCH_NODE,) if MATCH_NODE is not None else ())

    def walk(node: ast.AST, depth: int) -> int:
        if isinstance(node, NESTED_SCOPES):
            return depth
        if isinstance(node, ast.If):
            best = depth + 1
            for stmt in node.body:
                best = max(best, walk(stmt, depth + 1))
            orelse = node.orelse
            while len(orelse) == 1 and isinstance(orelse[0], ast.If) and _is_elif_node(orelse[0], source_lines):
                elif_node = orelse[0]
                for stmt in elif_node.body:
                    best = max(best, walk(stmt, depth + 1))
                orelse = elif_node.orelse
            for stmt in orelse:
                best = max(best, walk(stmt, depth + 1))
            return best
        if isinstance(node, increment_nodes):
            best = depth + 1
            for child in ast.iter_child_nodes(node):
                best = max(best, walk(child, depth + 1))
            return best
        best = depth
        for child in ast.iter_child_nodes(node):
            best = max(best, walk(child, depth))
        return best

    best = 0
    for stmt in fn_node.body:
        best = max(best, walk(stmt, 0))
    return best


def _node_line_span(node: ast.AST) -> range:
    start = node.lineno
    decorators = getattr(node, "decorator_list", ())
    if decorators:
        start = min(start, *(d.lineno for d in decorators if hasattr(d, "lineno")))
    end = getattr(node, "end_lineno", None) or node.lineno
    return range(start, end + 1)


def _tokenize_source(source: str) -> list[tokenize.TokenInfo] | None:
    try:
        return list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError):
        return None


def _effective_line_numbers(
    source: str,
    *,
    tokens: list[tokenize.TokenInfo] | None = None,
    skip_string_range: tuple[tuple[int, int], tuple[int, int]] | None = None,
) -> set[int]:
    """Return 1-based line numbers containing at least one real code token."""
    tok_list = tokens if tokens is not None else _tokenize_source(source)
    if tok_list is None:
        return {
            idx for idx, line in enumerate(source.splitlines(), start=1)
            if line.strip() and not line.strip().startswith("#")
        }

    lines: set[int] = set()
    for tok in tok_list:
        if tok.type in NON_CODE_TOKENS:
            continue
        if (skip_string_range is not None
                and tok.type == tokenize.STRING
                and tok.start >= skip_string_range[0]
                and tok.end <= skip_string_range[1]):
            continue
        if tok.type == tokenize.STRING:
            for offset, part in enumerate(tok.string.splitlines()):
                if part.strip():
                    lines.add(tok.start[0] + offset)
        else:
            lines.update(range(tok.start[0], tok.end[0] + 1))
    return lines


def _docstring_range(fn_node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[tuple[int, int], tuple[int, int]] | None:
    if not fn_node.body:
        return None
    first = fn_node.body[0]
    if (isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)):
        end_line = first.value.end_lineno or first.value.lineno
        end_col = first.value.end_col_offset if first.value.end_col_offset is not None else 10**9
        return ((first.value.lineno, first.value.col_offset), (end_line, end_col))
    return None


def own_effective_lines(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    source: str,
    *,
    tokens: list[tokenize.TokenInfo] | None = None,
) -> int:
    """Count non-blank, non-comment code lines owned by fn_node (excluding docstring and nested scopes)."""
    nested_lines: set[int] = set()

    def mark_nested(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, NESTED_SCOPES):
                nested_lines.update(_node_line_span(child))
            else:
                mark_nested(child)

    mark_nested(fn_node)
    code_lines = _effective_line_numbers(source, tokens=tokens, skip_string_range=_docstring_range(fn_node))
    end_line = fn_node.end_lineno or fn_node.lineno
    return sum(1 for ln in code_lines if fn_node.lineno <= ln <= end_line and ln not in nested_lines)


def file_effective_lines(source: str, *, tokens: list[tokenize.TokenInfo] | None = None) -> int:
    """Count non-blank, non-comment code lines in a Python source file."""
    return len(_effective_line_numbers(source, tokens=tokens))


def _function_touches_changes(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    changed_lines: set[int],
    deletion_anchors: set[int] | None = None,
) -> bool:
    span = _node_line_span(node)
    if any(ln in changed_lines for ln in span):
        return True
    if deletion_anchors:
        # Deletion-only hunk at a function's closing line (`anchor == end_lineno`) indicates
        # a deleted sibling AFTER the function; only match deletions strictly inside the body.
        return any(span.start <= ln < span.stop - 1 for ln in deletion_anchors)
    return False


def _function_findings(
    tree: ast.AST,
    source: str,
    thresholds: dict[str, int],
    *,
    tokens: list[tokenize.TokenInfo] | None = None,
    line_offset: int = 0,
    shift: int = 0,
    ignores: dict[str, str] | None = None,
    changed_lines: set[int] | None = None,
    deletion_anchors: set[int] | None = None,
) -> list[tuple[str, int, str, str]]:
    findings: list[tuple[str, int, str, str]] = []
    ignore_map = ignores or {}
    source_lines = source.splitlines()
    tok_list = tokens if tokens is not None else _tokenize_source(source)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if shift and node.name == "__fragment__":
            continue
        if changed_lines is not None and not _function_touches_changes(node, changed_lines, deletion_anchors):
            continue
        cc = own_cyclomatic_complexity(node)
        eff = own_effective_lines(node, source, tokens=tok_list)
        depth = own_control_flow_depth(node, source_lines)
        line_no = line_offset + node.lineno - shift

        checks = (
            (
                "CX101",
                cc,
                thresholds["cc_warn"],
                thresholds["cc_error"],
                f"{node.name}() 自身圈复杂度为 {cc}（告警 >= {thresholds['cc_warn']}，阻断 >= {thresholds['cc_error']}）；"
                "先核对是否存在独立子职责可拆出，勿为消告警硬拆单次辅助函数，保留时须配分阶段注释并按需辅以前置原理图",
            ),
            (
                "CX102",
                eff,
                thresholds["lines_warn"],
                thresholds["lines_error"],
                f"{node.name}() 自身有效代码为 {eff} 行（不含空行/注释/docstring，告警 >= {thresholds['lines_warn']}，阻断 >= {thresholds['lines_error']}）；"
                "若包含多个独立阶段请按职责拆分，不可拆主流程须配分阶段注释并按需辅以前置原理图",
            ),
            (
                "CX103",
                depth,
                thresholds["depth_warn"],
                thresholds["depth_error"],
                f"{node.name}() 控制流嵌套深度为 {depth} 层（告警 >= {thresholds['depth_warn']}，阻断 >= {thresholds['depth_error']}）；"
                "优先用卫语句提前返回或拆分独立分支降低阅读负担",
            ),
        )
        for rule_id, value, warn_limit, error_limit, detail in checks:
            if value < warn_limit:
                continue
            reason = ignore_map.get(rule_id)
            if reason:
                findings.append(("INFO", line_no, rule_id, f"仅此代码块：{reason}；{detail}"))
            else:
                level = "ERROR" if value >= error_limit else "WARN"
                findings.append((level, line_no, rule_id, detail))
    return findings


def check_code_complexity(lines: list[str], scanner, config: dict | None = None) -> list[tuple[str, int, str, str]]:
    """Return CX101-CX103 findings for Python fenced code blocks in a Markdown document."""
    thresholds, findings = resolve_thresholds(config)
    for block in python_blocks(lines, scanner):
        tree, shift = parse_example(block["code"])
        if tree is None:
            # PY000 already reports syntax failures in Python fences.
            continue
        findings.extend(_function_findings(
            tree,
            block["code"],
            thresholds,
            line_offset=block["line"],
            shift=shift,
            ignores=block["ignores"],
        ))
    return findings


def _decode_python_bytes(raw: bytes) -> str:
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    return raw.decode(encoding)


def check_python_source(
    source_bytes: bytes,
    label: str,
    config: dict | None = None,
    *,
    changed_lines: set[int] | None = None,
    deletion_anchors: set[int] | None = None,
) -> tuple[list[tuple[str, int, str, str]], dict]:
    """Analyze Python source bytes for CX101-CX104 (or changed functions only when changed_lines is set)."""
    thresholds, findings = resolve_thresholds(config)
    summary = {
        "file": label,
        "total_lines": 0,
        "effective_lines": 0,
        "functions": 0,
        "max_cc": 0,
        "max_func_lines": 0,
        "max_depth": 0,
    }
    try:
        text = _decode_python_bytes(source_bytes)
    except (SyntaxError, LookupError, UnicodeDecodeError) as exc:
        findings.append(("ERROR", 1, "CX000", f"Python 源码读取或编码解码失败：{exc}"))
        return findings, summary

    source_lines = text.splitlines()
    tokens = _tokenize_source(text)
    eff_file = file_effective_lines(text, tokens=tokens)
    summary["total_lines"] = len(source_lines)
    summary["effective_lines"] = eff_file

    if changed_lines is None and eff_file >= thresholds["file_lines_warn"]:
        level = "ERROR" if eff_file >= thresholds["file_lines_error"] else "WARN"
        findings.append((
            level,
            1,
            "CX104",
            f"单文件有效代码为 {eff_file} 行（不含空行与注释，告警 >= {thresholds['file_lines_warn']}，阻断 >= {thresholds['file_lines_error']}）；"
            "检查是否混杂了多个独立业务职责并按模块边界拆分",
        ))

    try:
        tree = ast.parse(source_bytes, filename=label)
    except SyntaxError as exc:
        findings.append(("ERROR", exc.lineno or 1, "CX000", f"Python 语法无法解析：{exc.msg}"))
        return findings, summary

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if changed_lines is not None and not _function_touches_changes(node, changed_lines, deletion_anchors):
                continue
            summary["functions"] += 1
            summary["max_cc"] = max(summary["max_cc"], own_cyclomatic_complexity(node))
            summary["max_func_lines"] = max(summary["max_func_lines"], own_effective_lines(node, text, tokens=tokens))
            summary["max_depth"] = max(summary["max_depth"], own_control_flow_depth(node, source_lines))

    findings.extend(_function_findings(tree, text, thresholds, tokens=tokens, changed_lines=changed_lines, deletion_anchors=deletion_anchors))
    return findings, summary


def check_python_file(
    path: Path,
    config: dict | None = None,
    *,
    changed_lines: set[int] | None = None,
    deletion_anchors: set[int] | None = None,
) -> tuple[list[tuple[str, int, str, str]], dict]:
    """Analyze a standalone .py source file for CX101-CX104 (or changed functions only when changed_lines is set)."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [("ERROR", 1, "CX000", f"Python 源码读取或编码解码失败：{exc}")], {
            "file": str(path),
            "total_lines": 0,
            "effective_lines": 0,
            "functions": 0,
            "max_cc": 0,
            "max_func_lines": 0,
            "max_depth": 0,
        }
    return check_python_source(raw, str(path), config, changed_lines=changed_lines, deletion_anchors=deletion_anchors)


def _is_test_path(path: Path, root: Path) -> bool:
    rel_parts = path.relative_to(root).parts
    if any(part.lower() in {"tests", "test"} for part in rel_parts[:-1]):
        return True
    name = path.name.lower()
    return name.startswith("test_") or name.endswith("_test.py")


def iter_python_files(targets: list[Path], *, include_tests: bool = False) -> list[Path]:
    """Collect .py files from file/directory targets in deterministic order."""
    collected: list[Path] = []
    seen: set[Path] = set()
    for target in targets:
        resolved = target.resolve()
        if resolved.is_file():
            if resolved.suffix == ".py" and resolved not in seen:
                collected.append(resolved)
                seen.add(resolved)
        elif resolved.is_dir():
            for py_file in sorted(resolved.rglob("*.py")):
                if not py_file.is_file():
                    continue
                rel_parts = py_file.relative_to(resolved).parts
                if any(part in SKIP_DIR_NAMES for part in rel_parts[:-1]):
                    continue
                if not include_tests and _is_test_path(py_file, resolved):
                    continue
                real = py_file.resolve()
                if real not in seen:
                    collected.append(real)
                    seen.add(real)
    return collected


def _load_cli_config(config_path: str | None) -> dict:
    if not config_path:
        return {}
    data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("配置文件根节点必须是 JSON 对象")
    return data


DIFF_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _resolve_git_toplevel(start: Path) -> Path:
    probe = start.resolve()
    cwd = probe if probe.is_dir() else probe.parent
    res = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode == 0 and res.stdout.strip():
        return Path(res.stdout.strip()).resolve()
    return cwd


def _right_commit_of_range(rev_range: str) -> str | None:
    if rev_range.upper() == "WORKTREE":
        return None
    for sep in ("...", ".."):
        if sep in rev_range:
            right = rev_range.split(sep, 1)[1].strip()
            return right or "HEAD"
    return None


def parse_git_diff_changes(
    diff_text: str,
    repo_root: Path,
    *,
    require_on_disk: bool = True,
) -> dict[Path, tuple[set[int], set[int]]]:
    """Parse `git -c core.quotepath=false diff --unified=0` into `{py_path: (added_or_modified_lines, deletion_anchors)}`."""
    changed: dict[Path, tuple[set[int], set[int]]] = {}
    current_path: Path | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target == "/dev/null":
                current_path = None
                continue
            if target.startswith('"') and target.endswith('"'):
                target = target[1:-1]
            if target.startswith("b/"):
                target = target[2:]
            candidate = (repo_root / target).resolve()
            if candidate.suffix == ".py" and (not require_on_disk or candidate.is_file()):
                current_path = candidate
            else:
                current_path = None
            continue
        if current_path is None:
            continue
        m = DIFF_HUNK_RE.match(line)
        if not m:
            continue
        start = int(m.group(1))
        count = int(m.group(2)) if m.group(2) is not None else 1
        added_lines, del_anchors = changed.setdefault(current_path, (set(), set()))
        if count == 0:
            if start >= 1:
                del_anchors.add(start)
        else:
            added_lines.update(range(start, start + count))
    return changed


def parse_git_diff_changed_lines(
    diff_text: str,
    repo_root: Path,
    *,
    require_on_disk: bool = True,
) -> dict[Path, set[int]]:
    """Compatibility helper returning union of added/modified lines and deletion anchors per `.py` file."""
    return {
        p: added | dels
        for p, (added, dels) in parse_git_diff_changes(diff_text, repo_root, require_on_disk=require_on_disk).items()
    }


def collect_git_diff_lines(
    repo_root: Path,
    rev_range: str,
    *,
    scope_paths: list[Path] | None = None,
    include_tests: bool = False,
) -> tuple[Path, dict[Path, tuple[set[int], set[int]]], str | None]:
    """Run `git diff --unified=0` and return `(toplevel, changed_map, right_rev_or_none)`."""
    root = _resolve_git_toplevel(repo_root)
    right_rev = _right_commit_of_range(rev_range)
    pathspecs: list[str] = []
    if scope_paths:
        for p in scope_paths:
            resolved = p.resolve()
            try:
                pathspecs.append(resolved.relative_to(root).as_posix())
            except ValueError:
                pathspecs.append(str(p))
    else:
        pathspecs.append("*.py")

    cmd = ["git", "-C", str(root), "-c", "core.quotepath=false", "diff", "--unified=0", "--no-color", "--no-renames"]
    cmd.append("HEAD" if rev_range.upper() == "WORKTREE" else rev_range)
    cmd.append("--")
    cmd.extend(pathspecs)

    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise ValueError(f"git diff 执行失败（{result.returncode}）：{result.stderr.strip()}")
    raw_map = parse_git_diff_changes(result.stdout, root, require_on_disk=(right_rev is None))

    if rev_range.upper() == "WORKTREE":
        untracked_cmd = ["git", "-C", str(root), "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard", "--", *pathspecs]
        untracked = subprocess.run(untracked_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if untracked.returncode == 0:
            for rel in untracked.stdout.splitlines():
                rel = rel.strip()
                if not rel.endswith(".py"):
                    continue
                candidate = (root / rel).resolve()
                if candidate.is_file() and candidate not in raw_map:
                    line_count = len(candidate.read_bytes().splitlines()) or 1
                    raw_map[candidate] = (set(range(1, line_count + 1)), set())

    filtered: dict[Path, tuple[set[int], set[int]]] = {}
    for py_file, pair in sorted(raw_map.items()):
        try:
            rel_parts = py_file.relative_to(root).parts
        except ValueError:
            rel_parts = py_file.parts
        if any(part in SKIP_DIR_NAMES for part in rel_parts[:-1]):
            continue
        if not include_tests and _is_test_path(py_file, root if py_file.is_relative_to(root) else py_file.parent):
            continue
        filtered[py_file] = pair
    return root, filtered, right_rev


def _read_git_blob(repo_root: Path, rev: str, py_file: Path) -> bytes:
    rel = py_file.resolve().relative_to(repo_root.resolve()).as_posix()
    res = subprocess.run(
        ["git", "-C", str(repo_root), "show", f"{rev}:{rel}"],
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        raise OSError(f"无法读取提交 {rev} 中的 {rel}")
    return res.stdout


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="检测 Python 工程源码的单文件长度（CX104）与函数复杂度（CX101-CX103）。"
    )
    parser.add_argument("paths", nargs="*", help="一个或多个 .py 文件或源码目录（使用 --git-diff 时可省略以扫描全仓）")
    parser.add_argument("--config", help="可选 .formal-docs.json 路径")
    parser.add_argument("--git-diff", dest="git_diff", help="仅检查指定 git diff 范围改动过的函数（如 lesson-09..lesson-10 或 WORKTREE）")
    parser.add_argument("--repo-root", type=Path, default=None, help="配合 --git-diff 使用的 Git 仓库根目录（默认当前目录或首个路径父目录）")
    parser.add_argument("--include-tests", action="store_true", help="扫描目录时一并纳入 tests/ 与 test_*.py")
    parser.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出检测结果")
    for key in DEFAULT_THRESHOLDS:
        parser.add_argument(f"--{key.replace('_', '-')}", type=int, default=None, help=f"覆盖 {key} 阈值")
    return parser


def _merge_cli_config(args: argparse.Namespace) -> dict:
    cfg = _load_cli_config(args.config)
    overrides = {
        key: getattr(args, key)
        for key in DEFAULT_THRESHOLDS
        if getattr(args, key) is not None
    }
    if not overrides:
        return cfg
    # Preserve invalid non-dict config so resolve_thresholds still reports ERROR.
    if "python_complexity" in cfg and not isinstance(cfg["python_complexity"], dict):
        return cfg
    merged = dict(cfg.get("python_complexity", {}))
    merged.update(overrides)
    return {**cfg, "python_complexity": merged}


def _scan_files(
    files: list[Path],
    cfg: dict,
    *,
    as_json: bool,
    changed_map: dict[Path, tuple[set[int], set[int]]] | None = None,
    git_blob_source: tuple[Path, str] | None = None,
) -> tuple[list[dict], dict[str, int]]:
    totals = {"ERROR": 0, "WARN": 0, "INFO": 0}
    report_files: list[dict] = []
    for py_file in files:
        if changed_map is not None:
            changed_lines, del_anchors = changed_map.get(py_file, (set(), set()))
        else:
            changed_lines, del_anchors = None, None
        if git_blob_source is not None:
            repo_root, rev = git_blob_source
            try:
                blob = _read_git_blob(repo_root, rev, py_file)
                file_findings, summary = check_python_source(
                    blob,
                    f"{rev}:{py_file.relative_to(repo_root).as_posix()}",
                    cfg,
                    changed_lines=changed_lines,
                    deletion_anchors=del_anchors,
                )
            except OSError as exc:
                file_findings = [("ERROR", 1, "CX000", str(exc))]
                summary = {"file": str(py_file), "total_lines": 0, "effective_lines": 0, "functions": 0, "max_cc": 0, "max_func_lines": 0, "max_depth": 0}
        else:
            file_findings, summary = check_python_file(py_file, cfg, changed_lines=changed_lines, deletion_anchors=del_anchors)
        for level, _, _, _ in file_findings:
            if level in totals:
                totals[level] += 1
        report_files.append({
            **summary,
            "findings": [
                {"level": level, "line": line, "rule": rule, "detail": detail}
                for level, line, rule, detail in file_findings
            ],
        })
        if not as_json and file_findings:
            print(f"\n=== {summary['file']} (effective={summary['effective_lines']}L, funcs={summary['functions']}, max_cc={summary['max_cc']}) ===")
            for level, line, rule, detail in sorted(file_findings, key=lambda x: (x[1], x[2])):
                print(f"  {level:<5} L{line:<4} [{rule}] {detail}")
    return report_files, totals


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        cfg = _merge_cli_config(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR 配置读取失败：{exc}", file=sys.stderr)
        return 1

    _, cfg_errors = resolve_thresholds(cfg)
    if cfg_errors:
        for level, _, rule, detail in cfg_errors:
            print(f"{level} [{rule}] {detail}", file=sys.stderr)
        return 1

    if not args.git_diff and not args.paths:
        print("ERROR 请提供至少一个 .py 文件/目录，或使用 --git-diff", file=sys.stderr)
        return 1

    targets = [Path(p) for p in args.paths]
    missing = [str(p) for p in targets if not p.exists()]
    if missing:
        print(f"ERROR 路径不存在：{', '.join(missing)}", file=sys.stderr)
        return 1

    changed_map: dict[Path, tuple[set[int], set[int]]] | None = None
    git_blob_source: tuple[Path, str] | None = None
    if args.git_diff:
        start_dir = args.repo_root or (targets[0] if targets else Path.cwd())
        try:
            toplevel, changed_map, right_rev = collect_git_diff_lines(
                start_dir,
                args.git_diff,
                scope_paths=targets or None,
                include_tests=args.include_tests,
            )
        except ValueError as exc:
            print(f"ERROR {exc}", file=sys.stderr)
            return 1
        if right_rev is not None:
            git_blob_source = (toplevel, right_rev)
        files = sorted(changed_map.keys())
    else:
        files = iter_python_files(targets, include_tests=args.include_tests)

    if not files:
        if args.as_json:
            print(json.dumps({"files": [], "totals": {"ERROR": 0, "WARN": 0, "INFO": 0}}, ensure_ascii=False, indent=2))
        else:
            print("未找到可扫描的 .py 文件。")
        return 0

    report_files, totals = _scan_files(files, cfg, as_json=args.as_json, changed_map=changed_map, git_blob_source=git_blob_source)
    if args.as_json:
        print(json.dumps({"files": report_files, "totals": totals}, ensure_ascii=False, indent=2))
    else:
        mode_label = "（仅改动函数）" if args.git_diff else ""
        print(f"\n扫描 {len(files)} 个文件{mode_label}，合计：ERROR {totals['ERROR']} / WARN {totals['WARN']} / INFO {totals['INFO']}")
    return 1 if totals["ERROR"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
