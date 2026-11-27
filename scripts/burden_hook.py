#!/usr/bin/env python3
"""Path-agnostic formal-docs reading-burden hook for Antigravity and CLI/git hooks.

Supports two execution modes:
1. Antigravity lifecycle hook (stdin JSON -> stdout JSON):
   - PostToolUse: records absolute paths of touched Markdown files per conversation.
   - Stop: checks touched Markdown files on normal turn completion (NO_TOOL_CALL).
     * Confirmed tutorials/course notes run full check_notes --draft (incl. RD201-RD205).
     * Arbitrary technical Markdown files run RD201-RD205 anti-bloat hard gates only,
       avoiding false positives on H1/style rules while still blocking giant code/JSON/shell
       walls, repeated full-file pastes, and raw <details>/<summary> HTML tags.
     * Project metadata/internal docs (README, AGENTS, SKILL, lessons, artifacts, etc.)
       are skipped automatically.
2. Standalone CLI mode (for git pre-commit or manual verification):
   - python scripts/burden_hook.py --check-files path1.md [path2.md ...]
   - python scripts/burden_hook.py --git-staged
"""

from __future__ import annotations

import argparse
from fnmatch import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

if __package__:
    from .check_notes import check_file, load_config, load_rules, markdown_lines
    from .reading_burden import check_burden_gates
else:
    from check_notes import check_file, load_config, load_rules, markdown_lines
    from reading_burden import check_burden_gates

MARKDOWN_EXTS = frozenset({".md", ".markdown"})
WRITE_TOOLS = frozenset({
    "write_file",
    "edit_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
})
SKIP_FILENAMES = frozenset({
    "readme.md",
    "agents.md",
    "gemini.md",
    "claude.md",
    "skill.md",
    "changelog.md",
    "license.md",
    "contributing.md",
    "code_of_conduct.md",
})
SKIP_DIR_PARTS = frozenset({
    ".git",
    ".gemini",
    ".agents",
    ".codex",
    ".planning",
    ".temp",
    ".local",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
})
SKIP_SUBPATHS = (
    "/docs/lessons/",
    "/docs/milestones/",
    "/docs/设计/",
    "/docs/publishing/",
    "/docs/demo/",
)
TUTORIAL_DIR_PARTS = frozenset({
    "notes",
    "note",
    "tutorials",
    "tutorial",
    "chapters",
    "chapter",
    "posts",
    "articles",
    "blog",
    "课程笔记",
    "笔记",
    "教程",
})
TUTORIAL_STEM_RE = re.compile(
    r"^(?:\d{2,3}[.、 _-]|第\s*\d+\s*[节课章篇]|lesson[-_ ]?\d+|chapter[-_ ]?\d+)",
    re.I,
)
TUTORIAL_PROSE_SIGNAL_RE = re.compile(r"本节|上一节|下一节|学习目标|本节要做什么")
H2_HEADING_RE = re.compile(r"^ {0,3}##\s+\S", re.M)
MAX_BLOCKS_PER_TURN = 2


def _state_dir(override: str | Path | None = None) -> Path:
    if override:
        return Path(override)
    env_dir = os.environ.get("FORMAL_DOCS_HOOK_STATE_DIR")
    if env_dir:
        return Path(env_dir)
    return Path(tempfile.gettempdir()) / "formal-docs-burden-hook"


def _state_file(conversation_id: str, state_dir: Path) -> Path:
    safe = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()[:24]
    return state_dir / f"conv-{safe}.json"


def _load_state(path: Path) -> dict:
    if not path.is_file():
        return {"touched": [], "turn_key": "", "blocks": 0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "touched": list(data.get("touched", [])),
                "turn_key": str(data.get("turn_key", "")),
                "blocks": int(data.get("blocks", 0)),
            }
    except Exception:  # noqa: BLE001
        pass
    return {"touched": [], "turn_key": "", "blocks": 0}


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _extract_target_path(args: dict, cwd: str | None = None) -> Path | None:
    if not isinstance(args, dict):
        return None
    raw = (
        args.get("Path")
        or args.get("TargetFile")
        or args.get("AbsolutePath")
        or args.get("path")
        or args.get("file_path")
    )
    if not isinstance(raw, str) or not raw.strip():
        return None
    candidate = Path(raw.strip())
    if not candidate.is_absolute() and cwd:
        candidate = Path(cwd) / candidate
    try:
        return candidate.resolve()
    except OSError:
        return candidate


