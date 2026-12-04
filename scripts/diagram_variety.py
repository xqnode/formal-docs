"""Mechanical diagram-variety (DIAG101-DIAG102) and SVG text-density (DIAG103-DIAG104) checks."""

from __future__ import annotations

from pathlib import Path
import re
from urllib.parse import unquote
import xml.etree.ElementTree as ET

if __package__:
    from .reading_burden import _inline_code_ranges, _yaml_frontmatter_end, image_spans, normalized_source
else:
    from reading_burden import _inline_code_ranges, _yaml_frontmatter_end, image_spans, normalized_source


DIAGRAM_TYPE_RE = re.compile(
    r"<!--\s*diagram-type\s*:\s*([a-z0-9][a-z0-9_-]{1,63})\s*-->",
    re.I,
)
DIAGRAM_DENSITY_IGNORE_RE = re.compile(
    r"<!--\s*formal-docs:\s*diagram-density-ignore\b(.*?)-->",
    re.I,
)
DIAGRAM_IGNORE_ATTR_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*"([^"]*)"')
DENSITY_RULES = frozenset({"DIAG103", "DIAG104"})
SVG_CHARS_WARN = 550
SVG_CHARS_ERROR = 750
SVG_CARD_MAX_LINES = 3
LESSON_NUMBER_RE = re.compile(r"^0*(\d+)(?:[.\-_、\s]|$)")
RASTER_WITH_SVG_SOURCE = frozenset({".webp", ".png", ".jpg", ".jpeg"})
EXTERNAL_SCHEME_RE = re.compile(r"^(?:https?:|data:|mailto:|//)", re.I)
IMAGE_ALT_SPLIT_RE = re.compile(r"^!\[(?:\\.|[^\]\\])*\]\((.*)\)$", re.S)
CMARK_ESCAPED_PUNCT_RE = re.compile(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\\\]^_`{|}~])')
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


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


def _parse_density_ignores(raw_svg: str) -> dict[str, str]:
    """Parse optional top-of-SVG `formal-docs: diagram-density-ignore` comments."""
    header = "\n".join(raw_svg.splitlines()[:20])
    ignores: dict[str, str] = {}
    for match in DIAGRAM_DENSITY_IGNORE_RE.finditer(header):
        attrs = dict(DIAGRAM_IGNORE_ATTR_RE.findall(match.group(1)))
        if set(attrs) != {"rules", "reason"}:
            continue
        reason = attrs["reason"].strip()
        rules = [r.strip().upper() for r in attrs["rules"].split(",") if r.strip()]
        if not reason or not rules or any(r not in DENSITY_RULES for r in rules):
            continue
        for r in rules:
            ignores[r] = reason
    return ignores


def _float_attr(elem: ET.Element, name: str, default: float | None = None) -> float | None:
    raw = elem.attrib.get(name)
    if raw is None:
        return default
    m = NUM_RE.search(raw)
    return float(m.group(0)) if m else default


def _is_hidden_svg_elem(elem: ET.Element) -> bool:
    style = (elem.attrib.get("style") or "").lower().replace(" ", "")
    if "display:none" in style or "visibility:hidden" in style or "opacity:0;" in style or style.endswith("opacity:0"):
        return True
    if (elem.attrib.get("display") or "").strip().lower() == "none":
        return True
    if (elem.attrib.get("visibility") or "").strip().lower() in {"hidden", "collapse"}:
        return True
    op = _float_attr(elem, "opacity")
    return op is not None and op <= 0.0


def _svg_canvas_size(root: ET.Element) -> tuple[float, float]:
    vb = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        try:
            w, h = float(vb[2]), float(vb[3])
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            pass
    w = _float_attr(root, "width", 1200.0) or 1200.0
    h = _float_attr(root, "height", 700.0) or 700.0
    return w, h


def _visible_text_content(elem: ET.Element) -> str:
    """Collect non-whitespace text from an SVG `<text>` element, skipping hidden `<tspan>` children."""
    parts: list[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        if not _is_hidden_svg_elem(child):
            parts.append(_visible_text_content(child))
        if child.tail:
            parts.append(child.tail)
    return re.sub(r"\s+", "", "".join(parts))


def _text_line_count(text_elem: ET.Element, base_y: float | None) -> int:
    """Count distinct visual baseline rows inside a `<text>` element (ignoring hidden or same-y `<tspan>`)."""
    tspans = [
        child for child in text_elem
        if child.tag.endswith("tspan") and not _is_hidden_svg_elem(child) and _visible_text_content(child)
    ]
    if len(tspans) <= 1:
        return 1
    seen_y: list[float] = []
    cur_y = base_y if base_y is not None else 0.0
    for idx, ts in enumerate(tspans):
        y_attr = _float_attr(ts, "y")
        dy_attr = _float_attr(ts, "dy")
        if y_attr is not None:
            cur_y = y_attr
        elif dy_attr is not None and abs(dy_attr) > 0.5:
            cur_y += dy_attr
        elif idx == 0:
            pass
        if not any(abs(cur_y - prev) <= 1.0 for prev in seen_y):
            seen_y.append(cur_y)
    return max(1, len(seen_y))


def _effective_text_anchor(text_elem: ET.Element) -> tuple[float | None, float | None]:
    tx = _float_attr(text_elem, "x")
    ty = _float_attr(text_elem, "y")
    if tx is not None and ty is not None:
        return tx, ty
    for child in text_elem:
        if child.tag.endswith("tspan") and not _is_hidden_svg_elem(child):
            if tx is None:
                tx = _float_attr(child, "x")
            if ty is None:
                ty = _float_attr(child, "y")
            if tx is not None and ty is not None:
                break
    return tx, ty


def analyze_svg_density(svg_path: Path) -> dict | None:
    """Measure visible `<text>` char count and max text lines inside any card `<rect>`."""
    try:
        raw = svg_path.read_bytes().decode("utf-8-sig", errors="replace")
    except OSError:
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return {"parse_error": True}

    vb_w, vb_h = _svg_canvas_size(root)
    ignores = _parse_density_ignores(raw)

    # Walk while skipping <defs> and hidden subtrees; accumulate simple translate(dx, dy).
    translate_re = re.compile(r"translate\(\s*(-?\d+(?:\.\d+)?)(?:[\s,]+(-?\d+(?:\.\d+)?))?\s*\)")
    cards: list[tuple[float, float, float, float, float]] = []
    texts: list[tuple[float, float, int, str]] = []
    total_chars = 0

    def walk(elem: ET.Element, ox: float, oy: float) -> None:
        nonlocal total_chars
        tag = elem.tag.split("}")[-1]
        if tag in {"defs", "style", "title", "desc", "metadata"} or _is_hidden_svg_elem(elem):
            return
        dx, dy = 0.0, 0.0
        tf = elem.attrib.get("transform", "")
        for m in translate_re.finditer(tf):
            dx += float(m.group(1))
            dy += float(m.group(2) or 0.0)
        nx, ny = ox + dx, oy + dy

        if tag == "rect":
            rx = _float_attr(elem, "x", 0.0)
            ry = _float_attr(elem, "y", 0.0)
            rw = _float_attr(elem, "width", 0.0)
            rh = _float_attr(elem, "height", 0.0)
            if rx is not None and ry is not None and rw and rh:
                # Candidate cards exclude full-canvas/large-zone wrappers and tiny pill badges.
                if 80 <= rw <= vb_w * 0.72 and 42 <= rh <= vb_h * 0.45:
                    cards.append((nx + rx, ny + ry, rw, rh, rw * rh))
        elif tag == "text":
            content = _visible_text_content(elem)
            if content:
                total_chars += len(content)
                tx, ty = _effective_text_anchor(elem)
                if tx is not None and ty is not None:
                    texts.append((nx + tx, ny + ty, _text_line_count(elem, ty), content))
            return

        for child in elem:
            walk(child, nx, ny)

    walk(root, 0.0, 0.0)

    # Assign each text element to its smallest enclosing card rect.
    card_lines: dict[int, list[str]] = {}
    for tx, ty, lines_n, content in texts:
        best_idx: int | None = None
        best_area: float | None = None
        for idx, (cx, cy, cw, ch, area) in enumerate(cards):
            # SVG text y is baseline, so allow small top offset inside the card.
            if cx - 4 <= tx <= cx + cw + 4 and cy <= ty <= cy + ch + 4:
                if best_area is None or area < best_area:
                    best_area = area
                    best_idx = idx
        if best_idx is not None:
            bucket = card_lines.setdefault(best_idx, [])
            bucket.append(content)
            for _ in range(lines_n - 1):
                bucket.append("")

    dense_cards: list[tuple[str, int]] = []
    for idx, items in card_lines.items():
        if len(items) > SVG_CARD_MAX_LINES:
            title = next((s for s in items if s), f"card#{idx + 1}")[:18]
            dense_cards.append((title, len(items)))

    return {
        "parse_error": False,
        "chars": total_chars,
        "dense_cards": dense_cards,
        "ignores": ignores,
    }


def check_svg_density(line_no: int, svg_path: Path) -> list[tuple[str, int, str, str]]:
    """Return DIAG103 (total text chars) and DIAG104 (>3 lines per card) findings for one SVG."""
    info = analyze_svg_density(svg_path)
    if not info:
        return []
    if info.get("parse_error"):
        return [("WARN", line_no, "图解密度", f"DIAG103 无法解析自绘 SVG {svg_path.name} 的 XML 结构，已跳过静态密度检查")]

    findings: list[tuple[str, int, str, str]] = []
    ignores: dict[str, str] = info["ignores"]
    chars: int = info["chars"]
    if chars > SVG_CHARS_WARN:
        level = "ERROR" if chars > SVG_CHARS_ERROR else "WARN"
        detail = (
            f"DIAG103 自绘 SVG {svg_path.name} 可见文本达 {chars} 字"
            f"（告警 > {SVG_CHARS_WARN}，阻断 > {SVG_CHARS_ERROR}）；"
            "图中塞字过多会破坏 5 秒可读性，请精简卡片说明并把细则移回正文表格"
        )
        if "DIAG103" in ignores:
            findings.append(("INFO", line_no, "图解密度", f"DIAG103 仅此图豁免（{ignores['DIAG103']}）；{detail}"))
        else:
            findings.append((level, line_no, "图解密度", detail))

    for card_title, line_count in info["dense_cards"]:
        detail = (
            f"DIAG104 自绘 SVG {svg_path.name} 卡片「{card_title}」含 {line_count} 行文本"
            f"（建议不超过 {SVG_CARD_MAX_LINES} 行）；请收束为标题 + 核心标识 + 1 行动作说明"
        )
        if "DIAG104" in ignores:
            findings.append(("INFO", line_no, "图解密度", f"DIAG104 仅此图豁免（{ignores['DIAG104']}）；{detail}"))
        else:
            findings.append(("WARN", line_no, "图解密度", detail))
    return findings


def check_diagram_variety(doc_path: Path, text: str, scanner) -> list[tuple[str, int, str, str]]:
    """Return DIAG101-DIAG102 variety and DIAG103-DIAG104 density findings for editable SVGs."""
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
        findings.extend(check_svg_density(line_no, svg_path))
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
