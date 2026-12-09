#!/usr/bin/env python3
"""Deterministic Phase 1 preflight & Phase 3 aggregation for formal-docs independent review.

Zero third-party dependencies. Never executes document code or modifies target files.
Can be run standalone on any host (Codex / Claude Code / AGY) or invoked by
workflows/review_doc.py as the deterministic harness layer.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
VERIFY_DOC = SCRIPTS_DIR / "verify_doc.py"
CODE_COMMENTS = SCRIPTS_DIR / "code_comments.py"
CODE_COMPLEXITY = SCRIPTS_DIR / "code_complexity.py"
LESSON_GATE = SCRIPTS_DIR / "lesson_gate.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_notes import check_file, load_config_with_dir, load_rules, markdown_lines  # noqa: E402
from extract_blocks import fenced_blocks  # noqa: E402

# Findings in check_notes output: "  ERROR L12   [规则名] 详情" or "  WARN        [规则名] 详情"
FINDING_RE = re.compile(
    r"^\s*(ERROR|WARN|INFO)\s+(?:L(\d+))?\s*\[([^\]]+)\]\s*(.+?)\s*$"
)
PROFILE_RE = re.compile(r"^\s*((?:文档)?画像[：:].+?)\s*$")
SUMMARY_RE = re.compile(r"合计[：:]\s*ERROR\s+(\d+)\s*/\s*WARN\s+(\d+)\s*/\s*INFO\s+(\d+)")

# High-risk WARN categories that must be surfaced even when verify_doc --draft exits 0.
HIGH_RISK_WARN_PATTERNS = (
    "口播",
    "禁用",
    "语气",
    "去 AI",
    "DIAG101",
    "DIAG102",
    "DIAG104",
    "DIAG106",
    "SHOT101",
    "RD301",
    "RD302",
    "RD303",
    "RD304",
    "FMT302",
    "OPN101",
    "COM203",
    "CMD202",
    "EVD101",
    "EVD102",
    "EVD103",
)

FLUENCY_WARN_PATTERNS = ("口播", "禁用", "语气", "去 AI", "RD301", "RD302", "RD304", "OPN101", "EVD103")

# Image references outside fenced code blocks.
MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^\s)\n]+))(?:\s+[\"'][^\"']*[\"'])?\s*\)")
HTML_IMG_RE = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"'][^>]*>", re.I)
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")

# Incremental diff tags allowed in course notes but forbidden in companion source files.
INCREMENTAL_TAG_RE = re.compile(r"[「【\[]\s*(?:新增|修改|删除)\s*[」】\]]")
SOURCE_EXTS = {".py", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".vue", ".java", ".sql"}
IGNORED_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "target",
    ".tmp",
    ".pytest_cache",
    ".mypy_cache",
}

SEVERITY_ORDER = {"P0_必改": 0, "P1_高优": 1, "P2_建议": 2}
BOARDS = ("代码相关", "文本表达", "图解与截图", "交付与合规")


def _run_subprocess(cmd: list[str], cwd: Path) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def parse_check_notes_output(output: str) -> dict[str, Any]:
    """Parse verify_doc / check_notes stdout into structured errors and high-risk warnings."""
    profile = ""
    errors: list[dict[str, Any]] = []
    high_risk_warnings: list[dict[str, Any]] = []
    fluency_warnings: list[dict[str, Any]] = []
    other_warnings = 0
    info_count = 0
    summary = {"ERROR": 0, "WARN": 0, "INFO": 0}

    for line in output.splitlines():
        pm = PROFILE_RE.match(line)
        if pm and not profile:
            profile = pm.group(1)
            continue
        sm = SUMMARY_RE.search(line)
        if sm:
            summary = {
                "ERROR": int(sm.group(1)),
                "WARN": int(sm.group(2)),
                "INFO": int(sm.group(3)),
            }
            continue
        fm = FINDING_RE.match(line)
        if not fm:
            continue
        level, line_str, kind, detail = fm.groups()
        item = {
            "level": level,
            "line": int(line_str) if line_str else 0,
            "kind": kind.strip(),
            "detail": detail.strip(),
        }
        if level == "ERROR":
            errors.append(item)
        elif level == "WARN":
            haystack = f"{item['kind']} {item['detail']}"
            if any(pat in haystack for pat in HIGH_RISK_WARN_PATTERNS):
                high_risk_warnings.append(item)
            else:
                other_warnings += 1
            if any(pat in haystack for pat in FLUENCY_WARN_PATTERNS):
                fluency_warnings.append(item)
        elif level == "INFO":
            info_count += 1

    if summary == {"ERROR": 0, "WARN": 0, "INFO": 0}:
        summary = {
            "ERROR": len(errors),
            "WARN": len(high_risk_warnings) + other_warnings,
            "INFO": info_count,
        }

    return {
        "profile": profile,
        "summary": summary,
        "errors": errors,
        "high_risk_warnings": high_risk_warnings,
        "fluency_warnings": fluency_warnings,
        "other_warnings_count": other_warnings,
    }


def classify_findings(findings: list[Any], profile: str = "") -> dict[str, Any]:
    """Classify structured check_notes Finding objects into errors and high-risk warnings."""
    errors: list[dict[str, Any]] = []
    high_risk_warnings: list[dict[str, Any]] = []
    fluency_warnings: list[dict[str, Any]] = []
    other_warnings = 0
    info_count = 0

    for f in findings:
        item = {
            "level": f.level,
            "line": int(f.line or 0),
            "kind": str(f.kind).strip(),
            "detail": str(f.detail).strip(),
        }
        if item["level"] == "ERROR":
            errors.append(item)
        elif item["level"] == "WARN":
            haystack = f"{item['kind']} {item['detail']}"
            if any(pat in haystack for pat in HIGH_RISK_WARN_PATTERNS):
                high_risk_warnings.append(item)
            else:
                other_warnings += 1
            if any(pat in haystack for pat in FLUENCY_WARN_PATTERNS):
                fluency_warnings.append(item)
        elif item["level"] == "INFO":
            info_count += 1

    return {
        "profile": profile,
        "summary": {
            "ERROR": len(errors),
            "WARN": len(high_risk_warnings) + other_warnings,
            "INFO": info_count,
        },
        "errors": errors,
        "high_risk_warnings": high_risk_warnings,
        "fluency_warnings": fluency_warnings,
        "other_warnings_count": other_warnings,
    }


def extract_bare_images(doc_path: Path) -> list[dict[str, Any]]:
    """Extract local image references outside code fences using check_notes.markdown_lines, stripping alt text."""
    lines = doc_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    images: list[dict[str, Any]] = []
    doc_dir = doc_path.resolve().parent

    for lineno, raw_line, kind, _ in markdown_lines(lines):
        if kind != "text":
            continue
        raw_paths: list[str] = []
        for m in MD_IMAGE_RE.finditer(raw_line):
            raw_paths.append((m.group(1) or m.group(2) or "").strip())
        for m in HTML_IMG_RE.finditer(raw_line):
            raw_paths.append(m.group(1).strip())

        for raw in raw_paths:
            if not raw or raw.startswith(("http://", "https://", "data:")):
                continue
            clean_rel = raw.split("#", 1)[0].split("?", 1)[0]
            resolved = (doc_dir / clean_rel).resolve()
            images.append(
                {
                    "line": lineno,
                    "raw_path": raw,
                    "resolved_path": str(resolved),
                    "exists": resolved.is_file(),
                }
            )
    return images


def summarize_code_blocks(doc_path: Path) -> dict[str, Any]:
    """Summarize fenced code blocks in the Markdown document without executing anything."""
    try:
        blocks = fenced_blocks(doc_path)
    except (OSError, ValueError) as exc:
        return {"error": str(exc), "total_blocks": 0, "by_language": {}, "incremental_tag_blocks": 0, "blocks": []}

    by_lang: dict[str, int] = {}
    inc_count = 0
    compact_blocks: list[dict[str, Any]] = []
    for blk in blocks:
        lang = blk["language"] or "(plain)"
        by_lang[lang] = by_lang.get(lang, 0) + 1
        line_count = len(blk["content"].splitlines())
        has_inc = bool(INCREMENTAL_TAG_RE.search(blk["content"]))
        if has_inc:
            inc_count += 1
        compact_blocks.append(
            {
                "line": blk["line"],
                "language": lang,
                "lines": line_count,
                "has_incremental_tag": has_inc,
            }
        )
    return {
        "total_blocks": len(blocks),
        "by_language": by_lang,
        "incremental_tag_blocks": inc_count,
        "blocks": compact_blocks,
    }


def scan_companion_source(code_dir: Path, skill_root: Path) -> dict[str, Any]:
    """Scan companion source directory for leaked incremental tags, comment gates, and complexity."""
    resolved_dir = code_dir.resolve()
    if not resolved_dir.exists():
        return {"error": f"配套源码路径不存在：{resolved_dir}"}

    source_files: list[Path] = []
    if resolved_dir.is_file():
        source_files = [resolved_dir]
    else:
        for p in sorted(resolved_dir.rglob("*")):
            if not p.is_file():
                continue
            if any(part in IGNORED_DIRS for part in p.relative_to(resolved_dir).parts):
                continue
            if p.suffix.lower() in SOURCE_EXTS:
                source_files.append(p)

    leaked_tags: list[dict[str, Any]] = []
    py_files: list[Path] = []
    for src in source_files:
        if src.suffix.lower() == ".py":
            py_files.append(src)
        try:
            text = src.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if INCREMENTAL_TAG_RE.search(line):
                leaked_tags.append(
                    {
                        "file": str(src),
                        "line": lineno,
                        "snippet": line.strip()[:120],
                    }
                )

    result: dict[str, Any] = {
        "code_dir": str(resolved_dir),
        "source_files_count": len(source_files),
        "python_files_count": len(py_files),
        "incremental_tag_leaks": leaked_tags,
        "code_comments": None,
        "code_complexity": None,
    }

    if py_files:
        cc_code, cc_out, cc_err = _run_subprocess(
            [sys.executable, str(CODE_COMMENTS), str(resolved_dir)],
            cwd=skill_root,
        )
        cc_issues = [
            ln.strip()
            for ln in cc_out.splitlines()
            if ln.strip().startswith(("ERROR", "WARN")) or "ERROR" in ln or "WARN" in ln
        ]
        result["code_comments"] = {
            "exit_code": cc_code,
            "issues_preview": cc_issues[:40],
            "stderr": cc_err.strip(),
        }

        cx_code, cx_out, cx_err = _run_subprocess(
            [sys.executable, str(CODE_COMPLEXITY), str(resolved_dir), "--json"],
            cwd=skill_root,
        )
        cx_parsed: Any = None
        try:
            cx_parsed = json.loads(cx_out) if cx_out.strip() else None
        except json.JSONDecodeError:
            cx_parsed = {"raw": cx_out[:1000]}
        result["code_complexity"] = {
            "exit_code": cx_code,
            "data": cx_parsed,
            "stderr": cx_err.strip(),
        }

    return result


def run_preflight(
    doc_path: Path,
    *,
    code_dir: Path | None = None,
    questions_path: Path | None = None,
    draft_before: Path | None = None,
    assets_manifest: Path | None = None,
    config: Path | None = None,
    person_style: str | None = None,
    space: bool | None = None,
) -> dict[str, Any]:
    """Run deterministic Phase 1 mechanical baseline & code sync preflight."""
    skill_root = SCRIPTS_DIR.parent
    resolved_doc = doc_path.resolve()
    if not resolved_doc.is_file():
        raise FileNotFoundError(f"目标文档不存在：{resolved_doc}")

    # Run check_notes in-process (avoids 2 nested Python subprocesses and fragile stdout regexes).
    profile_lines: list[str] = []
    cfg, cfg_dir = load_config_with_dir(str(config.resolve()) if config else None, resolved_doc)
    rules = load_rules()
    findings = check_file(
        resolved_doc,
        cfg,
        space,
        rules,
        person_style=person_style,
        config_dir=cfg_dir,
        profile_out=profile_lines,
    )
    parsed_notes = classify_findings(findings, profile=profile_lines[0] if profile_lines else "")
    v_code = 1 if parsed_notes["summary"]["ERROR"] > 0 else 0
    v_err = ""

    images = extract_bare_images(resolved_doc)
    code_summary = summarize_code_blocks(resolved_doc)

    companion = scan_companion_source(code_dir, skill_root) if code_dir else None

    lesson_gate_res: dict[str, Any] | None = None
    if questions_path or draft_before or assets_manifest:
        lg_cmd = [sys.executable, str(LESSON_GATE), "check", str(resolved_doc), "--json"]
        if questions_path:
            lg_cmd.extend(["--questions", str(questions_path.resolve())])
        if draft_before:
            lg_cmd.extend(["--draft-before", str(draft_before.resolve())])
        if assets_manifest:
            lg_cmd.extend(["--assets-manifest", str(assets_manifest.resolve())])
        lg_code, lg_out, lg_err = _run_subprocess(lg_cmd, cwd=skill_root)
        try:
            lg_data = json.loads(lg_out) if lg_out.strip() else None
        except json.JSONDecodeError:
            lg_data = {"raw": lg_out[:1000]}
        lesson_gate_res = {
            "exit_code": lg_code,
            "data": lg_data,
            "stderr": lg_err.strip(),
        }

    return {
        "doc_path": str(resolved_doc),
        "verify_draft": {
            "exit_code": v_code,
            **parsed_notes,
            "stderr": v_err.strip(),
        },
        "images": images,
        "code_summary": code_summary,
        "companion_source": companion,
        "lesson_gate": lesson_gate_res,
    }


def aggregate_review_report(
    preflight: dict[str, Any],
    reviews: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Deterministically deduplicate, sort, and format Phase 3 review report."""
    merged_issues: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int, str]] = set()
    unverified: list[str] = []
    qa_results: list[dict[str, Any]] = []
    reviewer_summaries: dict[str, str] = {}

    for role_key, payload in reviews.items():
        if not isinstance(payload, dict):
            continue
        if payload.get("summary"):
            reviewer_summaries[role_key] = str(payload["summary"]).strip()
        for u in payload.get("unverified") or []:
            text = f"[{role_key}] {u}"
            if text not in unverified:
                unverified.append(text)
        for qa in payload.get("qa_results") or []:
            if isinstance(qa, dict):
                qa_results.append(qa)
        for issue in payload.get("issues") or []:
            if not isinstance(issue, dict):
                continue
            file_str = str(issue.get("file") or preflight.get("doc_path", "")).strip()
            line_num = int(issue.get("line") or 0)
            title = str(issue.get("title") or "").strip()
            dedup_key = (file_str.lower(), line_num, title.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            board = str(issue.get("board") or "文本表达").strip()
            if board not in BOARDS:
                board = "文本表达"
            severity = str(issue.get("severity") or "P1_高优").strip()
            if severity not in SEVERITY_ORDER:
                severity = "P1_高优"
            merged_issues.append(
                {
                    "role": role_key,
                    "board": board,
                    "severity": severity,
                    "file": file_str,
                    "line": line_num,
                    "title": title,
                    "evidence": str(issue.get("evidence") or "").strip(),
                    "impact": str(issue.get("impact") or "").strip(),
                    "suggested_fix": str(issue.get("suggested_fix") or "").strip(),
                }
            )

    merged_issues.sort(
        key=lambda x: (
            SEVERITY_ORDER.get(x["severity"], 9),
            BOARDS.index(x["board"]) if x["board"] in BOARDS else 9,
            x["line"],
        )
    )

    by_board: dict[str, list[dict[str, Any]]] = {b: [] for b in BOARDS}
    for issue in merged_issues:
        by_board[issue["board"]].append(issue)

    vd = preflight.get("verify_draft") or {}
    comp = preflight.get("companion_source") or {}
    missing_imgs = [img for img in preflight.get("images") or [] if not img.get("exists")]

    lines: list[str] = [
        f"# 独立复审与代码同步体检报告",
        f"- **目标文档**：`{preflight.get('doc_path', '')}`",
        f"- **草稿级机械检查**：exit={vd.get('exit_code')} | ERROR={vd.get('summary', {}).get('ERROR', 0)} / WARN={vd.get('summary', {}).get('WARN', 0)} / INFO={vd.get('summary', {}).get('INFO', 0)}",
    ]
    if vd.get("profile"):
        lines.append(f"- **文档画像**：{vd['profile']}")
    if missing_imgs:
        lines.append(f"- **缺失本地图片**：{len(missing_imgs)} 张（{[m['raw_path'] for m in missing_imgs]}）")
    if comp and not comp.get("error"):
        leaks = comp.get("incremental_tag_leaks") or []
        lines.append(
            f"- **配套源码预检**：{comp.get('source_files_count', 0)} 个文件 | `# 「新增」` 残留={len(leaks)}"
        )

    if vd.get("errors"):
        lines.append("\n## 一、机械基线 ERROR（必改）")
        for e in vd["errors"]:
            lines.append(f"- `L{e['line']}` `[{e['kind']}]` {e['detail']}")

    if vd.get("high_risk_warnings"):
        lines.append("\n## 二、高危 WARN（不因 exit=0 放行，须逐条裁决）")
        for w in vd["high_risk_warnings"]:
            lines.append(f"- `L{w['line']}` `[{w['kind']}]` {w['detail']}")

    if comp and comp.get("incremental_tag_leaks"):
        lines.append("\n## 三、配套源码增量标记残留（必清）")
        for lk in comp["incremental_tag_leaks"]:
            lines.append(f"- `{lk['file']}:L{lk['line']}` `{lk['snippet']}`")

    lines.append(f"\n## 四、四大板块独立审查汇总（共 {len(merged_issues)} 条）")
    if not merged_issues:
        lines.append("- 未发现实质问题。")
    else:
        for board in BOARDS:
            items = by_board[board]
            if not items:
                continue
            lines.append(f"\n### {board}（{len(items)} 条）")
            for idx, it in enumerate(items, 1):
                loc = f"{it['file']}:L{it['line']}" if it["line"] else it["file"]
                lines.append(
                    f"{idx}. **[{it['severity']}] {it['title']}**（`{loc}`，来源：`{it['role']}`）\n"
                    f"   - 实据：{it['evidence']}\n"
                    f"   - 影响：{it['impact']}\n"
                    f"   - 建议：{it['suggested_fix']}"
                )

    if qa_results:
        lines.append("\n## 五、闭卷读者答题核对")
        for qa in qa_results:
            suf = "材料充分" if qa.get("sufficient_material") else "材料不足/打回补句"
            lines.append(
                f"- **{qa.get('question_id', 'Q')}**（{suf}）：{qa.get('answer', '')}\n"
                f"  - 原文/图依据：{qa.get('evidence_quote', '')}"
            )

    lines.append("\n## 六、未验证项与边界")
    if unverified:
        for u in unverified:
            lines.append(f"- {u}")
    else:
        lines.append("- 无额外未验证项（注：本次为只读独立复审，未执行写文件/源码修改/发布操作）。")

    lines.extend(
        [
            "\n## 七、2 分钟主编扫读清单",
            "1. **开篇定调**：首段是否符合系列「上一节 → 本节目标」口吻与节奏；",
            "2. **渲染观感**：图文、表格、代码与终端截图是否清晰无丑折行，呈现方式是否符合课程品味；",
            "3. **风险收口**：以上机械 ERROR/高危 WARN、独立审查必改项与未验证项是否可接受或授权修复。",
        ]
    )

    return {
        "counts": {
            "mechanical_errors": len(vd.get("errors") or []),
            "high_risk_warnings": len(vd.get("high_risk_warnings") or []),
            "companion_tag_leaks": len(comp.get("incremental_tag_leaks") or []),
            "blind_review_issues": len(merged_issues),
            "p0_issues": sum(1 for i in merged_issues if i["severity"] == "P0_必改"),
        },
        "reviewer_summaries": reviewer_summaries,
        "issues": merged_issues,
        "qa_results": qa_results,
        "unverified": unverified,
        "markdown": "\n".join(lines),
    }


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    parser = argparse.ArgumentParser(
        description="formal-docs 独立复审 Phase 1 确定性预检（机械检查 + 裸图剥 alt + 配套源码同步预检）"
    )
    parser.add_argument("file", type=Path, help="待复审 Markdown 文档绝对路径")
    parser.add_argument("--code-dir", type=Path, help="可选：配套源码目录或文件绝对路径")
    parser.add_argument("--questions", type=Path, help="可选：闭卷题面 questions-only.json 路径")
    parser.add_argument("--draft-before", type=Path, help="可选：瘦身前原稿路径（传给 lesson_gate.py）")
    parser.add_argument("--assets-manifest", type=Path, help="可选：资源清单路径（传给 lesson_gate.py）")
    parser.add_argument("--config", type=Path, help="可选：透传给 verify_doc.py 的配置文件")
    parser.add_argument("--person-style", help="可选：透传给 verify_doc.py 的人称风格")
    space_group = parser.add_mutually_exclusive_group()
    space_group.add_argument("--space", dest="space", action="store_true", default=None)
    space_group.add_argument("--no-space", dest="space", action="store_false")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args(argv)

    try:
        data = run_preflight(
            args.file,
            code_dir=args.code_dir,
            questions_path=args.questions,
            draft_before=args.draft_before,
            assets_manifest=args.assets_manifest,
            config=args.config,
            person_style=args.person_style,
            space=args.space,
        )
    except (OSError, ValueError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        vd = data["verify_draft"]
        print(
            f"预检完成：{data['doc_path']} | "
            f"ERROR={vd['summary']['ERROR']} 高危WARN={len(vd['high_risk_warnings'])} "
            f"裸图={len(data['images'])} 代码块={data['code_summary']['total_blocks']}"
        )
        if data["companion_source"]:
            comp = data["companion_source"]
            if comp.get("error"):
                print(f"  配套源码错误：{comp['error']}")
            else:
                print(
                    f"  配套源码：{comp['source_files_count']} 文件 | "
                    f"增量标记残留={len(comp['incremental_tag_leaks'])}"
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
