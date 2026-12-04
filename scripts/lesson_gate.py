#!/usr/bin/env python3
"""Lesson quality gate: structural fingerprint, slimming causal diff guard,
identifier coverage (code <-> prose <- SVG), and closed-book question checks.

Pure Python 3 standard library; zero external dependencies.
The structural fingerprint algorithm (`lesson-fingerprint/1`) is mirrored 1:1
in `codenice-ai/src/lib/lesson-fingerprint.ts` so course-repo reviews verify
cleanly against site-repo publication snapshots.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote
import xml.etree.ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

if __package__:
    from .diagram_variety import _is_hidden_svg_elem, _referenced_svgs
    from .python_gates import parse_example
    from .reading_burden import _inline_code_ranges, escaped_at, normalized_source
else:
    from diagram_variety import _is_hidden_svg_elem, _referenced_svgs
    from python_gates import parse_example
    from reading_burden import _inline_code_ranges, escaped_at, normalized_source

FINGERPRINT_VERSION = "lesson-fingerprint/1"
BIGRAM_BUCKETS = 256

# Canonical causal & boundary markers shared with codenice-ai/src/lib/lesson-fingerprint.ts
CAUSAL_BOUNDARY_RE = re.compile(
    r"因为|由于|因此|所以|否则|防止|避免|导致|确保|"
    r"如果[^。！？；\n]{0,30}就|一旦[^。！？；\n]{0,30}会|若[^。！？；\n]{0,30}则|"
    r"不代表|不能|不会|无法|禁止|兜底|重发|回滚|隔离|并发|冲突|幂等|不可达|拒收"
)

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING_23_RE = re.compile(r"^ {0,3}(#{2,3})\s+(.+?)\s*#*\s*$")
TABLE_DIVIDER_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
LIST_ITEM_RE = re.compile(r"^\s{0,6}(?:[-+*]|\d{1,9}[.)])\s+\S")
SITE_IMAGE_HASH_RE = re.compile(r"/api/images/notes/[^/]+/\d+/([0-9a-f]{64})\.webp(?:[?#].*)?$", re.I)
PROSE_STRIP_RE = re.compile(r"""[\s`*#|>~，。！？；：、“”‘’「」『』（）()\[\]【】《》,.!?;:'"\-—·…]+""")
HTML_COMMENT_FULL_RE = re.compile(r"<!--[\s\S]*?-->")
DOWNLOAD_HEADING_RE = re.compile(r"^(?:\d+[.．、\s]+)?(?:本节代码下载|配套源码|源码下载|代码下载)")
NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_.])[0-9]+(?:\.[0-9]+)?(?![A-Za-z0-9_.])")
LESSON_PREFIX_RE = re.compile(r"^0*(\d+)(?:[.\-_、\s]|$)")

CORE_IDENT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?![A-Za-z0-9_])"
)
SQL_OBJECT_RE = re.compile(
    r"\b(?:CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE|CREATE\s+(?:UNIQUE\s+)?INDEX(?:\s+IF\s+NOT\s+EXISTS)?)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.I,
)
ALLOWED_QUESTIONS_ROOT_KEYS = frozenset({"schemaVersion", "lesson", "questions"})
ALLOWED_QUESTION_ITEM_KEYS = frozenset({"id", "type", "prompt", "must_keep", "source"})

NOISE_IDENTIFIERS = frozenset({
    "BaseModel", "AsyncSession", "TypedDict", "ValidationError", "TextContent", "HttpUrl",
    "HTTPException", "FastAPI", "StreamableHTTP", "MCPServer", "MCPError", "HTTPError",
    "ToolError", "ExceptionGroup", "TaskGroup", "StateGraph", "LangGraph", "LangChain",
    "PostgreSQL", "SQLite", "Pydantic", "JavaScript", "TypeScript", "PowerShell",
    "ON_CONFLICT", "DO_NOTHING", "IF_NOT_EXISTS", "NOT_NULL", "PRIMARY_KEY",
    "__init__", "__main__", "__name__", "__fragment__", "created_at", "updated_at",
    "model_validate", "model_validate_json", "on_conflict_do_nothing", "populate_existing",
    "execution_options", "structured_content", "is_error", "call_tool", "add_node",
    "add_edge", "add_conditional_edges", "index_elements", "get_settings",
    "read_timeout_seconds", "json_response", "stateless_http",
    "context_schema", "env_file", "extra_hosts", "network_mode", "working_dir",
})


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _split_lines_exact(text: str) -> list[str]:
    """Split normalized LF text identically in Python and JS (dropping a single final empty slot after trailing LF)."""
    parts = text.split("\n")
    if text.endswith("\n"):
        parts.pop()
    return parts


def _strip_frontmatter(lines: list[str]) -> list[str]:
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() in {"---", "..."}:
                return lines[idx + 1:]
    return lines


def _parse_inline_dest_and_title(text: str, open_paren: int) -> tuple[str, int] | None:
    """Linear-time parser for `(...dest [optional title]...)` starting at `open_paren`."""
    n = len(text)
    i = open_paren + 1
    while i < n and text[i] in " \t":
        i += 1
    if i >= n:
        return None
    if text[i] == "<":
        end_angle = text.find(">", i + 1)
        if end_angle < 0:
            return None
        dest = text[i + 1:end_angle].strip()
        j = end_angle + 1
    else:
        start = i
        depth = 0
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
            elif ch in " \t\r\n" and depth == 0:
                break
            i += 1
        dest = text[start:i]
        j = i

    while j < n and text[j] in " \t":
        j += 1
    if j < n and text[j] in ('"', "'", "("):
        quote_ch = ")" if text[j] == "(" else text[j]
        j += 1
        while j < n:
            if text[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if text[j] == quote_ch:
                j += 1
                break
            j += 1
        while j < n and text[j] in " \t":
            j += 1
    if j < n and text[j] == ")":
        return dest, j + 1
    return None


def _scan_links_and_images(line: str) -> tuple[str, list[str], list[str]]:
    """Linear O(n) scan outside inline code spans returning (visible_text, image_dests, link_dests)."""
    code_ranges = _inline_code_ranges(line)
    in_code = [False] * len(line)
    for s, _, _, e in code_ranges:
        for k in range(s, e):
            in_code[k] = True

    out: list[str] = []
    images: list[str] = []
    links: list[str] = []
    i = 0
    n = len(line)

    while i < n:
        if in_code[i]:
            out.append(line[i])
            i += 1
            continue
        is_image = line[i] == "!" and i + 1 < n and line[i + 1] == "[" and not in_code[i + 1] and not escaped_at(line, i)
        is_link = line[i] == "[" and not escaped_at(line, i)
        if not is_image and not is_link:
            out.append(line[i])
            i += 1
            continue

        bracket_start = i + 1 if is_image else i
        # Find matching unescaped ']' outside inline code spans.
        j = bracket_start + 1
        bracket_depth = 0
        close_bracket = -1
        while j < n:
            if in_code[j]:
                j += 1
                continue
            if line[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if line[j] == "[":
                bracket_depth += 1
            elif line[j] == "]":
                if bracket_depth == 0:
                    close_bracket = j
                    break
                bracket_depth -= 1
            j += 1

        if close_bracket > 0 and close_bracket + 1 < n and line[close_bracket + 1] == "(":
            parsed = _parse_inline_dest_and_title(line, close_bracket + 1)
            if parsed is not None:
                dest, end_pos = parsed
                label = line[bracket_start + 1:close_bracket]
                if is_image:
                    images.append(dest)
                else:
                    links.append(dest)
                    out.append(label)
                i = end_pos
                continue

        out.append(line[i])
        i += 1

    return "".join(out), images, links


def _load_assets_manifest(doc_path: Path | None, explicit_manifest: Path | None = None) -> dict[str, tuple[str, str]]:
    """Load `{source_rel: (source_sha256, webp_sha256)}` from explicit or auto-discovered `docs/publishing/NN.assets.json`."""
    candidate = explicit_manifest
    if candidate is None and doc_path is not None:
        m = LESSON_PREFIX_RE.match(doc_path.stem)
        if m:
            nn = f"{int(m.group(1)):02d}"
            auto = doc_path.parent.parent / "publishing" / f"{nn}.assets.json"
            if auto.is_file():
                candidate = auto
    if candidate is None or not candidate.is_file():
        return {}
    try:
        data = json.loads(candidate.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    mapping: dict[str, tuple[str, str]] = {}
    for item in data.get("assets", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        src = str(item.get("source", "")).strip()
        src_sha = str(item.get("sourceSha256", "")).strip().lower()
        webp_sha = str(item.get("sha256", "")).strip().lower()
        if src and re.fullmatch(r"[0-9a-f]{64}", webp_sha):
            mapping[src] = (src_sha, webp_sha)
    return mapping


def _canonical_image_token(
    raw_dest: str,
    doc_path: Path | None,
    assets_manifest: dict[str, tuple[str, str]] | None = None,
) -> str:
    m = SITE_IMAGE_HASH_RE.search(raw_dest)
    if m:
        return f"sha256:{m.group(1).lower()}"
    cleaned = raw_dest.split("#", 1)[0].split("?", 1)[0].strip()
    if doc_path is not None and cleaned and not re.match(r"^(?:https?:|data:|//)", cleaned, re.I):
        unquoted = unquote(cleaned)
        candidate = (doc_path.parent / unquoted).resolve()
        if candidate.is_file():
            local_sha = _sha256_bytes(candidate.read_bytes())
            if assets_manifest:
                entry = assets_manifest.get(cleaned) or assets_manifest.get(unquoted)
                if entry is not None:
                    expected_src_sha, webp_sha = entry
                    if not expected_src_sha or expected_src_sha == local_sha:
                        return f"sha256:{webp_sha}"
            return f"sha256:{local_sha}"
    return f"url:{cleaned}"


def _normalize_heading(title: str) -> str:
    cleaned = title.replace("`", "").replace("*", "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _normalize_prose(visible_prose: str) -> str:
    return PROSE_STRIP_RE.sub("", visible_prose)


def _bigram_buckets(normalized: str) -> list[list[int]]:
    """Deterministic 256-bucket FNV-1a 32-bit bigram frequency vector (sparse sorted pairs)."""
    if len(normalized) < 2:
        return []
    counts: dict[int, int] = {}
    cps = [ord(ch) for ch in normalized]
    for idx in range(len(cps) - 1):
        h = 2166136261
        a, b = cps[idx], cps[idx + 1]
        h = ((h ^ (a & 0xFFFF)) * 16777619) & 0xFFFFFFFF
        h = ((h ^ ((a >> 16) & 0xFFFF)) * 16777619) & 0xFFFFFFFF
        h = ((h ^ (b & 0xFFFF)) * 16777619) & 0xFFFFFFFF
        h = ((h ^ ((b >> 16) & 0xFFFF)) * 16777619) & 0xFFFFFFFF
        bucket = h % BIGRAM_BUCKETS
        counts[bucket] = counts.get(bucket, 0) + 1
    return [[k, counts[k]] for k in sorted(counts)]


def _extract_core_idents(text: str) -> set[str]:
    return {
        tok for tok in CORE_IDENT_RE.findall(text)
        if len(tok) >= 4 and tok not in NOISE_IDENTIFIERS and not tok.startswith("test_")
    }


def _extract_inline_code_spans(line: str) -> list[str]:
    return [line[s:e] for _, s, e, _ in _inline_code_ranges(line)]


def _strip_comments_outside_fences(lines: list[str]) -> list[str]:
    out: list[str] = []
    fence_char = ""
    fence_len = 0
    in_comment = False
    for line in lines:
        if fence_char:
            out.append(line)
            m = FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len and not m.group(2).strip():
                fence_char, fence_len = "", 0
            continue
        if not in_comment:
            m = FENCE_RE.match(line)
            if m and (m.group(1)[0] != "`" or "`" not in m.group(2)):
                fence_char, fence_len = m.group(1)[0], len(m.group(1))
                out.append(line)
                continue
        cur = line
        if in_comment:
            end_idx = cur.find("-->")
            if end_idx < 0:
                out.append("")
                continue
            cur = cur[end_idx + 3:]
            in_comment = False
        cur = HTML_COMMENT_FULL_RE.sub("", cur)
        start_idx = cur.find("<!--")
        if start_idx >= 0:
            cur = cur[:start_idx]
            in_comment = True
        out.append(cur)
    return out


def parse_document_sections(
    markdown: str,
    doc_path: Path | None = None,
    *,
    assets_manifest: dict[str, tuple[str, str]] | None = None,
) -> list[dict]:
    """Parse Markdown into canonical H2/H3 sections shared by fingerprint and diff guard."""
    text = normalized_source(markdown)
    lines = _strip_comments_outside_fences(_strip_frontmatter(_split_lines_exact(text)))
    manifest = assets_manifest if assets_manifest is not None else _load_assets_manifest(doc_path)

    def make_section(sec_idx: int, level: int, title: str) -> dict:
        key = f"s{sec_idx}:__intro__" if level == 0 else f"s{sec_idx}:h{level}:{title}"
        return {
            "key": key,
            "level": level,
            "title": title,
            "codeBlocks": [],
            "images": [],
            "tables": [],
            "listItems": 0,
            "inlineCode": [],
            "numbers": [],
            "links": [],
            "rawProseLines": [],
            "proseIdents": set(),
        }

    sections: list[dict] = [make_section(0, 0, "__intro__")]

    def ingest_prose_line(sec: dict, raw_line: str) -> None:
        visible, img_dests, link_dests = _scan_links_and_images(raw_line)
        for dest in img_dests:
            sec["images"].append(_canonical_image_token(dest, doc_path, manifest))
        sec["links"].extend(link_dests)
        sec["inlineCode"].extend(_extract_inline_code_spans(visible))
        sec["numbers"].extend(NUMBER_TOKEN_RE.findall(visible))
        if visible.strip():
            sec["rawProseLines"].append(visible)
            sec["proseIdents"].update(_extract_core_idents(visible))

    idx = 0
    n = len(lines)
    while idx < n:
        line = lines[idx]
        # 1. Fenced code blocks (preserve exact lines verbatim)
        fm = FENCE_RE.match(line)
        if fm and (fm.group(1)[0] != "`" or "`" not in fm.group(2)):
            fchar, flen = fm.group(1)[0], len(fm.group(1))
            lang = fm.group(2).strip().split()[0].lower() if fm.group(2).strip() else ""
            body: list[str] = []
            idx += 1
            while idx < n:
                cm = FENCE_RE.match(lines[idx])
                if cm and cm.group(1)[0] == fchar and len(cm.group(1)) >= flen and not cm.group(2).strip():
                    idx += 1
                    break
                body.append(lines[idx])
                idx += 1
            code_text = "\n".join(body)
            sections[-1]["codeBlocks"].append({
                "lang": lang,
                "sha256": _sha256_text(code_text),
                "code": code_text,
            })
            continue

        # 2. H2 / H3 headings
        hm = HEADING_23_RE.match(line)
        if hm:
            level = len(hm.group(1))
            title = _normalize_heading(hm.group(2))
            sections.append(make_section(len(sections), level, title))
            idx += 1
            continue

        # 3. GFM tables (extract images, links, numbers, and inline code inside cells too)
        if "|" in line and idx + 1 < n and TABLE_DIVIDER_RE.fullmatch(lines[idx + 1]):
            divider = lines[idx + 1].strip().strip("|")
            cols = len([c for c in divider.split("|")])
            rows = 0
            table_lines = [line]
            idx += 2
            while idx < n and lines[idx].strip() and "|" in lines[idx]:
                rows += 1
                table_lines.append(lines[idx])
                idx += 1
            sections[-1]["tables"].append({"cols": cols, "rows": rows})
            for tl in table_lines:
                ingest_prose_line(sections[-1], tl)
            continue

        # 4. List items & ordinary prose/image lines
        if LIST_ITEM_RE.match(line):
            sections[-1]["listItems"] += 1
        if line.strip():
            ingest_prose_line(sections[-1], line)
        idx += 1

    return sections


def compute_fingerprint(
    markdown: str,
    doc_path: Path | None = None,
    *,
    assets_manifest: Path | None = None,
) -> dict:
    """Compute canonical `lesson-fingerprint/1` JSON object."""
    manifest = _load_assets_manifest(doc_path, assets_manifest)
    parsed = parse_document_sections(markdown, doc_path, assets_manifest=manifest)
    structure_sections = []
    prose_sections = []
    all_images: list[str] = []
    all_prose_idents: set[str] = set()
    total_prose_chars = 0

    for sec in parsed:
        raw_prose = "\n".join(sec["rawProseLines"])
        norm_prose = _normalize_prose(raw_prose)
        chars = len(norm_prose)
        total_prose_chars += chars
        causal_hits = len(CAUSAL_BOUNDARY_RE.findall(raw_prose))
        all_images.extend(sec["images"])
        all_prose_idents.update(sec["proseIdents"])

        structure_sections.append({
            "key": sec["key"],
            "level": sec["level"],
            "title": sec["title"],
            "codeBlocks": [{"lang": b["lang"], "sha256": b["sha256"]} for b in sec["codeBlocks"]],
            "images": sec["images"],
            "tables": sec["tables"],
            "listItems": sec["listItems"],
            "inlineCode": sec["inlineCode"],
            "numbers": sec["numbers"],
            "links": sec["links"],
        })
        prose_sections.append({
            "key": sec["key"],
            "chars": chars,
            "causalHits": causal_hits,
            "proseSha256": _sha256_text(norm_prose),
            "bigramBuckets": _bigram_buckets(norm_prose),
        })

    canonical_structure_json = json.dumps(structure_sections, ensure_ascii=False, separators=(",", ":"))
    return {
        "version": FINGERPRINT_VERSION,
        "structureSha256": _sha256_text(canonical_structure_json),
        "totalProseChars": total_prose_chars,
        "images": all_images,
        "coreIdentifiers": sorted(all_prose_idents),
        "structure": structure_sections,
        "sections": prose_sections,
    }


def _bigram_l1(a: list[list[int]], b: list[list[int]]) -> int:
    map_a = {k: v for k, v in a}
    map_b = {k: v for k, v in b}
    keys = set(map_a) | set(map_b)
    return sum(abs(map_a.get(k, 0) - map_b.get(k, 0)) for k in keys)


def verify_fingerprint(baseline: dict, current: dict) -> dict:
    """Compare current fingerprint against approved baseline with strict structure lock + 5%/3% typo budget."""
    errors: list[str] = []
    notes: list[str] = []

    if baseline.get("version") != FINGERPRINT_VERSION or current.get("version") != FINGERPRINT_VERSION:
        errors.append(f"FGP001 指纹版本不匹配：{baseline.get('version')} vs {current.get('version')}")
        return {"ok": False, "mode": "blocked", "errors": errors, "notes": notes}

    if baseline.get("structureSha256") != current.get("structureSha256"):
        errors.append(
            "FGP002 硬结构指纹变化（标题、代码块、行内代码、数字、链接目标、图片 WebP 哈希、表格或列表条数已改动），必须重新审查并更新回执"
        )

    base_idents = set(baseline.get("coreIdentifiers", []))
    cur_idents = set(current.get("coreIdentifiers", []))
    if base_idents != cur_idents:
        missing = sorted(base_idents - cur_idents)
        added = sorted(cur_idents - base_idents)
        parts: list[str] = []
        if missing:
            parts.append(f"丢失：{', '.join(missing[:10])}")
        if added:
            parts.append(f"新增：{', '.join(added[:10])}")
        errors.append(f"FGP003 核心标识符集合变化（{'；'.join(parts)}），禁止绕审增删技术符号")

    if errors:
        return {"ok": False, "mode": "blocked", "errors": errors, "notes": notes}

    base_list = baseline.get("sections", [])
    cur_list = current.get("sections", [])
    if len(base_list) != len(cur_list) or [s["key"] for s in base_list] != [s["key"] for s in cur_list]:
        errors.append("FGP002 章节序列不一致，必须重新审查并更新回执")
        return {"ok": False, "mode": "blocked", "errors": errors, "notes": notes}

    exact = True
    total_edited = 0
    total_base_chars = max(1, int(baseline.get("totalProseChars", 0)))

    for b_sec, c_sec in zip(base_list, cur_list):
        if b_sec["proseSha256"] == c_sec["proseSha256"]:
            continue
        exact = False
        b_chars = int(b_sec["chars"])
        c_chars = int(c_sec["chars"])
        net_deleted = max(0, b_chars - c_chars)
        l1 = _bigram_l1(b_sec.get("bigramBuckets", []), c_sec.get("bigramBuckets", []))
        est_edited = (l1 + 2) // 3
        total_edited += est_edited
        sec_budget = max(2, int(b_chars * 0.05))
        if net_deleted > sec_budget or est_edited > sec_budget:
            errors.append(
                f"FGP004 章节「{b_sec['key']}」正文改动超出单节 5% 错别字容差（净删 {net_deleted} 字 / 估算改动 {est_edited} 字，上限 {sec_budget} 字）"
            )
        if int(c_sec["causalHits"]) < int(b_sec["causalHits"]):
            errors.append(
                f"FGP005 章节「{b_sec['key']}」因果/边界信号词减少（{b_sec['causalHits']} → {c_sec['causalHits']}），禁止微调阶段削弱因果"
            )
        notes.append(f"章节「{b_sec['key']}」微调：字数 {b_chars}→{c_chars}，估算改动 {est_edited} 字")

    total_budget = max(4, int(total_base_chars * 0.03))
    if not exact and total_edited > total_budget:
        errors.append(f"FGP004 全篇正文估算改动 {total_edited} 字，超出 3% 容差上限（{total_budget} 字）")

    if errors:
        return {"ok": False, "mode": "blocked", "errors": errors, "notes": notes}
    return {
        "ok": True,
        "mode": "exact" if exact else "typo_tolerance",
        "errors": [],
        "notes": notes,
        "totalEstimatedEditedChars": total_edited,
    }


def _is_incremental_snippet(code: str) -> bool:
    first_lines = "\n".join(code.splitlines()[:3])
    return "增量" in first_lines or "「新增」" in code


def _is_exception_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        name = ast.unparse(base).split(".")[-1]
        if name.endswith(("Error", "Exception")):
            return True
    return node.name.endswith(("Error", "Exception"))


def _effective_node_lines(node: ast.AST) -> int:
    start = getattr(node, "lineno", 0)
    end = getattr(node, "end_lineno", start) or start
    return max(1, end - start + 1)


def _extract_code_core_symbols(sections: list[dict]) -> set[str]:
    """Extract core symbols that MUST be explained in visible prose:
    - primary functions (>= 10 lines, or marked with 「新增」 in incremental blocks)
    - custom Exception classes
    - ALL_CAPS module constants (Assign and AnnAssign)
    - quoted snake_case status literals
    - SQL tables & indexes
    """
    symbols: set[str] = set()
    for sec in sections:
        for block in sec["codeBlocks"]:
            lang = block["lang"]
            code = block["code"]
            if lang in {"python", "py", "python3"}:
                tree, shift = parse_example(code)
                if tree is None:
                    continue
                code_lines = code.splitlines()
                incremental = _is_incremental_snippet(code)
                body_nodes = tree.body
                if shift and len(body_nodes) == 1 and isinstance(body_nodes[0], ast.FunctionDef):
                    body_nodes = body_nodes[0].body
                for node in body_nodes:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        name = node.name
                        if len(name) < 4 or name.startswith("_") or name.startswith("test_") or name in NOISE_IDENTIFIERS:
                            continue
                        lineno = max(1, node.lineno - shift)
                        def_ctx = "\n".join(code_lines[max(0, lineno - 2):lineno])
                        marked_new = "「新增」" in def_ctx
                        if incremental and not marked_new:
                            continue
                        has_doc = ast.get_docstring(node) is not None
                        if _effective_node_lines(node) >= 10 or (marked_new and _effective_node_lines(node) >= 4) or not has_doc:
                            symbols.add(name)
                    elif isinstance(node, ast.ClassDef):
                        name = node.name
                        if len(name) < 4 or name.startswith("_") or name in NOISE_IDENTIFIERS:
                            continue
                        if _is_exception_class(node):
                            symbols.add(name)
                    elif isinstance(node, ast.Assign):
                        for target in node.targets:
                            if isinstance(target, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]{4,}", target.id):
                                if target.id not in NOISE_IDENTIFIERS:
                                    symbols.add(target.id)
                    elif isinstance(node, ast.AnnAssign):
                        if isinstance(node.target, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]{4,}", node.target.id):
                            if node.target.id not in NOISE_IDENTIFIERS:
                                symbols.add(node.target.id)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assign):
                        if any(isinstance(t, ast.Attribute) and t.attr == "status" for t in node.targets):
                            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                                val = node.value.value
                                if re.fullmatch(r"[a-z][a-z0-9_]{3,}", val) and "_" in val:
                                    symbols.add(val)
                    elif isinstance(node, ast.Dict):
                        for k, v in zip(node.keys, node.values):
                            if (isinstance(k, ast.Constant) and k.value == "status"
                                    and isinstance(v, ast.Constant) and isinstance(v.value, str)):
                                val = v.value
                                if re.fullmatch(r"[a-z][a-z0-9_]{3,}", val) and "_" in val:
                                    symbols.add(val)
            elif lang in {"sql", "postgresql", "postgres", "pgsql"}:
                for m in SQL_OBJECT_RE.finditer(code):
                    name = m.group(1)
                    if len(name) >= 4 and name not in NOISE_IDENTIFIERS:
                        symbols.add(name)
    return symbols


