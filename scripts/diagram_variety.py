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
DENSITY_RULES = frozenset({"DIAG103", "DIAG104", "DIAG105"})
SVG_CHARS_WARN = 550
SVG_CHARS_ERROR = 750
SVG_CARD_MAX_LINES = 3
SVG_ARROW_MAX_GAP = 3.0
SVG_ARROW_MAX_OVERLAP = 2.5
SVG_ARROW_SCAN_MAX_DIST = 24.0
CSS_CLASS_MARKER_RE = re.compile(r"\.([A-Za-z0-9_-]+)\s*\{[^}]*marker-end\s*:\s*url\(\s*#([A-Za-z0-9_-]+)\s*\)", re.S)
URL_REF_RE = re.compile(r"url\(\s*#([A-Za-z0-9_-]+)\s*\)")
PATH_TOKEN_RE = re.compile(r"[MLHVmlhv]|-?\d+(?:\.\d+)?")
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
        "arrow_issues": _check_svg_arrow_endpoints(root, vb_w, vb_h),
        "ignores": ignores,
    }


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


_TRANSLATE_RE = re.compile(r"translate\(\s*(-?\d+(?:\.\d+)?)(?:[\s,]+(-?\d+(?:\.\d+)?))?\s*\)")


def _parse_translate(raw: str | None) -> tuple[float, float]:
    dx = dy = 0.0
    if not raw:
        return dx, dy
    for m in _TRANSLATE_RE.finditer(raw):
        dx += float(m.group(1))
        if m.group(2) is not None:
            dy += float(m.group(2))
    return dx, dy


def _parse_marker_overhangs(root: ET.Element) -> dict[str, tuple[float, bool]]:
    """Return {marker_id: (tip_overhang_px, refx_too_close_to_tip)} along forward tangent."""
    overhangs: dict[str, tuple[float, bool]] = {}
    for elem in root.iter():
        if _local_name(elem.tag) != "marker":
            continue
        mid = elem.attrib.get("id")
        if not mid:
            continue
        ref_x = _float_attr(elem, "refX", 0.0) or 0.0
        max_x: float | None = None
        for child in elem.iter():
            ctag = _local_name(child.tag)
            if ctag == "path":
                nums = [float(m) for m in NUM_RE.findall(child.attrib.get("d", ""))]
                xs = nums[0::2]
                if xs:
                    max_x = max(xs) if max_x is None else max(max_x, max(xs))
            elif ctag == "polygon":
                nums = [float(m) for m in NUM_RE.findall(child.attrib.get("points", ""))]
                xs = nums[0::2]
                if xs:
                    max_x = max(xs) if max_x is None else max(max_x, max(xs))
        if max_x is None:
            max_x = _float_attr(elem, "markerWidth", ref_x) or ref_x
        units = (elem.attrib.get("markerUnits") or "strokeWidth").strip()
        # refX 离尖端不足 1.5px 时，粗线条（尤其 round 线帽）会顶穿三角形尖端外露。
        tip_clearance = max_x - ref_x
        if units == "userSpaceOnUse":
            overhangs[mid] = (max(0.0, tip_clearance), tip_clearance < 1.5)
        else:
            overhangs[mid] = (max(0.0, tip_clearance * 0.25), tip_clearance < 1.5)
    return overhangs


def _parse_class_markers(root: ET.Element) -> dict[str, str]:
    """Extract {.class -> marker_id} from inline <style> blocks."""
    mapping: dict[str, str] = {}
    for elem in root.iter():
        if _local_name(elem.tag) == "style" and elem.text:
            for cls_name, marker_id in CSS_CLASS_MARKER_RE.findall(elem.text):
                mapping[cls_name] = marker_id
    return mapping


def _last_segment_from_path(d: str) -> tuple[float, float, float, float] | None:
    """Return (prev_x, prev_y, end_x, end_y) for the last straight segment of an SVG path."""
    tokens = PATH_TOKEN_RE.findall(d)
    if not tokens:
        return None
    idx = 0
    cmd = ""
    cx = cy = 0.0
    prev_x = prev_y = 0.0
    has_seg = False
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in "MLHVmlhv":
            cmd = tok
            idx += 1
            continue
        if cmd in ("M", "L", "m", "l") and idx + 1 < len(tokens):
            nx, ny = float(tokens[idx]), float(tokens[idx + 1])
            idx += 2
            if cmd in ("m", "l"):
                nx += cx
                ny += cy
            if cmd in ("L", "l"):
                prev_x, prev_y, has_seg = cx, cy, True
            cx, cy = nx, ny
            if cmd == "M":
                cmd = "L"
            elif cmd == "m":
                cmd = "l"
        elif cmd in ("H", "h"):
            nx = float(tokens[idx])
            idx += 1
            if cmd == "h":
                nx += cx
            prev_x, prev_y, has_seg = cx, cy, True
            cx = nx
        elif cmd in ("V", "v"):
            ny = float(tokens[idx])
            idx += 1
            if cmd == "v":
                ny += cy
            prev_x, prev_y, has_seg = cx, cy, True
            cy = ny
        else:
            return None
    if not has_seg or (prev_x == cx and prev_y == cy):
        return None
    return prev_x, prev_y, cx, cy


