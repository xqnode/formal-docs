"""Mechanical diagram-variety checks (DIAG101-DIAG102) for local editable SVG sources."""

from __future__ import annotations

from pathlib import Path
import re
from urllib.parse import unquote

if __package__:
    from .reading_burden import _inline_code_ranges, _yaml_frontmatter_end, image_spans, normalized_source
else:
    from reading_burden import _inline_code_ranges, _yaml_frontmatter_end, image_spans, normalized_source


DIAGRAM_TYPE_RE = re.compile(
    r"<!--\s*diagram-type\s*:\s*([a-z0-9][a-z0-9_-]{1,63})\s*-->",
    re.I,
)
LESSON_NUMBER_RE = re.compile(r"^0*(\d+)(?:[.\-_、\s]|$)")
RASTER_WITH_SVG_SOURCE = frozenset({".webp", ".png", ".jpg", ".jpeg"})
EXTERNAL_SCHEME_RE = re.compile(r"^(?:https?:|data:|mailto:|//)", re.I)
IMAGE_ALT_SPLIT_RE = re.compile(r"^!\[(?:\\.|[^\]\\])*\]\((.*)\)$", re.S)
CMARK_ESCAPED_PUNCT_RE = re.compile(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\\\]^_`{|}~])')


def _extract_image_destination(markdown_image: str) -> str:
    """Extract raw destination target from a single `![alt](dest ...)` Markdown image token."""
    match = IMAGE_ALT_SPLIT_RE.fullmatch(markdown_image)
    if not match:
        return ""
    inner = match.group(1).strip()
    if not inner:
        return ""
    if inner.startswith("<"):
        end = inner.find(">")
        return inner[1:end].strip() if end > 0 else ""
    # Destination ends before optional whitespace + title.
    return inner.split()[0].strip()


def _resolve_editable_svg(doc_path: Path, raw_dest: str) -> Path | None:
    """Resolve a local Markdown image link to its editable .svg source if one exists."""
    cleaned = raw_dest.split("#", 1)[0].split("?", 1)[0].strip()
    if not cleaned or EXTERNAL_SCHEME_RE.match(cleaned):
        return None
    cleaned = CMARK_ESCAPED_PUNCT_RE.sub(r"\1", cleaned)
    rel_path = Path(unquote(cleaned))
    candidate = (doc_path.parent / rel_path) if not rel_path.is_absolute() else rel_path
    suffix = candidate.suffix.lower()
    if suffix == ".svg":
        return candidate.resolve() if candidate.is_file() else None
    if suffix in RASTER_WITH_SVG_SOURCE:
        svg_sibling = candidate.with_suffix(".svg")
        return svg_sibling.resolve() if svg_sibling.is_file() else None
    return None


def _referenced_svgs(doc_path: Path, text: str, scanner) -> list[tuple[int, Path]]:
    """Collect unique (first_line_no, svg_path) pairs referenced by a Markdown document."""
    lines = normalized_source(text).splitlines()
    fm_end = _yaml_frontmatter_end(lines)
    refs: list[tuple[int, Path]] = []
    seen: set[Path] = set()

    for line_no, raw, kind, _ in scanner(lines, normalized=True):
        if line_no <= fm_end or kind != "text":
            continue
        code_ranges = _inline_code_ranges(raw)
        for match in image_spans(raw):
            if any(start <= match.start() < end for start, _, _, end in code_ranges):
                continue
            dest = _extract_image_destination(match.group(0))
            svg_path = _resolve_editable_svg(doc_path, dest)
            if svg_path is not None and svg_path not in seen:
                seen.add(svg_path)
                refs.append((line_no, svg_path))
    return refs


def read_diagram_type(svg_path: Path) -> str | None:
    """Read `<!-- diagram-type: <slug> -->` from the header of an SVG file (first 15 lines)."""
    try:
        raw = svg_path.read_bytes().decode("utf-8-sig", errors="replace")
    except OSError:
        return None
    header = "\n".join(raw.splitlines()[:15])
    match = DIAGRAM_TYPE_RE.search(header)
    return match.group(1).lower() if match else None


def _find_previous_lesson(doc_path: Path) -> Path | None:
    """Find the unique sibling Markdown lesson numbered N-1 in the same directory."""
    match = LESSON_NUMBER_RE.match(doc_path.stem)
    if not match:
        return None
    num = int(match.group(1))
    if num <= 0 or not doc_path.parent.is_dir():
        return None
    target_num = num - 1
    current_real = doc_path.resolve()
    candidates: list[Path] = []
    for sibling in sorted(doc_path.parent.glob("*.md")):
        if sibling.resolve() == current_real:
            continue
        sib_match = LESSON_NUMBER_RE.match(sibling.stem)
        if sib_match and int(sib_match.group(1)) == target_num:
            candidates.append(sibling)
    return candidates[0] if len(candidates) == 1 else None


def check_diagram_variety(doc_path: Path, text: str, scanner) -> list[tuple[str, int, str, str]]:
    """Return DIAG101-DIAG102 WARN findings for editable SVG diagram variety."""
    if not doc_path.parent.exists():
        return []
    current_svgs = _referenced_svgs(doc_path, text, scanner)
    if not current_svgs:
        return []

    findings: list[tuple[str, int, str, str]] = []
    prev_doc = _find_previous_lesson(doc_path)
    prev_types: dict[str, list[str]] = {}
    if prev_doc is not None:
        try:
            prev_text = prev_doc.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError:
            prev_text = ""
        for _, prev_svg in _referenced_svgs(prev_doc, prev_text, scanner):
            ptype = read_diagram_type(prev_svg)
            if ptype:
                prev_types.setdefault(ptype, []).append(prev_svg.name)

    seen_in_doc: dict[str, str] = {}
    for line_no, svg_path in current_svgs:
        dtype = read_diagram_type(svg_path)
        if not dtype:
            findings.append((
                "WARN",
                line_no,
                "图型多样性",
                f"DIAG101 自绘 SVG {svg_path.name} 顶部缺少图型标识注释（如 <!-- diagram-type: sequence-swimlane -->）；"
                "补齐后可自动检查本节内与相邻课节是否撞脸",
            ))
            continue
        if dtype in seen_in_doc:
            findings.append((
                "WARN",
                line_no,
                "图型多样性",
                f"DIAG102 自绘 SVG {svg_path.name} 与本节前图 {seen_in_doc[dtype]} 使用了相同图型（{dtype}）；"
                "确认是否撞脸，优先按不同知识点机制切换骨架",
            ))
        else:
            seen_in_doc[dtype] = svg_path.name
        if prev_doc is not None and dtype in prev_types:
            prev_names = "、".join(prev_types[dtype])
            findings.append((
                "WARN",
                line_no,
                "图型多样性",
                f"DIAG102 自绘 SVG {svg_path.name} 的图型（{dtype}）与上一节 {prev_doc.name} 中的 {prev_names} 重复；"
                "请切换图型骨架并配合视觉外审带上一节图做防撞脸核对",
            ))
    return findings