def _extract_svg_code_identifiers(svg_path: Path) -> set[str]:
    try:
        raw = svg_path.read_bytes().decode("utf-8-sig", errors="replace")
        root = ET.fromstring(raw)
    except (OSError, ET.ParseError):
        return set()

    chunks: list[str] = []

    def walk(elem: ET.Element) -> None:
        tag = elem.tag.split("}")[-1]
        if tag in {"defs", "style", "title", "desc", "metadata"} or _is_hidden_svg_elem(elem):
            return
        if tag == "text":
            chunks.append(" ".join(elem.itertext()))
            return
        for child in elem:
            walk(child)

    walk(root)
    return _extract_core_idents("\n".join(chunks))


def check_identifier_coverage(
    markdown: str,
    doc_path: Path,
    *,
    scanner,
    before_markdown: str | None = None,
) -> list[tuple[str, str, str]]:
    """Verify code->visible-prose coverage (COV101), SVG->code/prose alignment (COV102), and diff survival (COV103)."""
    sections = parse_document_sections(markdown, doc_path)
    # rawProseLines already has markdown link URLs & HTML comments stripped (reader-visible text only).
    full_prose = "\n".join(
        line for sec in sections
        if not DOWNLOAD_HEADING_RE.match(sec["title"])
        for line in sec["rawProseLines"]
    )
    full_code = "\n".join(b["code"] for sec in sections for b in sec["codeBlocks"])
    full_text = full_prose + "\n" + full_code

    findings: list[tuple[str, str, str]] = []

    code_symbols = _extract_code_core_symbols(sections)
    missing_in_prose = sorted(
        sym for sym in code_symbols
        if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(sym)}(?![A-Za-z0-9_])", full_prose)
    )
    if missing_in_prose:
        findings.append((
            "ERROR",
            "COV101",
            f"核心代码块定义的符号未在可见正文/表格中出现：{', '.join(missing_in_prose)}；"
            "请确认是遗漏讲解还是贴入了无关辅助函数",
        ))

    for _, svg_path in _referenced_svgs(doc_path, markdown, scanner):
        svg_idents = _extract_svg_code_identifiers(svg_path)
        ghosts = sorted(
            sym for sym in svg_idents
            if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(sym)}(?![A-Za-z0-9_])", full_text)
        )
        if ghosts:
            findings.append((
                "ERROR",
                "COV102",
                f"自绘 SVG {svg_path.name} 中的代码标识符在正文与代码块均未出现（疑似改名漂移或删秃）：{', '.join(ghosts)}",
            ))

    if before_markdown is not None:
        before_secs = parse_document_sections(before_markdown, doc_path)
        before_prose = "\n".join(
            line for sec in before_secs
            if not DOWNLOAD_HEADING_RE.match(sec["title"])
            for line in sec["rawProseLines"]
        )
        before_code_syms = _extract_code_core_symbols(before_secs)
        before_shared = {
            sym for sym in before_code_syms
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(sym)}(?![A-Za-z0-9_])", before_prose)
        }
        dropped = sorted(
            sym for sym in before_shared
            if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(sym)}(?![A-Za-z0-9_])", full_prose)
        )
        if dropped:
            findings.append((
                "ERROR",
                "COV103",
                f"瘦身前后对比发现核心标识符从可见正文丢失：{', '.join(dropped)}",
            ))

    return findings


