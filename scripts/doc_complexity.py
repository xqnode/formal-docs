"""Whole-article complexity checks (DOC101-DOC104) and document profile summary."""

from __future__ import annotations

import ast
import re

if __package__:
    from .code_complexity import own_cyclomatic_complexity
    from .python_gates import parse_example, python_blocks
    from .reading_burden import (
        HEADING,
        _clean_paragraph_for_readability,
        _readability_paragraphs,
        image_spans,
        normalized_source,
        sections_from,
    )
else:
    from code_complexity import own_cyclomatic_complexity
    from python_gates import parse_example, python_blocks
    from reading_burden import (
        HEADING,
        _clean_paragraph_for_readability,
        _readability_paragraphs,
        image_spans,
        normalized_source,
        sections_from,
    )


DOC_RULES = frozenset({"DOC101", "DOC102", "DOC103", "DOC104"})
DOC_IGNORE_ALLOWED_KEYS = frozenset({"rules", "reason"})

DEFAULT_THRESHOLDS = {
    "prose_warn": 8000,
    "prose_error": 12000,
    "sum_cc_warn": 50,
    "sum_cc_error": 80,
    "h3_warn": 14,
    "h4_warn": 1,
    "visual_min_prose": 5000,
    "lines_per_visual_warn": 180,
}

DOC_IGNORE_COMMENT = re.compile(
    r"^ {0,3}<!--\s*formal-docs:\s*doc-complexity-ignore\b(.*?)-->\s*$",
    re.I,
)
DOC_IGNORE_OPEN_MULTILINE = re.compile(
    r"^ {0,3}<!--\s*formal-docs:\s*doc-complexity-ignore\b",
    re.I,
)
DOC_IGNORE_ATTR_PAIR = re.compile(r'([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*"([^"]*)"')
HTML_COMMENT_OPEN = re.compile(r"^ {0,3}<!--")


def resolve_doc_thresholds(config: dict | None) -> tuple[dict[str, int], list[tuple[str, int, str, str]]]:
    """Validate optional doc_complexity config; never allow silent disable."""
    thresholds = dict(DEFAULT_THRESHOLDS)
    errors: list[tuple[str, int, str, str]] = []
    if not isinstance(config, dict) or "doc_complexity" not in config:
        return thresholds, errors

    raw = config["doc_complexity"]
    if not isinstance(raw, dict):
        errors.append(("ERROR", 0, "整篇复杂度配置", "doc_complexity 必须是对象，且不支持静默关闭"))
        return thresholds, errors

    unknown = sorted(key for key in raw if key not in DEFAULT_THRESHOLDS)
    if unknown:
        errors.append((
            "ERROR",
            0,
            "整篇复杂度配置",
            f"doc_complexity 包含不支持的配置项：{', '.join(unknown)}",
        ))

    for key in DEFAULT_THRESHOLDS:
        if key not in raw:
            continue
        val = raw[key]
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            errors.append(("ERROR", 0, "整篇复杂度配置", f"doc_complexity.{key} 必须是正整数"))
            continue
        thresholds[key] = val

    for prefix in ("prose", "sum_cc"):
        w_key, e_key = f"{prefix}_warn", f"{prefix}_error"
        if thresholds[w_key] > thresholds[e_key]:
            errors.append((
                "ERROR",
                0,
                "整篇复杂度配置",
                f"doc_complexity.{w_key} ({thresholds[w_key]}) 不能大于 {e_key} ({thresholds[e_key]})",
            ))
            thresholds[w_key] = DEFAULT_THRESHOLDS[w_key]
            thresholds[e_key] = DEFAULT_THRESHOLDS[e_key]

    return thresholds, errors


def _frontmatter_end(lines: list[str]) -> int:
    if lines and lines[0].strip() == "---":
        for idx, line in enumerate(lines[1:], start=2):
            if line.strip() in {"---", "..."}:
                return idx
    return 0