def _matches_any_glob(path_posix: str, globs: list) -> bool:
    if not isinstance(globs, list):
        return False
    lower = path_posix.lower()
    for pattern in globs:
        if not isinstance(pattern, str) or not pattern.strip():
            continue
        pat = pattern.strip().replace("\\", "/").lower()
        if fnmatch(lower, pat) or fnmatch(lower, "*/" + pat.lstrip("/")):
            return True
    return False


def _is_under_dir(path: Path, directory: str | Path | None) -> bool:
    if not directory:
        return False
    try:
        return path.resolve().is_relative_to(Path(directory).resolve())
    except (OSError, ValueError):
        return False


def _prose_without_fences(text: str) -> str:
    return "\n".join(
        line
        for _, line, kind, _ in markdown_lines(text.splitlines(), normalized=True)
        if kind == "text"
    )


def classify_markdown(
    path: Path,
    text: str,
    cfg: dict | None = None,
    *,
    artifact_dir: str | Path | None = None,
) -> str:
    """Classify a Markdown file into 'skip', 'tutorial', or 'burden_only'."""
    cfg = cfg or {}
    resolved = path.resolve()
    posix = "/" + resolved.as_posix().lstrip("/")
    posix_lower = posix.lower()
    parts_lower = {part.lower() for part in resolved.parts[:-1]}

    if _is_under_dir(resolved, artifact_dir):
        return "skip"
    if resolved.name.lower() in SKIP_FILENAMES:
        return "skip"
    if parts_lower & SKIP_DIR_PARTS:
        return "skip"
    if any(sub in posix_lower for sub in SKIP_SUBPATHS):
        return "skip"
    # Skip skill reference docs inside installed skills/ or standalone skill repos (having sibling SKILL.md).
    if "/skills/" in posix_lower and "/references/" in posix_lower:
        return "skip"
    if any(p.name.lower() == "references" and (p.parent / "SKILL.md").is_file() for p in resolved.parents):
        return "skip"
    if _matches_any_glob(posix, cfg.get("hook_ignore_globs", [])):
        return "skip"

    # Explicit project opt-in takes priority over heuristics.
    if _matches_any_glob(posix, cfg.get("notes_globs", [])):
        return "tutorial"

    prose = _prose_without_fences(text)
    has_tutorial_stem = bool(TUTORIAL_STEM_RE.match(resolved.stem))
    has_tutorial_dir = bool(parts_lower & TUTORIAL_DIR_PARTS)
    has_tutorial_prose = bool(H2_HEADING_RE.search(prose) and TUTORIAL_PROSE_SIGNAL_RE.search(prose))

    if cfg.get("document_kind") == "reference" and not (has_tutorial_stem or has_tutorial_prose):
        return "skip"
    if has_tutorial_stem or has_tutorial_dir or has_tutorial_prose:
        return "tutorial"
    return "burden_only"


def inspect_markdown_file(
    path: Path,
    *,
    artifact_dir: str | Path | None = None,
    rules: dict | None = None,
) -> tuple[str, list[tuple[str, int, str, str]]]:
    """Return (mode, error_findings) for a single Markdown file."""
    if not path.is_file():
        return "skip", []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        cfg = load_config(None, path)
    except ValueError as exc:
        return "tutorial", [("ERROR", 0, "配置", str(exc))]

    mode = classify_markdown(path, text, cfg, artifact_dir=artifact_dir)
    if mode == "skip":
        return "skip", []

    if mode == "tutorial":
        findings = check_file(path, cfg, space=None, rules=rules or load_rules())
        errors = [
            (f.level, f.line, f.kind, f.detail)
            for f in findings
            if f.level == "ERROR"
        ]
        return mode, errors

    # burden_only: run only anti-bloat hard gates RD201-RD204.
    gate_findings = check_burden_gates(text, markdown_lines, cfg)
    errors = [item for item in gate_findings if item[0] == "ERROR"]
    return mode, errors