def _check_svg_arrow_endpoints(
    root: ET.Element, vb_w: float, vb_h: float
) -> list[tuple[str, float, float, float]]:
    """Detect orthogonal arrows whose marker tip either floats >3px short of or pierces >2.5px into a target rect."""
    overhangs = _parse_marker_overhangs(root)
    class_markers = _parse_class_markers(root)
    rects: list[tuple[float, float, float, float, float]] = []
    arrows: list[tuple[float, float, float, float, float]] = []

    def walk(elem: ET.Element, ox: float, oy: float) -> None:
        dx, dy = _parse_translate(elem.attrib.get("transform"))
        nx, ny = ox + dx, oy + dy
        tag = _local_name(elem.tag)
        if tag == "rect":
            rx = _float_attr(elem, "x", 0.0) or 0.0
            ry = _float_attr(elem, "y", 0.0) or 0.0
            rw = _float_attr(elem, "width", 0.0) or 0.0
            rh = _float_attr(elem, "height", 0.0) or 0.0
            sw = _float_attr(elem, "stroke-width", 1.5) or 0.0
            # Exclude full-canvas background rects; keep cards, banners, and group frames.
            if rw >= 60 and rh >= 32 and not (rw >= vb_w * 0.98 and rh >= vb_h * 0.98):
                rects.append((nx + rx, ny + ry, rw, rh, sw))
        elif tag in ("line", "path"):
            marker_id = None
            raw_me = elem.attrib.get("marker-end", "")
            if raw_me:
                m = URL_REF_RE.search(raw_me)
                if m:
                    marker_id = m.group(1)
            if marker_id is None:
                for cls in elem.attrib.get("class", "").split():
                    if cls in class_markers:
                        marker_id = class_markers[cls]
                        break
            if marker_id is not None:
                seg = None
                if tag == "line":
                    x1 = _float_attr(elem, "x1")
                    y1 = _float_attr(elem, "y1")
                    x2 = _float_attr(elem, "x2")
                    y2 = _float_attr(elem, "y2")
                    if None not in (x1, y1, x2, y2):
                        seg = (nx + x1, ny + y1, nx + x2, ny + y2)
                else:
                    raw = _last_segment_from_path(elem.attrib.get("d", ""))
                    if raw is not None:
                        seg = (nx + raw[0], ny + raw[1], nx + raw[2], ny + raw[3])
                if seg is not None:
                    overhang, too_close = overhangs.get(marker_id, (0.0, False))
                    arrows.append((*seg, overhang, too_close))
        for child in elem:
            walk(child, nx, ny)

    walk(root, 0.0, 0.0)
    issues: list[tuple[str, float, float, float]] = []
    for p1x, p1y, p2x, p2y, overhang, too_close in arrows:
        vx, vy = p2x - p1x, p2y - p1y
        length = (vx * vx + vy * vy) ** 0.5
        if length < 1.0:
            continue
        ux, uy = vx / length, vy / length
        tip_x, tip_y = p2x + ux * overhang, p2y + uy * overhang
        if too_close:
            issues.append(("protrude", tip_x, tip_y, overhang))
            continue
        best_gap: float | None = None
        if abs(ux) >= 0.95:
            # Horizontal arrow: check nearest vertical border aligned with tip_y.
            for rx, ry, rw, rh, sw in rects:
                if not (ry <= tip_y <= ry + rh):
                    continue
                if ux > 0 and rx >= p1x - 1.0:
                    edge = rx - sw / 2.0
                    gap = edge - tip_x
                elif ux < 0 and (rx + rw) <= p1x + 1.0:
                    edge = rx + rw + sw / 2.0
                    gap = tip_x - edge
                else:
                    continue
                if -12.0 <= gap <= SVG_ARROW_SCAN_MAX_DIST:
                    if best_gap is None or abs(gap) < abs(best_gap):
                        best_gap = gap
        elif abs(uy) >= 0.95:
            # Vertical arrow: check nearest horizontal border aligned with tip_x.
            for rx, ry, rw, rh, sw in rects:
                if not (rx <= tip_x <= rx + rw):
                    continue
                if uy > 0 and ry >= p1y - 1.0:
                    edge = ry - sw / 2.0
                    gap = edge - tip_y
                elif uy < 0 and (ry + rh) <= p1y + 1.0:
                    edge = ry + rh + sw / 2.0
                    gap = tip_y - edge
                else:
                    continue
                if -12.0 <= gap <= SVG_ARROW_SCAN_MAX_DIST:
                    if best_gap is None or abs(gap) < abs(best_gap):
                        best_gap = gap
        if best_gap is None:
            continue
        if best_gap > SVG_ARROW_MAX_GAP:
            issues.append(("gap", tip_x, tip_y, best_gap))
        elif best_gap < -SVG_ARROW_MAX_OVERLAP:
            issues.append(("overlap", tip_x, tip_y, -best_gap))
    return issues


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
            findings.append(("ERROR", line_no, "图解密度", detail))

    for kind, tip_x, tip_y, dist in info.get("arrow_issues", []):
        if kind == "protrude":
            detail = (
                f"DIAG105 自绘 SVG {svg_path.name} 箭头 ({tip_x:.0f},{tip_y:.0f}) 的 marker refX 距尖端仅 {dist:.1f}px（< 1.5px），"
                "会导致粗线条/圆帽顶穿箭头尖端外露；请将 refX 缩回三角形内部（如 refX=7 对应尖端 10），并用 butt 线帽配合终点回退 3px"
            )
        elif kind == "gap":
            detail = (
                f"DIAG105 自绘 SVG {svg_path.name} 箭头尖端 ({tip_x:.0f},{tip_y:.0f}) 悬空距目标边框 {dist:.1f}px"
                f"（上限 {SVG_ARROW_MAX_GAP:.0f}px）；请按 marker 前伸量（尖端 - refX）让尖端紧贴目标框外沿"
            )
        else:
            detail = (
                f"DIAG105 自绘 SVG {svg_path.name} 箭头尖端 ({tip_x:.0f},{tip_y:.0f}) 穿入目标卡片内部 {dist:.1f}px"
                f"（上限 {SVG_ARROW_MAX_OVERLAP:.1f}px）；请将路径终点回退至目标框外沿"
            )
        if "DIAG105" in ignores:
            findings.append(("INFO", line_no, "图解几何", f"DIAG105 仅此图豁免（{ignores['DIAG105']}）；{detail}"))
        else:
            findings.append(("ERROR", line_no, "图解几何", detail))
    return findings