def _parse_strict_attrs(attr_text: str) -> dict[str, str] | None:
    """Parse key=\"value\" attributes strictly; reject malformed tokens or unknown keys."""
    attrs: dict[str, str] = {}
    pos = 0
    text = attr_text.strip()
    while pos < len(text):
        match = DOC_IGNORE_ATTR_PAIR.match(text, pos)
        if not match:
            return None
        key, value = match.group(1), match.group(2)
        if key not in DOC_IGNORE_ALLOWED_KEYS or key in attrs:
            return None
        attrs[key] = value
        pos = match.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return attrs


def _extract_ignore_entries(attr_text: str) -> tuple[list[str], str] | None:
    """Validate attributes of a single doc-complexity-ignore tag; return (rules, reason) or None."""
    attrs = _parse_strict_attrs(attr_text)
    if attrs is None:
        return None
    rules_raw = attrs.get("rules", "").strip()
    reason = attrs.get("reason", "").strip()
    rule_list = [item.strip() for item in rules_raw.split(",") if item.strip()]
    if not rule_list or not reason or any(r not in DOC_RULES for r in rule_list):
        return None
    return rule_list, reason


def _parse_doc_ignores(lines: list[str]) -> tuple[dict[str, str], list[tuple[str, int, str, str]]]:
    """Parse top-of-document single-line doc-complexity-ignore comments (before first prose/heading)."""
    ignores: dict[str, str] = {}
    errors: list[tuple[str, int, str, str]] = []
    start_idx = _frontmatter_end(lines)
    in_html_comment = False

    for line_no, raw in enumerate(lines[start_idx:], start=start_idx + 1):
        if in_html_comment:
            in_html_comment = "-->" not in raw
            continue
        if not raw.strip():
            continue
        match = DOC_IGNORE_COMMENT.fullmatch(raw)
        if match:
            parsed = _extract_ignore_entries(match[1])
            if parsed is None:
                errors.append((
                    "ERROR",
                    line_no,
                    "整篇复杂度豁免",
                    'doc-complexity-ignore 仅支持 rules（DOC101-DOC104）与非空 reason 两个属性，不支持 ALL',
                ))
                continue
            for rule_id in parsed[0]:
                ignores[rule_id] = parsed[1]
            continue
        if DOC_IGNORE_OPEN_MULTILINE.match(raw):
            errors.append((
                "ERROR",
                line_no,
                "整篇复杂度豁免",
                'doc-complexity-ignore 必须写成单行 HTML 注释，不能跨行书写',
            ))
            in_html_comment = "-->" not in raw
            continue
        if HTML_COMMENT_OPEN.match(raw):
            in_html_comment = "-->" not in raw
            continue
        break
    return ignores, errors


def _mask_frontmatter_lines(lines: list[str]) -> list[str]:
    """Replace YAML frontmatter lines with blanks to preserve 1-based line numbers without leaking fences."""
    fm_end = _frontmatter_end(lines)
    if fm_end <= 0:
        return lines
    return [""] * fm_end + lines[fm_end:]


def _heading_stats(masked_lines: list[str], scanner) -> tuple[int, int, int, int]:
    """Count H2, H3, H4+ headings outside YAML frontmatter, quotes, lists, and code blocks."""
    h2 = h3 = h4_plus = 0
    first_h4_line = 0
    for number, line, kind, context in scanner(masked_lines, normalized=True):
        if kind != "text":
            continue
        if any(item[0] in {"quote", "list"} for item in context):
            continue
        match = HEADING.match(line)
        if not match:
            continue
        level = len(match[1])
        if level == 2:
            h2 += 1
        elif level == 3:
            h3 += 1
        elif level >= 4:
            h4_plus += 1
            if not first_h4_line:
                first_h4_line = number
    return h2, h3, h4_plus, first_h4_line