def handle_hook_payload(payload: dict, *, state_dir: str | Path | None = None) -> dict:
    """Process an Antigravity PostToolUse or Stop hook payload and return response JSON."""
    if not isinstance(payload, dict):
        return {}
    event = str(payload.get("hookEventName") or "").strip()
    conv_id = str(payload.get("conversationId") or "default").strip() or "default"
    sfile = _state_file(conv_id, _state_dir(state_dir))

    if event == "PostToolUse":
        if payload.get("error"):
            return {}
        tool_call = payload.get("toolCall") or {}
        tool_name = str(tool_call.get("name") or "").strip()
        if tool_name not in WRITE_TOOLS:
            return {}
        target = _extract_target_path(tool_call.get("args") or {}, payload.get("cwd"))
        if target is None or target.suffix.lower() not in MARKDOWN_EXTS:
            return {}
        state = _load_state(sfile)
        target_str = str(target)
        if target_str not in state["touched"]:
            state["touched"].append(target_str)
            _save_state(sfile, state)
        return {}

    if event == "Stop":
        reason = str(payload.get("terminationReason") or "")
        if reason and reason != "NO_TOOL_CALL":
            return {}
        state = _load_state(sfile)
        touched = state["touched"]
        if not touched:
            return {}

        turn_key = hashlib.sha256(str(payload.get("lastUserInput") or "").encode("utf-8")).hexdigest()[:16]
        continuation = bool(payload.get("continuationActive"))
        if not continuation or state["turn_key"] != turn_key:
            state["turn_key"] = turn_key
            state["blocks"] = 0

        if state["blocks"] >= MAX_BLOCKS_PER_TURN:
            state["touched"] = []
            _save_state(sfile, state)
            return {}

        artifact_dir = payload.get("artifactDirectoryPath")
        rules = load_rules()
        failed_reports: list[str] = []
        still_failing: list[str] = []
        for raw_path in touched:
            path = Path(raw_path)
            mode, errors = inspect_markdown_file(path, artifact_dir=artifact_dir, rules=rules)
            if errors:
                still_failing.append(raw_path)
                tag = "完整笔记闸门" if mode == "tutorial" else "防劝退负担硬闸门"
                lines = [f"- {path}（{tag}）:"]
                for _, lineno, kind, detail in errors[:8]:
                    loc = f"L{lineno}" if lineno else "全局"
                    lines.append(f"  - {loc} [{kind}] {detail}")
                if len(errors) > 8:
                    lines.append(f"  - ... 其余 {len(errors) - 8} 条 ERROR 略")
                failed_reports.append("\n".join(lines))

        if not failed_reports:
            state["touched"] = []
            state["blocks"] = 0
            _save_state(sfile, state)
            return {}

        state["touched"] = still_failing
        state["blocks"] += 1
        _save_state(sfile, state)
        block_num = state["blocks"]
        message = (
            f"formal-docs 全局防劝退与文档闸门拦截（本轮第 {block_num}/{MAX_BLOCKS_PER_TURN} 次）：\n"
            + "\n".join(failed_reports)
            + "\n请先按上述 ERROR 精简冗余代码/示例、改用带锚点的局部增量代码或关键字段节选"
            "（完整对照指向配套文件或 Release；禁止使用 <details>/<summary> 折叠标签），"
            "修复全部 ERROR 后再向用户交付结果。"
        )
        return {"decision": "continue", "reason": message}

    return {}


def _git_staged_markdown() -> list[Path]:
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if result.returncode != 0:
        return []
    paths: list[Path] = []
    for line in result.stdout.splitlines():
        p = Path(line.strip())
        if p.suffix.lower() in MARKDOWN_EXTS and p.is_file():
            paths.append(p.resolve())
    return paths


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    if argv is None:
        argv = sys.argv[1:]

    if argv:
        parser = argparse.ArgumentParser(description="formal-docs 无路径依赖负担与文档硬闸门检查")
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--check-files", nargs="+", type=Path, help="检查指定 Markdown 文件列表")
        group.add_argument("--git-staged", action="store_true", help="检查当前 git 暂存区中的 Markdown 文件")
        args = parser.parse_args(argv)

        targets = [p.resolve() for p in args.check_files] if args.check_files else _git_staged_markdown()
        rules = load_rules()
        total_errors = 0
        for path in targets:
            mode, errors = inspect_markdown_file(path, rules=rules)
            if errors:
                total_errors += len(errors)
                print(f"\n=== {path} ({mode}) ===")
                for _, lineno, kind, detail in errors:
                    loc = f"L{lineno:<4}" if lineno else "     "
                    print(f"  ERROR {loc} [{kind}] {detail}")
        if total_errors:
            print(f"\n拦截：共 {total_errors} 条硬闸门 ERROR")
            return 1
        return 0

    # Antigravity hook stdin/stdout mode: fail open on unexpected runtime errors.
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            print("{}")
            return 0
        payload = json.loads(raw)
        response = handle_hook_payload(payload)
        print(json.dumps(response, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001
        print(f"[formal-docs burden_hook] internal error: {exc}", file=sys.stderr)
        print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