def _split_sentences(visible_prose: str) -> list[str]:
    parts = re.split(r"[。！？；\n]+", visible_prose)
    return [p.strip() for p in parts if len(_normalize_prose(p)) >= 8]


def _sentence_retained(before_sent: str, after_pairs: list[tuple[str, str]]) -> bool:
    """Return True if a causal/boundary sentence is retained (never accept short non-causal prefixes)."""
    norm_b = _normalize_prose(before_sent)
    if not norm_b:
        return True
    b_grams = {norm_b[i:i + 2] for i in range(len(norm_b) - 1)}
    for raw_a, norm_a in after_pairs:
        if len(norm_a) < 8:
            continue
        if norm_b in norm_a:
            return True
        if not b_grams or len(norm_a) < int(len(norm_b) * 0.55):
            continue
        a_grams = {norm_a[i:i + 2] for i in range(len(norm_a) - 1)}
        overlap = len(b_grams & a_grams) / len(b_grams)
        if overlap >= 0.55 and CAUSAL_BOUNDARY_RE.search(raw_a):
            return True
    return False


def check_causal_diff(before_markdown: str, after_markdown: str, doc_path: Path | None = None) -> list[tuple[str, str, str]]:
    """Guard against slimming cuts that strip causal/boundary explanations (handles renamed/moved headings)."""
    before_secs = parse_document_sections(before_markdown, doc_path)
    after_secs = parse_document_sections(after_markdown, doc_path)
    after_by_key = {s["key"]: s for s in after_secs}
    after_by_title = {s["title"]: s for s in after_secs}
    all_after_pairs = [
        (s, _normalize_prose(s))
        for sec in after_secs
        if not DOWNLOAD_HEADING_RE.match(sec["title"])
        for s in _split_sentences("\n".join(sec["rawProseLines"]))
    ]

    findings: list[tuple[str, str, str]] = []
    for b_sec in before_secs:
        if DOWNLOAD_HEADING_RE.match(b_sec["title"]):
            continue
        b_raw = "\n".join(b_sec["rawProseLines"])
        b_chars = len(_normalize_prose(b_raw))
        if b_chars < 25:
            continue
        b_causal = [s for s in _split_sentences(b_raw) if CAUSAL_BOUNDARY_RE.search(s)]
        if not b_causal:
            continue

        a_sec = after_by_key.get(b_sec["key"]) or after_by_title.get(b_sec["title"])
        if a_sec is None:
            # Heading renamed or moved: verify against whole after-document before flagging removal.
            dropped = [s for s in b_causal if not _sentence_retained(s, all_after_pairs)]
            if dropped:
                preview = "\n    - ".join(s[:100] for s in dropped[:5])
                findings.append((
                    "ERROR",
                    "DIFF101",
                    f"章节「{b_sec['title']}」在瘦身稿中消失且未在其他小节保留，丢失 {len(dropped)}/{len(b_causal)} 句因果/边界说明：\n    - {preview}",
                ))
            continue

        a_raw = "\n".join(a_sec["rawProseLines"])
        a_chars = len(_normalize_prose(a_raw))
        shrink_ratio = (b_chars - a_chars) / b_chars if b_chars > 0 else 0.0
        a_pairs = [(s, _normalize_prose(s)) for s in _split_sentences(a_raw)]
        dropped = [s for s in b_causal if not _sentence_retained(s, a_pairs)]
        if not dropped:
            continue
        drop_ratio = len(dropped) / len(b_causal)
        if len(dropped) >= 2 or (shrink_ratio > 0.10 and drop_ratio >= 0.30):
            preview = "\n    - ".join(s[:100] for s in dropped[:5])
            findings.append((
                "ERROR",
                "DIFF101",
                f"章节「{b_sec['title']}」瘦身缩减 {shrink_ratio:.0%}，砍掉 {len(dropped)}/{len(b_causal)} 句因果/边界说明（{drop_ratio:.0%}）：\n    - {preview}",
            ))
    return findings