def _python_complexity_totals(masked_lines: list[str], scanner) -> tuple[int, int]:
    """Count Python functions and cumulative own cyclomatic complexity across Markdown Python fences."""
    func_count = 0
    sum_cc = 0
    for block in python_blocks(masked_lines, scanner):
        tree, shift = parse_example(block["code"])
        if tree is None:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if shift and node.name == "__fragment__":
                continue
            func_count += 1
            sum_cc += own_cyclomatic_complexity(node)
    return func_count, sum_cc


def _burden_grade(metrics: dict, thresholds: dict[str, int]) -> str:
    prose = metrics["prose_chars"]
    code = metrics["code_lines"]
    sum_cc = metrics["py_sum_cc"]
    if (prose >= thresholds["prose_warn"]
            or sum_cc >= thresholds["sum_cc_warn"]
            or code > 320
            or (prose >= 9000 and sum_cc >= 40)):
        return "重"
    if prose >= 5000 or code >= 150 or sum_cc >= 25:
        return "中"
    return "轻"


def _collect_doc_metrics(
    normalized: str,
    lines: list[str],
    scanner,
    thresholds: dict[str, int],
) -> tuple[dict, int]:
    """Collect whole-article structural, prose, visual, and Python complexity metrics."""
    masked_lines = _mask_frontmatter_lines(lines)
    sections = sections_from(normalized, scanner)
    prose_chars = sum(
        _clean_paragraph_for_readability(block_text)[0]
        for _, block_text, _ in _readability_paragraphs(normalized, scanner)
    )
    code_lines = sum(
        len(block.text.splitlines())
        for sec in sections
        for block in sec.blocks
        if block.kind == "code"
    )
    visuals = sum(
        1 if block.language == "mermaid" else max(1, len(image_spans(block.text)))
        for sec in sections
        for block in sec.blocks
        if block.kind == "visual"
    )
    tables = sum(
        1
        for sec in sections
        for block in sec.blocks
        if block.kind == "table"
    )
    total_lines = len(lines)
    h2, h3, h4_plus, first_h4_line = _heading_stats(masked_lines, scanner)
    py_funcs, py_sum_cc = _python_complexity_totals(masked_lines, scanner)
    lines_per_visual = round(total_lines / visuals) if visuals else total_lines

    metrics = {
        "total_lines": total_lines,
        "prose_chars": prose_chars,
        "code_lines": code_lines,
        "visuals": visuals,
        "tables": tables,
        "h2": h2,
        "h3": h3,
        "h4_plus": h4_plus,
        "py_functions": py_funcs,
        "py_sum_cc": py_sum_cc,
        "lines_per_visual": lines_per_visual,
    }
    metrics["burden_grade"] = _burden_grade(metrics, thresholds)
    return metrics, first_h4_line