MERMAID_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*mermaid\b", re.I)
MERMAID_IGNORE_RE = re.compile(
    r"<!--\s*formal-docs:\s*mermaid-ignore\b([^>]*)-->", re.I
)
MERMAID_HEADER_RE = re.compile(r"^\s*(?:flowchart|graph)\s+(LR|RL|TD|TB|BT)\b\s*;?", re.I)
MERMAID_DIR_RE = re.compile(r"^\s*direction\s+(LR|RL)\b", re.I)
MERMAID_SUBGRAPH_RE = re.compile(r"^\s*subgraph\s+([A-Za-z_][\w-]*)\b", re.I)
MERMAID_SKIP_STMT_RE = re.compile(
    r"^\s*(?:end|style|classDef|class|linkStyle|click|direction|subgraph)\b", re.I
)
MERMAID_EDGE_SPLIT_RE = re.compile(
    r"\s*(?:<-->|<==>|<-.->|-->|==>|-\.->|---|===|-\.-|--[^-\n]+-->|==[^=\n]+==>|-\.[^.\n]+\.->)\s*(?:\|[^|]*\|\s*)?"
)
MERMAID_NODE_ID_RE = re.compile(r"^([A-Za-z_][\w-]*)(?:\s*(?:\[|\(|\{|\[\[|\(\(|\{\{|\(\[|>))?")
MERMAID_LR_ERROR_NODES = 5
MERMAID_MAX_WARN_NODES = 9


def _parse_mermaid_ignore(lines: list[str], fence_idx: int) -> dict[str, str]:
    """Read optional <!-- formal-docs: mermaid-ignore rules=\"DIAG106\" reason=\"...\" --> above a fence."""
    for back in (1, 2):
        idx = fence_idx - back
        if idx < 0:
            break
        raw = lines[idx].strip()
        if not raw:
            continue
        m = MERMAID_IGNORE_RE.search(raw)
        if not m:
            break
        attrs = m.group(1)
        rules_m = re.search(r'rules\s*=\s*"([^"]+)"', attrs)
        reason_m = re.search(r'reason\s*=\s*"([^"]+)"', attrs)
        if not rules_m or not reason_m or not reason_m.group(1).strip():
            break
        reason = reason_m.group(1).strip()
        return {r.strip().upper(): reason for r in rules_m.group(1).split(",") if r.strip()}
    return {}