def check_questions(markdown: str, questions_path: Path) -> list[tuple[str, str, str]]:
    """Enforce strict allowlist physical answer isolation in questions-only.json and check visible entity survival."""
    findings: list[tuple[str, str, str]] = []
    try:
        data = json.loads(questions_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return [("ERROR", "QST100", f"题面文件读取失败：{exc}")]

    if not isinstance(data, dict):
        return [("ERROR", "QST100", "题面文件根节点必须是 JSON 对象")]

    extra_root = sorted(k for k in data if k not in ALLOWED_QUESTIONS_ROOT_KEYS)
    if extra_root:
        findings.append((
            "ERROR",
            "QST101",
            f"题面文件 {questions_path.name} 包含非白名单顶层字段：{', '.join(extra_root)}；"
            "标准答案/评分项必须物理隔离在独立 questions-key.json 中，严禁随题面传给读者审",
        ))

    questions = data.get("questions")
    if not isinstance(questions, list) or len(questions) < 2:
        findings.append((
            "ERROR",
            "QST100",
            "题面文件必须包含至少 2 道题（1 道正常实操结果 + 1 道改单条件边界预测题）",
        ))
        return findings

    # Build reader-visible document text (strip HTML comments outside code fences).
    visible_doc = "\n".join(_strip_comments_outside_fences(_split_lines_exact(normalized_source(markdown))))

    for idx, q in enumerate(questions, 1):
        if not isinstance(q, dict):
            findings.append(("ERROR", "QST100", f"第 {idx} 题必须是 JSON 对象"))
            continue
        extra_item = sorted(k for k in q if k not in ALLOWED_QUESTION_ITEM_KEYS)
        if extra_item:
            findings.append((
                "ERROR",
                "QST101",
                f"第 {idx} 题包含非白名单字段：{', '.join(extra_item)}；答案与评分依据须独立存放在 questions-key.json",
            ))
        prompt = q.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            findings.append(("ERROR", "QST100", f"第 {idx} 题缺少非空字符串 prompt"))
            continue
        must_keep: list[str] = []
        raw_mk = q.get("must_keep")
        if raw_mk is not None:
            if not isinstance(raw_mk, list) or any(not isinstance(item, str) for item in raw_mk):
                findings.append(("ERROR", "QST100", f"第 {idx} 题 must_keep 必须是字符串数组"))
            else:
                must_keep.extend(item.strip() for item in raw_mk if item.strip())
        for _, s, e, _ in _inline_code_ranges(prompt):
            tok = prompt[s:e].strip()
            if len(tok) >= 2 and tok not in must_keep:
                must_keep.append(tok)

        missing: list[str] = []
        for tok in must_keep:
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
                if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(tok)}(?![A-Za-z0-9_])", visible_doc):
                    missing.append(tok)
            elif tok not in visible_doc:
                missing.append(tok)
        if missing:
            qid = q.get("id") or f"Q{idx}"
            findings.append((
                "ERROR",
                "QST102",
                f"题目 {qid} 的必保实体/关键词在当前稿可见内容中缺失：{', '.join(missing)}；瘦身可能已砍掉答题所需事实",
            ))
    return findings