def _evaluate_doc_rules(
    metrics: dict,
    first_h4_line: int,
    thresholds: dict[str, int],
    ignores: dict[str, str],
) -> list[tuple[str, int, str, str]]:
    """Evaluate DOC101-DOC104 rules against collected document metrics."""
    findings: list[tuple[str, int, str, str]] = []

    def emit(rule_id: str, level: str, line_no: int, detail: str) -> None:
        reason = ignores.get(rule_id)
        if reason:
            findings.append(("INFO", line_no, "整篇复杂度", f"{rule_id} 仅此文档：{reason}；{detail}"))
        else:
            findings.append((level, line_no, "整篇复杂度", f"{rule_id} {detail}"))

    prose_chars = metrics["prose_chars"]
    if prose_chars >= thresholds["prose_warn"]:
        level = "ERROR" if prose_chars >= thresholds["prose_error"] else "WARN"
        emit(
            "DOC101",
            level,
            1,
            f"整篇正文字数达 {prose_chars} 字（告警 >= {thresholds['prose_warn']}，阻断 >= {thresholds['prose_error']}）；"
            "篇幅偏重易劝退，建议删去与图/码重复的复述，或拆分为两节",
        )

    py_sum_cc = metrics["py_sum_cc"]
    if py_sum_cc >= thresholds["sum_cc_warn"]:
        level = "ERROR" if py_sum_cc >= thresholds["sum_cc_error"] else "WARN"
        emit(
            "DOC102",
            level,
            1,
            f"全篇 Python 函数累计圈复杂度达 {py_sum_cc}（{metrics['py_functions']} 个函数，告警 >= {thresholds['sum_cc_warn']}，阻断 >= {thresholds['sum_cc_error']}）；"
            "逻辑分支总量偏重，建议精简非主线代码展示或拆分课节",
        )

    if metrics["h4_plus"] >= thresholds["h4_warn"]:
        emit(
            "DOC103",
            "WARN",
            first_h4_line or 1,
            f"正文出现 {metrics['h4_plus']} 处四级及以下标题（####）；层级过深会增加跳读负担，建议控制在 H2/H3 两层",
        )
    if metrics["h3"] >= thresholds["h3_warn"]:
        emit(
            "DOC103",
            "WARN",
            1,
            f"全篇 H3 小节达 {metrics['h3']} 个（建议不超过 {thresholds['h3_warn'] - 1} 个）；章节切分偏碎，建议合并关联主题或拆节",
        )

    if prose_chars >= thresholds["visual_min_prose"]:
        visuals = metrics["visuals"]
        total_lines = metrics["total_lines"]
        if visuals == 0:
            emit(
                "DOC104",
                "WARN",
                1,
                f"长文正文达 {prose_chars} 字且全篇无图解；建议按核心流程或状态变化补 1～2 张原理/结构图降低纯文字负担",
            )
        elif total_lines / visuals > thresholds["lines_per_visual_warn"]:
            emit(
                "DOC104",
                "WARN",
                1,
                f"长文平均每 {metrics['lines_per_visual']} 行才出现 1 张图（{total_lines} 行 / {visuals} 图，建议不超过 {thresholds['lines_per_visual_warn']} 行/图）；"
                "可复核大段纯文字区是否适合用图替代",
            )
    return findings


def analyze_doc_complexity(
    text: str,
    scanner,
    config: dict | None = None,
) -> tuple[dict, list[tuple[str, int, str, str]]]:
    """Compute whole-article metrics and return (metrics, DOC101-DOC104 findings)."""
    normalized = normalized_source(text)
    lines = normalized.splitlines()
    thresholds, findings = resolve_doc_thresholds(config)
    ignores, ignore_errors = _parse_doc_ignores(lines)
    findings.extend(ignore_errors)
    metrics, first_h4_line = _collect_doc_metrics(normalized, lines, scanner, thresholds)
    findings.extend(_evaluate_doc_rules(metrics, first_h4_line, thresholds, ignores))
    return metrics, findings


def check_doc_complexity(text: str, scanner, config: dict | None = None) -> list[tuple[str, int, str, str]]:
    """Return DOC101-DOC104 whole-article complexity findings."""
    _, findings = analyze_doc_complexity(text, scanner, config)
    return findings


def format_doc_profile(metrics: dict, visual_pressure: dict[str, int] | None = None) -> str:
    """Render a compact one-line whole-article complexity profile."""
    base = (
        f"文档画像：{metrics['total_lines']} 行 | 正文 {metrics['prose_chars']} 字 | 代码 {metrics['code_lines']} 行 | "
        f"{metrics['visuals']} 图 {metrics['tables']} 表 | H2/H3/H4+={metrics['h2']}/{metrics['h3']}/{metrics['h4_plus']} | "
        f"PY {metrics['py_functions']} 函数 SumCC={metrics['py_sum_cc']} | 综合负担：{metrics['burden_grade']}"
    )
    if visual_pressure is not None:
        base += (
            f" | 视觉压迫：胶囊墙 {visual_pressure.get('capsule_wall', 0)} / "
            f"砖头段 {visual_pressure.get('brick_para', 0)} / "
            f"长括号 {visual_pressure.get('long_paren', 0)} / "
            f"长句 {visual_pressure.get('long_sentence', 0)} / "
            f"无呼吸带 {visual_pressure.get('no_breather', 0)}"
        )
    return base