def _strip_mermaid_preamble(body_lines: list[str]) -> list[str]:
    """Strip leading YAML frontmatter (---...---), multi-line %%{...}%% directives, and %% comments."""
    cleaned: list[str] = []
    i = 0
    n = len(body_lines)
    while i < n and not body_lines[i].strip():
        i += 1
    if i < n and body_lines[i].strip() == "---":
        i += 1
        while i < n and body_lines[i].strip() != "---":
            i += 1
        if i < n:
            i += 1
    in_directive = False
    while i < n:
        raw = body_lines[i]
        s = raw.strip()
        i += 1
        if in_directive:
            if "}%%" in s:
                in_directive = False
            continue
        if s.startswith("%%{"):
            if "}%%" not in s:
                in_directive = True
            continue
        if not s or s.startswith("%%"):
            continue
        cleaned.append(raw)
    return cleaned


def check_mermaid_layout(text: str) -> list[tuple[str, int, str, str]]:
    """DIAG106: guard against unreadable wide horizontal (LR/RL) or overcrowded flowchart Mermaid blocks."""
    lines = text.splitlines()
    findings: list[tuple[str, int, str, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        m = MERMAID_FENCE_RE.match(lines[i])
        if not m:
            i += 1
            continue
        fence_char = m.group(1)[0]
        fence_len = len(m.group(1))
        fence_line_no = i + 1
        ignores = _parse_mermaid_ignore(lines, i)
        i += 1
        body: list[str] = []
        close_re = re.compile(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}\s*$")
        while i < n and not close_re.match(lines[i]):
            body.append(lines[i])
            i += 1
        if i < n:
            i += 1

        stmts = _strip_mermaid_preamble(body)
        if not stmts:
            continue
        hdr = MERMAID_HEADER_RE.match(stmts[0])
        if not hdr:
            continue
        direction = hdr.group(1).upper()
        is_horizontal = direction in {"LR", "RL"}
        subgraph_ids: set[str] = set()
        nodes: set[str] = set()
        for raw in stmts[1:]:
            if MERMAID_DIR_RE.match(raw):
                is_horizontal = True
                continue
            sg = MERMAID_SUBGRAPH_RE.match(raw)
            if sg:
                subgraph_ids.add(sg.group(1))
                continue
            if MERMAID_SKIP_STMT_RE.match(raw):
                continue
            # Split statements on ; outside quotes, then split edges and collect node IDs.
            for part in raw.split(";"):
                part = part.strip()
                if not part or MERMAID_SKIP_STMT_RE.match(part):
                    continue
                segments = MERMAID_EDGE_SPLIT_RE.split(part)
                for seg in segments:
                    seg = seg.strip()
                    if not seg:
                        continue
                    for sub in seg.split("&"):
                        nm = MERMAID_NODE_ID_RE.match(sub.strip())
                        if nm:
                            nid = nm.group(1)
                            if nid.lower() not in {"end", "subgraph", "direction", "style", "classdef", "class"}:
                                nodes.add(nid)
        nodes -= subgraph_ids
        count = len(nodes)

        if is_horizontal and count >= MERMAID_LR_ERROR_NODES:
            detail = (
                f"DIAG106 横向 Mermaid（{direction}）包含 {count} 个节点（上限 {MERMAID_LR_ERROR_NODES - 1}），"
                "渲染易被压成细长条；请先读取 references/diagrams.md，改为纵向分组、拆图，"
                "或派独立制图子代理输出定制 SVG/WebP 并目检"
            )
            if "DIAG106" in ignores:
                findings.append(("INFO", fence_line_no, "图解布局", f"DIAG106 仅此图豁免（{ignores['DIAG106']}）；{detail}"))
            else:
                findings.append(("ERROR", fence_line_no, "图解布局", detail))
        elif count >= MERMAID_MAX_WARN_NODES:
            detail = (
                f"DIAG106 流程图 Mermaid 包含 {count} 个节点（建议 ≤ {MERMAID_MAX_WARN_NODES - 1}），"
                "信息偏密；请先读取 references/diagrams.md 评估拆图或派独立制图子代理升级为定制 SVG/WebP"
            )
            if "DIAG106" in ignores:
                findings.append(("INFO", fence_line_no, "图解布局", f"DIAG106 仅此图豁免（{ignores['DIAG106']}）；{detail}"))
            else:
                findings.append(("WARN", fence_line_no, "图解布局", detail))
    return findings


def check_diagram_variety(doc_path: Path, text: str, scanner) -> list[tuple[str, int, str, str]]:
    """Return DIAG106 Mermaid layout findings plus DIAG101-DIAG105 findings for editable SVGs."""
    findings: list[tuple[str, int, str, str]] = check_mermaid_layout(text)
    if not doc_path.parent.exists():
        return findings
    current_svgs = _referenced_svgs(doc_path, text, scanner)
    if not current_svgs:
        return findings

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