def _load_markdown_scanner():
    if __package__:
        from .check_notes import markdown_lines
        return markdown_lines
    from check_notes import markdown_lines
    return markdown_lines


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    parser = argparse.ArgumentParser(description="formal-docs 课时质量闸门：结构指纹、瘦身因果差分守卫、标识符覆盖与题面核验")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fp = sub.add_parser("fingerprint", help="计算并输出规范化结构指纹 JSON")
    p_fp.add_argument("file", type=Path, help="Markdown 笔记路径")
    p_fp.add_argument("--assets-manifest", type=Path, help="可选 NN.assets.json 路径，将本地原图映射为发布 WebP 哈希")
    p_fp.add_argument("--output", type=Path, help="可选输出 JSON 路径")

    p_vf = sub.add_parser("verify-fingerprint", help="校验当前笔记是否匹配审查基线指纹（含错别字容差）")
    p_vf.add_argument("file", type=Path, help="当前待发布 Markdown 路径")
    p_vf.add_argument("--baseline", type=Path, required=True, help="已审查回执或基线指纹 JSON 路径")
    p_vf.add_argument("--assets-manifest", type=Path, help="可选 NN.assets.json 路径")

    p_ck = sub.add_parser("check", help="执行标识符覆盖、瘦身因果差分守卫与题面实体存活检查")
    p_ck.add_argument("file", type=Path, help="当前 Markdown 笔记路径")
    p_ck.add_argument("--draft-before", type=Path, help="瘦身前初稿路径，启用因果差分守卫与标识符防丢失检查")
    p_ck.add_argument("--questions", type=Path, help="questions-only.json 路径，校验答案物理隔离与必保实体存活")
    p_ck.add_argument("--assets-manifest", type=Path, help="可选 NN.assets.json 路径，统一原图与 WebP 指纹")
    p_ck.add_argument("--write-fingerprint", type=Path, help="通过后写出结构指纹 JSON")
    p_ck.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出结果")

    args = parser.parse_args(argv)

    if args.cmd == "fingerprint":
        text = args.file.read_bytes().decode("utf-8-sig", errors="replace")
        fp = compute_fingerprint(text, args.file.resolve(), assets_manifest=args.assets_manifest)
        payload = json.dumps(fp, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
        else:
            print(payload, end="")
        return 0

    if args.cmd == "verify-fingerprint":
        text = args.file.read_bytes().decode("utf-8-sig", errors="replace")
        raw_base = json.loads(args.baseline.read_text(encoding="utf-8-sig"))
        baseline_fp = raw_base["fingerprint"] if isinstance(raw_base, dict) and "fingerprint" in raw_base else raw_base
        current_fp = compute_fingerprint(text, args.file.resolve(), assets_manifest=args.assets_manifest)
        res = verify_fingerprint(baseline_fp, current_fp)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    # cmd == "check"
    doc_path = args.file.resolve()
    text = doc_path.read_bytes().decode("utf-8-sig", errors="replace")
    before_text = args.draft_before.read_bytes().decode("utf-8-sig", errors="replace") if args.draft_before else None
    scanner = _load_markdown_scanner()

    executed = {
        "identifierCoverage": True,
        "causalDiff": before_text is not None,
        "questions": args.questions is not None,
    }
    findings: list[tuple[str, str, str]] = []
    findings.extend(check_identifier_coverage(text, doc_path, scanner=scanner, before_markdown=before_text))
    if before_text is not None:
        findings.extend(check_causal_diff(before_text, text, doc_path))
    if args.questions:
        findings.extend(check_questions(text, args.questions))

    errors = [f for f in findings if f[0] == "ERROR"]
    fp = compute_fingerprint(text, doc_path, assets_manifest=args.assets_manifest)
    if args.write_fingerprint and not errors:
        args.write_fingerprint.parent.mkdir(parents=True, exist_ok=True)
        args.write_fingerprint.write_text(json.dumps(fp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.as_json:
        print(json.dumps({
            "ok": not errors,
            "executed": executed,
            "structureSha256": fp["structureSha256"],
            "totalProseChars": fp["totalProseChars"],
            "findings": [{"level": lv, "rule": r, "detail": d} for lv, r, d in findings],
        }, ensure_ascii=False, indent=2))
    else:
        ran = [k for k, v in executed.items() if v]
        skipped = [k for k, v in executed.items() if not v]
        print(f"=== lesson_gate: {doc_path.name} ===")
        print(f"  structureSha256={fp['structureSha256'][:16]}... | proseChars={fp['totalProseChars']} | images={len(fp['images'])}")
        print(f"  已执行：{', '.join(ran)}" + (f" | 未传参跳过：{', '.join(skipped)}" if skipped else ""))
        if not findings:
            print("  通过：已执行项均无异常")
        for lv, rule, detail in findings:
            print(f"  {lv:<5} [{rule}] {detail}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
