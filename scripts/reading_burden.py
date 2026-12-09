"""Locate reading-load review candidates; never infer quality from length or image count.

The caller supplies the shared Markdown scanner. Reviews are local data, bound to
the current source and analysis, and never interpreted as commands or Markdown.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import unicodedata


DETECTOR = "reading-burden/3"
SCHEMA_VERSION = 2
DEFAULT_SENSITIVITY = {
    "prose_run_chars": 600,
    "prose_run_paragraphs": 4,
    "code_lines": 28,
}
BURDEN_HARD_RULES = frozenset({"RD201", "RD202", "RD203", "RD204", "RD205"})
BURDEN_MAX_LONG_BLOCKS = 4
BURDEN_MAX_PRIMARY_CODE_LINES = 320
BURDEN_MAX_DATA_LINES = 45
BURDEN_MAX_SHELL_LINES = 40
BURDEN_REPEAT_MIN_LINES = 35
PROSE_BRICK_CHARS = 400
PROSE_DENSE_PARAGRAPH_CHARS = 260
PROSE_PAREN_CHARS = 80
PROSE_INLINE_CODE_SPANS = 15
PROSE_TABLE_CELL_CHARS = 150
PROSE_TABLE_CELL_WARN_CHARS = 150
PROSE_TABLE_CELL_ERROR_CHARS = 260
PROSE_SENTENCE_CHARS = 200
PROSE_SENTENCE_CODE_CAP = 8
PROSE_LIST_WALL_CHARS = 1200
PROSE_LIST_WALL_ITEMS = 6
PROSE_DENSE_LIST_CHARS = 700
PROSE_DENSE_LIST_ITEMS = 5
PROSE_PATH_WALL_COUNT = 4
PROSE_CAPSULE_MIN_SPANS = 12
PROSE_CAPSULE_MIN_RAW_CHARS = 120
PROSE_CAPSULE_VISUAL_RATIO = 0.45
PROSE_CAPSULE_RAW_CHARS = 180
PROSE_NO_BREATHER_CHARS = 1000
PROSE_NO_BREATHER_DENSE_STREAK = 3
PROSE_IGNORE_RULES = frozenset({"RD301", "RD302", "RD304", "RD305", "RD306", "RD308", "RD309"})
PROSE_IGNORE_COMMENT = re.compile(
    r"^\s*<!--\s*formal-docs:\s*prose-ignore\b(.*?)-->\s*$",
    re.I,
)
BURDEN_DATA_LANGUAGES = frozenset({
    "json", "jsonc", "yaml", "yml", "toml", "xml",
    "text", "txt", "output", "plain", "log", "csv",
})
BURDEN_SHELL_LANGUAGES = frozenset({
    "powershell", "pwsh", "ps1", "bash", "sh", "shell", "zsh", "cmd", "bat",
})
BURDEN_NON_SOURCE_LANGUAGES = (
    BURDEN_DATA_LANGUAGES
    | BURDEN_SHELL_LANGUAGES
    | frozenset({"", "mermaid", "markdown", "md", "dotenv", "env", "ini", "conf", "diff", "indented"})
)
BURDEN_LANG_FAMILY = {
    "py": "python", "python": "python", "python3": "python",
    "js": "javascript", "javascript": "javascript", "mjs": "javascript", "cjs": "javascript",
    "ts": "typescript", "typescript": "typescript",
    "jsx": "jsx", "tsx": "tsx",
}
BURDEN_IGNORE_COMMENT = re.compile(
    r"^\s*<!--\s*formal-docs:\s*burden-gate-ignore\b(.*?)-->\s*$",
    re.I,
)
BURDEN_IGNORE_ATTR = re.compile(r'([a-zA-Z_]+)\s*=\s*"([^"]*)"')
SOURCE_PATH_MENTION = re.compile(
    r"(?<![A-Za-z0-9_/-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|js|jsx|ts|tsx|vue|java|go|rs|sql|html|css|scss))(?![A-Za-z0-9_.-])"
)
DEF_SIGNATURE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:def|class|function|interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
COMMENT_ONLY_LINE = re.compile(r"^\s*(?:#|//|/\*|\*|\*/|--|<!--)")
TRIVIAL_CODE_LINE = re.compile(r"^[\s{}\[\](),;:'\"`]+$|^return$|^pass$|^break$|^continue$")
# Inline destinations allow escaped punctuation, a balanced parenthesis pair,
# angle-bracket destinations and optional titles. Literal code is masked below.
IMAGE = re.compile(
    r"!\[(?:\\.|[^\]\\])*\]\([ \t]*"
    r"(?:<[^<>\n]*>|(?:\\.|[^\\()\s]|\((?:\\.|[^\\()\s])*\))+)"
    r'''(?:[ \t]+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^)\\])*\)))?[ \t]*\)'''
)
HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
TABLE_DIVIDER = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
INLINE_CODE_SPAN = re.compile(r"(`+)([^`]*?)\1")
DETAILS_OPEN_TAG = re.compile(r"<details(?:\s+[^>]*)?>", re.I)
DETAILS_CLOSE_TAG = re.compile(r"</details\s*>", re.I)
SUMMARY_TAG = re.compile(r"</?summary(?:\s+[^>]*)?>", re.I)
DETAILS_TOKEN_RE = re.compile(r"<(/?)(details|summary)(\s+[^>]*)?>", re.I)
OS_TAB_SUMMARY_RE = re.compile(
    r"^(?:Windows(?:\s*[（(][^）)]{1,24}[）)])?|macOS|Linux|macOS\s*/\s*Linux|Ubuntu(?:\s*/\s*Debian)?)$",
    re.I,
)
BANNED_DETAILS_SUMMARY_RE = re.compile(
    r"展开.{0,12}完整|完整(?:的)?\s*(?:代码|源码|文件|实现|内容|配置|脚本|输出|JSON|[A-Za-z0-9_./-]+\.[A-Za-z0-9]+)|整文件(?:替换|对照)?",
    re.I,
)
PRE_TAG_RE = re.compile(r"<pre(?:\s|>|$)", re.I)
CLEAN_DETAILS_ATTR_RE = re.compile(r'^class\s*=\s*"optional-reading"$', re.I)
INLINE_HTML_TAG_RE = re.compile(r"</?[A-Za-z][^>\n]*>")
OS_TAB_MAX_SINGLE_CODE_LINES = 16
OS_TAB_MAX_TOTAL_CODE_LINES = 25
DETAILS_MAX_INNER_NONEMPTY_LINES = 45
ALLOW_DETAILS_MAX_CODE_CEILING = 20
ALLOW_DETAILS_DEFAULT_MAX_CODE_LINES = 15
_GENERIC_ATOM = (
    r"(?:已经检查过|已经检查|已检查过|已检查|已复核|已审阅|检查完成|复核完成|"
    r"未发现问题|没有问题|无问题|可以通过|通过|符合要求|无需配图|不需要配图|"
    r"无需修改|不需要修改|保留原样|保持原样|不适用|同上|"
    r"阅读本文|阅读文章|阅读此文|阅读内容|查看本文|了解内容|理解本文|检查|ok|no problem|n/?a)"
)
_GENERIC_PADDING = r'''[\s,，。.!！?？;；、:：()（）“”「」'"/]*'''
_GENERIC_CONNECTOR = r"(?:并且|而且|所以|因此|同时|仍然|并|且|也|和|及|或|故|and|so|therefore)"
GENERIC = re.compile(
    rf"^{_GENERIC_PADDING}(?:{_GENERIC_CONNECTOR}{_GENERIC_PADDING})?{_GENERIC_ATOM}"
    rf"(?:{_GENERIC_PADDING}(?:{_GENERIC_CONNECTOR}{_GENERIC_PADDING})?{_GENERIC_ATOM})*{_GENERIC_PADDING}$",
    re.I,
)


def escaped_at(text: str, position: int) -> bool:
    """An odd backslash run escapes Markdown punctuation; an even run does not."""
    start = position
    while start > 0 and text[start - 1] == "\\":
        start -= 1
    return (position - start) % 2 == 1


def _inline_code_ranges(text: str) -> list[tuple[int, int, int, int]]:
    """Return (span_start, inner_start, inner_end, span_end) for matched backtick code spans."""
    ranges: list[tuple[int, int, int, int]] = []
    position = 0
    while position < len(text):
        if text[position] != "`" or escaped_at(text, position):
            position += 1
            continue
        opening_end = position
        while opening_end < len(text) and text[opening_end] == "`":
            opening_end += 1
        width = opening_end - position
        closing = next((m for m in re.finditer(r"`+", text[opening_end:]) if len(m[0]) == width), None)
        if closing:
            inner_end = opening_end + closing.start()
            span_end = opening_end + closing.end()
            ranges.append((position, opening_end, inner_end, span_end))
            position = span_end
        else:
            position = opening_end
    return ranges


def image_spans(text: str):
    """Recognize explicit inline images outside literal backtick spans and escapes.

    Match code delimiters by exact run length. Unmatched delimiters are literal,
    so a genuine image following an unmatched backtick can still be recognized.
    """
    masked = list(text)
    for span_start, _, _, span_end in _inline_code_ranges(text):
        masked[span_start:span_end] = " " * (span_end - span_start)
    return [match for match in IMAGE.finditer("".join(masked)) if not escaped_at(text, match.start())]


def without_images(text: str) -> str:
    spans = image_spans(text)
    for match in reversed(spans):
        text = text[:match.start()] + text[match.end():]
    return text


def generic_judgment(value) -> bool:
    """Reject only empty/nontext or purely generic combinations, not short reasons."""
    return (not isinstance(value, str) or not value.strip()
            or GENERIC.fullmatch(unicodedata.normalize("NFKC", value).strip()) is not None)


def reason_identity(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in value if not char.isspace() and not unicodedata.category(char).startswith("P"))


def complete_evidence(quote, source: str) -> bool:
    """Accept an actual record line or complete sentence, never a random substring."""
    if (not isinstance(quote, str) or not re.search(r"[A-Za-z0-9\u3400-\u9fff]", quote)
            or re.match(r"^\s*(?:#{1,6}\s|`{3,}|~{3,})", source)):
        return False
    quote, source = quote.strip(), source.strip()
    if quote == source:
        return True
    # Sentence boundaries, not a minimum number of characters, define evidence.
    sentences = re.split(r"(?<=[。！？!?；;])|(?<=\.)\s+(?=[A-Za-z])", source)
    return quote in [sentence.strip() for sentence in sentences if sentence.strip()]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalized_source(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def sensitivity(config: dict) -> dict:
    value = config.get("reading_burden", {})
    if not isinstance(value, dict):
        raise ValueError("reading_burden 必须是候选检测灵敏度对象")
    unknown = set(value) - set(DEFAULT_SENSITIVITY)
    if unknown:
        raise ValueError("reading_burden 不支持配置项：" + "、".join(sorted(unknown)))
    result = DEFAULT_SENSITIVITY | value
    for key, number in result.items():
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError(f"reading_burden.{key} 必须为正整数；它只调节候选灵敏度，不是交付配额")
    return result


@dataclass
class Block:
    kind: str
    start: int
    end: int
    text: str
    language: str = ""
    context: tuple = ()


@dataclass
class Section:
    title: str
    start: int
    end: int
    blocks: list[Block] = field(default_factory=list)


def sections_from(text: str, scanner) -> list[Section]:
    lines = text.splitlines()
    sections = [Section("开头", 1, len(lines))]
    headings: list[tuple[int, str]] = []
    pending: list[tuple[int, str, str]] = []
    fence: tuple[int, str] | None = None
    fence_body: list[str] = []
    blank_contexts: dict[int, tuple] = {}
    frontmatter_end = 0
    if lines and lines[0].strip() == "---":
        for index, line in enumerate(lines[1:], 2):
            if line.strip() in {"---", "..."}:
                frontmatter_end = index
                break

    def flush():
        if not pending:
            return
        content = "\n".join(item[1] for item in pending)
        kind = pending[0][2]
        if len(pending) > 1 and TABLE_DIVIDER.fullmatch(pending[1][1]):
            kind = "table"
        sections[-1].blocks.append(Block(kind, pending[0][0], pending[-1][0], content))
        pending.clear()

    for number, line, kind, context in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind in {"text", "code"} and not line.strip():
            blank_contexts[number] = context
        if kind == "open":
            flush()
            fence = (number, context)
            fence_body = []
            continue
        if kind == "body":
            fence_body.append(line)
            continue
        if kind in {"close", "unclosed"}:
            if fence:
                opening, language = fence
                end = number if kind == "close" else len(lines)
                sections[-1].blocks.append(Block(
                    "visual" if language == "mermaid" else "code",
                    opening, end, "\n".join(fence_body), language,
                ))
                fence = None
            continue
        # Losing a quote/list container can terminate a fence without a closer.
        if fence:
            opening, language = fence
            sections[-1].blocks.append(Block("code", opening, number - 1, "\n".join(fence_body), language))
            fence = None
        if kind == "comment":
            flush()
            continue
        if kind == "code":
            flush()
            previous = sections[-1].blocks[-1] if sections[-1].blocks else None
            if (previous and previous.language == "indented" and previous.context == context
                    and all(blank_contexts.get(n) == context for n in range(previous.end + 1, number))):
                # Blank lines inside the same quote/list container continue an
                # indented block. Real prose and container changes end it.
                previous.text += "\n" * (number - previous.end) + line
                previous.end = number
            else:
                sections[-1].blocks.append(Block("code", number, number, line, "indented", context))
            continue
        if not line.strip():
            flush()
            continue
        heading = HEADING.match(line)
        is_quote = any(item[0] == "quote" for item in context)
        is_list = any(item[0] == "list" for item in context)
        if heading and not is_quote and not is_list:
            flush()
            level, title = len(heading[1]), heading[2]
            headings = [(depth, value) for depth, value in headings if depth < level]
            headings.append((level, title))
            sections[-1].end = number - 1
            sections.append(Section(" / ".join(value for _, value in headings), number, len(lines)))
            continue
        if image_spans(line):
            flush()
            sections[-1].blocks.append(Block("visual", number, number, line))
            remaining = without_images(line).strip()
            if remaining:
                pending.append((number, remaining, "paragraph"))
            continue
        block_kind = "quote" if is_quote else "list" if is_list else "paragraph"
        if pending and pending[-1][2] != block_kind:
            flush()
        pending.append((number, line, block_kind))
    flush()
    if fence:
        opening, language = fence
        sections[-1].blocks.append(Block("code", opening, len(lines), "\n".join(fence_body), language))
    return [section for section in sections if section.blocks]


def visible_chars(text: str) -> int:
    text = without_images(text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return len(re.sub(r"\s|[`*#|]", "", text))


def opening_analysis(sections: list[Section], text: str) -> dict:
    """Locate reviewable opening text by structure, never by length or a hook formula."""
    lines = text.splitlines()

    def prose_lines(section):
        return [n for block in section.blocks
                if block.kind in {"paragraph", "list", "quote", "table"}
                for n in range(block.start, block.end + 1)
                if re.search(r"[A-Za-z0-9\u3400-\u9fff]", lines[n - 1])
                and not TABLE_DIVIDER.fullmatch(lines[n - 1])]

    eligible = [(section, prose_lines(section)) for section in sections]
    eligible = [(section, numbers) for section, numbers in eligible if numbers]
    if not eligible:
        # Code/output-only material has no reader-facing prose opening to assess.
        return {"required": False, "evidence_lines": [], "transition_lines": []}
    section, section_lines = eligible[0]
    prose_blocks = [b for b in section.blocks if any(b.start <= n <= b.end for n in section_lines)]
    # A preamble before a body heading may span several paragraphs. When there
    # is no preamble, review the first prose block, not the end of a long chapter.
    is_preamble = section.title == "开头" and len(eligible) > 1
    opening_lines = section_lines if is_preamble else [n for n in section_lines
                                                     if prose_blocks[0].start <= n <= prose_blocks[0].end]
    transition_lines = list(opening_lines)
    if not is_preamble and len(prose_blocks) > 1:
        block = prose_blocks[1]
        transition_lines += [n for n in section_lines if block.start <= n <= block.end]
    elif len(eligible) > 1:
        next_section, next_lines = eligible[1]
        first_block = next(block for block in next_section.blocks
                           if any(block.start <= n <= block.end for n in next_lines))
        transition_lines += [n for n in next_lines if first_block.start <= n <= first_block.end]
    return {"required": True, "section": section.title,
            "evidence_lines": opening_lines, "transition_lines": transition_lines,
            "excerpt": "\n".join(lines[n - 1] for n in opening_lines)[:500]}


def opening_template() -> dict:
    return {"status": "pending", "reader": "", "reader_task": "",
            **{key: {"rationale": "", "evidence": {"line": 0, "quote": ""}}
               for key in ("entry", "prerequisites", "transition")}}


def opening_review_errors(opening: dict, saved: dict, text: str) -> list[str]:
    if not opening["required"]:
        return []
    review = saved.get("opening", {}).get("review") if isinstance(saved.get("opening"), dict) else None
    if not isinstance(review, dict) or review.get("status") != "reviewed":
        return ["OPG001 开头复核未完成；需记录读者入口、概念前置与正文承接，pending/revise/defer 不表示通过"]
    atom = rf"(?:{_GENERIC_ATOM}|开头自然|自然流畅|引导自然|衔接自然|过渡自然|容易理解|能看懂|概念已解释|术语已解释|没有陌生术语|符合初学者|适合初学者|无需前置知识)"
    generic = re.compile(rf"^{_GENERIC_PADDING}(?:{_GENERIC_CONNECTOR}{_GENERIC_PADDING})?{atom}(?:{_GENERIC_PADDING}(?:{_GENERIC_CONNECTOR}{_GENERIC_PADDING})?{atom})*{_GENERIC_PADDING}$", re.I)

    def empty_judgment(value):
        return generic_judgment(value) or generic.fullmatch(unicodedata.normalize("NFKC", value).strip()) is not None

    errors = []
    if any(empty_judgment(review.get(key)) for key in ("reader", "reader_task")):
        errors.append("OPG002 开头复核需说明目标读者已有基础与具体阅读任务")
    reasons = set()
    lines = normalized_source(text).splitlines()
    for key in ("entry", "prerequisites", "transition"):
        item = review.get(key)
        if not isinstance(item, dict):
            errors.append(f"OPG002 开头复核缺少 {key} 的理由与原文证据")
            continue
        rationale = item.get("rationale")
        if empty_judgment(rationale):
            errors.append(f"OPG002 {key} 需说明具体判断，不能仅写自然流畅或已检查")
        else:
            identity = reason_identity(rationale)
            if identity in reasons:
                errors.append(f"OPG002 {key} 复用了同一理由，需分别解释入口、概念和承接")
            reasons.add(identity)
        evidence = item.get("evidence")
        if not isinstance(evidence, dict):
            errors.append(f"OPG002 {key} 缺少原文证据")
            continue
        line, quote = evidence.get("line"), evidence.get("quote")
        allowed = opening["transition_lines"] if key == "transition" else opening["evidence_lines"]
        if (type(line) is not int or line not in allowed or line > len(lines)
                or not complete_evidence(quote, lines[line - 1])):
            errors.append(f"OPG002 {key} 需引用开头范围的完整原句；承接可引用下一节首段，不能引用标题、代码或后文来代替")
    return errors


def analyze(text: str, scanner, config: dict | None = None) -> dict:
    """Return section measurements and contextual candidates, with no quality verdict."""
    text = normalized_source(text)
    policy = sensitivity(config or {})
    sections = sections_from(text, scanner)
    metrics, candidates = [], []

    def add(rule: str, section: Section, start: int, end: int, reason: str, signals: dict):
        excerpt = "\n".join(text.splitlines()[start - 1:end])
        candidates.append({
            "id": rule + "-" + digest(f"{section.title}\n{start}\n{end}\n{excerpt}")[:16],
            "rule": rule, "section": section.title, "line": start, "end_line": end,
            "reason": reason, "signals": signals, "excerpt": excerpt[:320],
        })

    for section in sections:
        prose = [b for b in section.blocks if b.kind in {"paragraph", "list"}]
        visuals = sum(b.kind == "visual" for b in section.blocks)
        tables = sum(b.kind == "table" for b in section.blocks)
        primary_code_blocks = [b for b in section.blocks if b.kind == "code"]
        measurement = {
            "section": section.title, "line": section.start, "end_line": section.end,
            "prose_chars": sum(visible_chars(b.text) for b in prose),
            "paragraphs": sum(b.kind == "paragraph" for b in prose),
            "code_lines": sum(len(b.text.splitlines()) for b in primary_code_blocks),
            "tables": tables, "visuals": visuals,
        }
        metrics.append(measurement)

        # A run is interrupted by a table, a visible process illustration or code.
        # Lists do not stand in for diagrams but do not inflate paragraph counts.
        runs, run = [], []
        for block in section.blocks:
            if block.kind in {"paragraph", "list"}:
                run.append(block)
            elif run:
                runs.append(run)
                run = []
        if run:
            runs.append(run)
        dense_runs = [r for r in runs
                      if sum(b.kind == "paragraph" for b in r) >= policy["prose_run_paragraphs"]
                      and sum(visible_chars(b.text) for b in r) >= policy["prose_run_chars"]]
        if dense_runs:
            largest = max(dense_runs, key=lambda r: sum(visible_chars(b.text) for b in r))
            add("RD101", section, largest[0].start, largest[-1].end,
                "连续解释段落较密；复核读者能否快速找到判断、依据与操作入口，考虑分组、精简或图示，不要求加图。",
                {"run_chars": sum(visible_chars(b.text) for b in largest),
                 "paragraphs": sum(b.kind == "paragraph" for b in largest)})

        for block in primary_code_blocks:
            nonempty = sum(bool(line.strip()) for line in block.text.splitlines())
            if nonempty >= policy["code_lines"]:
                add("RD102", section, block.start, block.end,
                    "较长代码或记录进入阅读路径；复核是否需要逐行阅读、是否有定位说明，或适合分步展示/配套查阅。",
                    {"language": block.language, "nonempty_code_lines": nonempty,
                     "section_prose_chars": measurement["prose_chars"]})

        # Semantic signals nominate reviews, not mandatory diagrams. Only local
        # section support is counted; a graphic elsewhere cannot waive the check.
        prose_text = "\n".join(b.text for b in prose)
        if not visuals and not tables:
            state_terms = [word for word in (
                "原文", "解析", "片段", "候选", "召回", "筛选", "组装", "上下文",
                "请求", "响应", "输入", "输出", "状态", "缓存", "进程", "阶段",
            ) if word in prose_text]
            change = re.search(r"丢失|漏掉|遗漏|截掉|截断|变成|转换|变化|重启|更新|先.{1,30}再", prose_text)
            if len(state_terms) >= 3 and change and len(prose) >= 3:
                add("RD103", section, section.start, section.end,
                    "多阶段状态/证据变化主要靠文字或记录表达；复核读者是否要在脑中重建前后差异，已有列表或代码也可充分解释。",
                    {"state_terms": state_terms, "change_signal": change[0]})
            topic = r"温度|概率|打分|分数|得分|耗时|延迟|准确率|内存|成本|比例|价格"
            relation = r"对比|比较|高于|低于|升到|降到|变化"
            comparison = re.search(
                rf"(?:{topic}).{{0,48}}(?:{relation})|(?:{relation}).{{0,48}}(?:{topic})",
                prose_text,
            )
            numeric_text = prose_text
            if comparison:
                numeric_text += "\n" + "\n".join(
                    b.text for b in section.blocks if b.kind == "code")
            numbers = sorted(set(re.findall(r"(?<![A-Za-z_])\d+(?:\.\d+)?%?", numeric_text)))
            if len(numbers) >= 2 and comparison:
                add("RD104", section, section.start, section.end,
                    "数值或得分比较主要靠文字/代码；复核读者能否直接看出差异，按需要考虑对照表、图示或保留演算。",
                    {"values": numbers[:16], "comparison_signal": comparison[0]})
    return {"detector": DETECTOR, "sensitivity": policy, "sections": metrics,
            "candidates": candidates, "opening": opening_analysis(sections, text)}


def document_report(path: Path, text: str, scanner, config: dict) -> dict:
    text = normalized_source(text)
    analysis = analyze(text, scanner, config)
    kind = config.get('document_kind', 'auto')
    if not isinstance(kind, str) or kind not in {'auto', 'tutorial', 'reference'}:
        raise ValueError('document_kind仅接受auto、tutorial或reference')
    prose = '\n'.join(line for _, line, role, _ in scanner(text.splitlines(), normalized=True) if role == 'text')
    lesson = (bool(re.match(r'^\d{2,3}[.、 _-]', path.stem)) or
              bool(re.search(r'本节|上一节|下一节|学习目标|跟学', prose)))
    support_name = path.stem.lower() in {'readme', 'index', '索引', '运行说明', '启动说明'}
    # Reference instructions still get all code/reading checks; only the three-part
    # pedagogical opening record is unnecessary when no teaching review is involved.
    if (kind == 'reference' or kind == 'auto' and support_name) and not lesson and not analysis['candidates']:
        analysis['opening']['required'] = False
        analysis['opening']['scope'] = 'reference'
    return {
        "path": str(path.resolve()), "source_sha256": digest(text),
        "analysis_sha256": digest(json.dumps(analysis, sort_keys=True, ensure_ascii=False)),
        **analysis,
    }


def report_template(documents: list[dict]) -> dict:
    # Copy analysis objects: emitting a template must never mutate live analysis.
    report = json.loads(json.dumps({"schema_version": SCHEMA_VERSION,
                                   "detector": DETECTOR, "documents": documents}))
    for document in report["documents"]:
        if document["opening"]["required"]:
            document["opening"]["review"] = opening_template()
        for candidate in document["candidates"]:
            candidate["review"] = {
                "status": "pending", "reader_task": "", "rationale": "",
                "evidence": {"line": 0, "quote": ""},
            }
    return report


def review_errors(document: dict, report: dict | None, text: str) -> list[str]:
    """Check review completeness/freshness, not whether its teaching judgment is true."""
    candidates = document["candidates"]
    if not candidates and not document['opening']['required']:
        return []
    if report is None:
        errors = ["RDG001 阅读负担候选尚未复核：" + "、".join(c["id"] for c in candidates)] if candidates else []
        if document["opening"]["required"]:
            errors.append("OPG001 开头尚未复核；无阅读负担候选也需提供当前版本的开头复核记录")
        return errors
    if (not isinstance(report, dict) or type(report.get("schema_version")) is not int
            or report.get("schema_version") != SCHEMA_VERSION):
        return ["RDG002 复核记录格式无效，请重新生成扫描报告"]
    if report.get("detector") != DETECTOR:
        return ["RDG003 检测器规则版本已变化，旧复核记录失效；请重新扫描"]
    documents = report.get("documents")
    if not isinstance(documents, list):
        return ["RDG002 复核记录 documents 必须为数组"]
    matching = [d for d in documents if isinstance(d, dict) and d.get("path") == document["path"]]
    if len(matching) != 1:
        return ["RDG002 当前文稿须有且仅有一份复核记录"]
    saved = matching[0]
    if (saved.get("source_sha256") != document["source_sha256"]
            or saved.get("analysis_sha256") != document["analysis_sha256"]):
        return ["RDG003 文稿、检测规则或灵敏度已变化，旧复核记录失效；请重新扫描"]
    records = saved.get("candidates")
    if not isinstance(records, list) or any(not isinstance(c, dict) for c in records):
        return ["RDG002 candidates 必须为候选对象数组"]
    identifiers = [c.get("id") for c in records]
    expected = [c["id"] for c in candidates]
    if len(identifiers) != len(set(str(i) for i in identifiers)) or set(str(i) for i in identifiers) != set(expected):
        return ["RDG002 候选记录有缺项、重复或未知项，不能删除候选来通过闸门"]
    by_id = {c["id"]: c for c in records}
    lines = normalized_source(text).splitlines()
    errors, reasons = opening_review_errors(document["opening"], saved, text), set()
    for candidate in candidates:
        ident = candidate["id"]
        review = by_id[ident].get("review")
        if not isinstance(review, dict) or review.get("status") != "retain":
            errors.append(f"RDG001 {ident} 未完成处理；pending/revise/defer 均不表示交付通过")
            continue
        values = [review.get(key) for key in ("reader_task", "rationale")]
        if any(generic_judgment(v) for v in values):
            errors.append(f"RDG002 {ident} 需填写具体阅读任务和保留依据，不能仅写已检查或无需配图")
            continue
        reason = reason_identity(review["rationale"])
        if reason in reasons:
            errors.append(f"RDG002 {ident} 复用了同一段保留理由，请逐项说明")
        reasons.add(reason)
        evidence = review.get("evidence")
        if not isinstance(evidence, dict):
            errors.append(f"RDG002 {ident} 缺少文内定位证据")
            continue
        line, quote = evidence.get("line"), evidence.get("quote")
        if (isinstance(line, bool) or not isinstance(line, int)
                or not candidate["line"] <= line <= candidate["end_line"] or line > len(lines)
                or not complete_evidence(quote, lines[line - 1])):
            errors.append(f"RDG002 {ident} 证据需引用候选范围内当前原文的完整语句或记录行，不能仅截取词语")
    return errors


def _norm_lang(language: str) -> str:
    head = language.strip().lower().split()[0] if language.strip() else ""
    return head


def _lang_family(language: str) -> str:
    norm = _norm_lang(language)
    return BURDEN_LANG_FAMILY.get(norm, norm)


def _nonempty_lines(block: Block) -> int:
    return sum(bool(line.strip()) for line in block.text.splitlines())


def _substantive_code_counter(text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or COMMENT_ONLY_LINE.match(stripped) or TRIVIAL_CODE_LINE.fullmatch(stripped):
            continue
        counts[stripped] += 1
    return counts


def _defined_symbols(text: str) -> set[str]:
    symbols: set[str] = set()
    for line in text.splitlines():
        match = DEF_SIGNATURE.match(line)
        if match:
            symbols.add(match.group(1))
    return symbols


def _nearby_source_paths(lines: list[str], start_line: int, window: int = 8) -> set[str]:
    low = max(1, start_line - window)
    paths: set[str] = set()
    for idx in range(low, start_line):
        for match in SOURCE_PATH_MENTION.finditer(lines[idx - 1]):
            paths.add(match.group(1).lower())
    return paths


def _parse_burden_ignores(lines: list[str]) -> tuple[dict[int, tuple[set[str], str, int]], list[tuple[str, int, str, str]], tuple[str, int] | None]:
    """Parse explicit burden-gate-ignore comments.

    Returns:
      - block_ignores: mapping target block start line -> (rules, reason, comment_line)
      - warnings: invalid ignore comment warnings
      - doc_rd201_ignore: (reason, comment_line) if RD201 is ignored at document level
    """
    block_ignores: dict[int, tuple[set[str], str, int]] = {}
    warnings: list[tuple[str, int, str, str]] = []
    doc_rd201_ignore: tuple[str, int] | None = None
    total = len(lines)
    for idx, line in enumerate(lines, 1):
        match = BURDEN_IGNORE_COMMENT.match(line)
        if not match:
            continue
        attrs = dict(BURDEN_IGNORE_ATTR.findall(match.group(1)))
        raw_rules = [item.strip().upper() for item in attrs.get("rules", "").split(",") if item.strip()]
        reason = attrs.get("reason", "").strip()
        if not raw_rules or any(r in {"ALL", "*"} or r not in BURDEN_HARD_RULES for r in raw_rules):
            warnings.append((
                "WARN", idx, "阅读负担闸门",
                "burden-gate-ignore 仅接受具体规则编号（RD201/RD202/RD203/RD204/RD205），不支持 ALL 或未知规则；该标记未生效",
            ))
            continue
        if not reason:
            warnings.append((
                "WARN", idx, "阅读负担闸门",
                "burden-gate-ignore 缺少非空 reason 说明；该标记未生效",
            ))
            continue
        rule_set = set(raw_rules)
        if "RD201" in rule_set and doc_rd201_ignore is None:
            doc_rd201_ignore = (reason, idx)
        # Find the immediately following fenced code block or HTML details/summary tag (skipping only blank lines).
        target_line = idx + 1
        while target_line <= total and not lines[target_line - 1].strip():
            target_line += 1
        if target_line <= total and (
            re.match(r"^\s*(?:`{3,}|~{3,})", lines[target_line - 1])
            or DETAILS_OPEN_TAG.search(lines[target_line - 1])
            or DETAILS_CLOSE_TAG.search(lines[target_line - 1])
            or SUMMARY_TAG.search(lines[target_line - 1])
        ):
            prev = block_ignores.get(target_line)
            if prev:
                block_ignores[target_line] = (prev[0] | rule_set, f"{prev[1]}；{reason}", idx)
            else:
                block_ignores[target_line] = (rule_set, reason, idx)
    return block_ignores, warnings, doc_rd201_ignore


@dataclass
class _DetailsFrame:
    open_line: int
    attrs: str
    section_title: str
    section_start: int
    parent_open_line: int = 0
    summary_count: int = 0
    summary_text: str = ""
    summary_line: int = 0
    summary_closed: bool = False
    in_summary: bool = False
    summary_chunks: list[str] = field(default_factory=list)
    extra_summary_lines: list[int] = field(default_factory=list)
    has_pre: bool = False
    nonempty_inner_lines: int = 0
    close_line: int = 0


def _compile_allow_glob(pattern: str) -> re.Pattern[str]:
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError("allow_details.paths 中的路径模式必须是非空字符串")
    pat = pattern.strip().replace("\\", "/")
    while pat.startswith("./"):
        pat = pat[2:]
    pat = pat.lstrip("/")
    if not pat or pat in {".", ".."} or ".." in PurePosixPath(pat).parts or "**" in pat or pat[0] in {"*", "?"}:
        raise ValueError(f"allow_details.paths 禁止空路径或全局/通配开头（含 **）：{pattern!r}")
    parts = ["^"]
    for ch in pat:
        if ch == "*":
            parts.append(r"[^/]*")
        elif ch == "?":
            parts.append(r"[^/]")
        else:
            parts.append(re.escape(ch))
    parts.append("$")
    flags = re.I if os.name == "nt" else 0
    return re.compile("".join(parts), flags)


def _compile_scoped_regex(pattern: str, field_name: str) -> re.Pattern[str]:
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError(f"{field_name} 中的匹配模式必须是非空字符串")
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"{field_name} 正则无效 {pattern!r}：{exc}") from exc
    probes = ("a", "通用小节", "点击查看", "代码清单")
    if rx.search("") is not None or all(rx.search(probe) is not None for probe in probes):
        raise ValueError(f"{field_name} 禁止宽泛全匹配模式：{pattern!r}")
    return rx


def _parse_allow_details(config: dict, policy: dict) -> list[dict]:
    raw = config.get("allow_details")
    if raw is None:
        return []
    if isinstance(raw, dict):
        items = [raw]
    elif isinstance(raw, list) and raw:
        items = raw
    else:
        raise ValueError("allow_details 必须是非空配置对象或配置对象数组")

    allowed_keys = {"paths", "sections", "summaries", "max_code_lines"}
    max_ceiling = max(1, min(ALLOW_DETAILS_MAX_CODE_CEILING, policy["code_lines"] - 1)) if policy["code_lines"] > 1 else 1
    parsed: list[dict] = []
    for entry in items:
        if not isinstance(entry, dict) or not entry:
            raise ValueError("allow_details 每项必须是非空配置对象")
        unknown = set(entry) - allowed_keys
        if unknown:
            raise ValueError("allow_details 不支持配置项：" + "、".join(sorted(unknown)))

        raw_paths = entry.get("paths")
        if not isinstance(raw_paths, list) or not raw_paths:
            raise ValueError("allow_details 必须包含非空 paths 路径数组")
        path_res = [_compile_allow_glob(p) for p in raw_paths]

        raw_sections = entry.get("sections", [])
        raw_summaries = entry.get("summaries", [])
        if not isinstance(raw_sections, list) or not isinstance(raw_summaries, list):
            raise ValueError("allow_details.sections 与 summaries 必须是字符串数组")
        if not raw_sections and not raw_summaries:
            raise ValueError("allow_details 必须至少指定非空 sections 或 summaries")
        section_res = [_compile_scoped_regex(s, "allow_details.sections") for s in raw_sections]
        summary_res = [_compile_scoped_regex(s, "allow_details.summaries") for s in raw_summaries]

        max_code = entry.get("max_code_lines", min(ALLOW_DETAILS_DEFAULT_MAX_CODE_LINES, max_ceiling))
        if isinstance(max_code, bool) or not isinstance(max_code, int) or max_code < 1 or max_code > max_ceiling:
            raise ValueError(
                f"allow_details.max_code_lines 必须为 1～{max_ceiling} 的整数（不得放开大段代码块）"
            )
        parsed.append({
            "paths": path_res,
            "sections": section_res,
            "summaries": summary_res,
            "max_code_lines": max_code,
        })
    return parsed


def _path_matches_allow_details(
    doc_path: Path | None,
    config_dir: Path | None,
    path_res: list[re.Pattern[str]],
) -> bool:
    if doc_path is None:
        return False
    if config_dir is not None:
        try:
            rel = doc_path.resolve().relative_to(config_dir.resolve()).as_posix()
        except (OSError, ValueError):
            return False
    elif not doc_path.is_absolute():
        rel = doc_path.as_posix().replace("\\", "/")
        while rel.startswith("./"):
            rel = rel[2:]
        if not rel or ".." in PurePosixPath(rel).parts:
            return False
    else:
        return False
    return any(rx.match(rel) is not None for rx in path_res)


def _clean_summary_text(raw: str) -> str:
    stripped = INLINE_HTML_TAG_RE.sub("", raw)
    stripped = stripped.replace("`", "")
    return re.sub(r"\s+", " ", stripped).strip()


def _replace_preserving_newlines(chunk: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in chunk)


def _mask_chunk_code_and_comments(joined: str, in_comment: bool) -> tuple[str, str, bool]:
    """Mask HTML comments and inline code spans preserving newlines and 1:1 char offsets.

    Returns (code_and_comment_masked, comment_only_masked, updated_in_comment).
    """
    masked_chars = list(joined)
    comment_only_chars = list(joined)
    pos = 0
    length = len(joined)
    while pos < length:
        if in_comment:
            end = joined.find("-->", pos)
            stop = length if end < 0 else end + 3
            replacement = _replace_preserving_newlines(joined[pos:stop])
            masked_chars[pos:stop] = list(replacement)
            comment_only_chars[pos:stop] = list(replacement)
            pos = stop
            in_comment = end < 0
            continue
        if joined[pos] == "`" and not escaped_at(joined, pos):
            opening_end = pos
            while opening_end < length and joined[opening_end] == "`":
                opening_end += 1
            width = opening_end - pos
            closing = next((m for m in re.finditer(r"`+", joined[opening_end:]) if len(m[0]) == width), None)
            if closing:
                span_end = opening_end + closing.end()
                masked_chars[pos:span_end] = list(_replace_preserving_newlines(joined[pos:span_end]))
                pos = span_end
            else:
                pos = opening_end
            continue
        if joined.startswith("<!--", pos):
            end = joined.find("-->", pos + 4)
            stop = length if end < 0 else end + 3
            replacement = _replace_preserving_newlines(joined[pos:stop])
            masked_chars[pos:stop] = list(replacement)
            comment_only_chars[pos:stop] = list(replacement)
            pos = stop
            in_comment = end < 0
            continue
        pos += 1
    return "".join(masked_chars), "".join(comment_only_chars), in_comment


def _scan_details_blocks(
    lines: list[str],
    scanner,
) -> tuple[list[_DetailsFrame], list[tuple[int, str]]]:
    """Scan paired and orphan <details>/<summary> tags with nesting stack."""
    frontmatter_end = 0
    if lines and lines[0].strip() == "---":
        for idx, raw_line in enumerate(lines[1:], 2):
            if raw_line.strip() in {"---", "..."}:
                frontmatter_end = idx
                break

    segments: list[tuple[str, list[tuple[int, str, tuple]]]] = []
    para_buf: list[tuple[int, str, tuple]] = []

    def flush_para() -> None:
        if para_buf:
            segments.append(("para", list(para_buf)))
            para_buf.clear()

    prev_ctx: tuple | None = None
    for number, line, kind, context in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind == "comment":
            flush_para()
            segments.append(("comment", [(number, line, ())]))
            prev_ctx = None
            continue
        if kind != "text":
            flush_para()
            segments.append(("other", [(number, line, (kind,))]))
            prev_ctx = None
            continue
        if not line.strip():
            flush_para()
            prev_ctx = None
            continue
        is_quote = any(item[0] == "quote" for item in context)
        is_list = any(item[0] == "list" for item in context)
        if not is_quote and not is_list and HEADING.match(line):
            flush_para()
            segments.append(("para", [(number, line, context)]))
            flush_para()
            prev_ctx = None
            continue
        if prev_ctx is not None and context != prev_ctx:
            flush_para()
        para_buf.append((number, line, context))
        prev_ctx = context
    flush_para()

    stack: list[_DetailsFrame] = []
    completed: list[_DetailsFrame] = []
    orphan_errors: list[tuple[int, str]] = []
    pre_lines: set[int] = set()
    in_comment = False
    section_title = "开头"
    section_start = 1

    def process_text_line(number: int, clean_line: str, masked: str, context: tuple) -> None:
        nonlocal section_title, section_start
        is_quote = any(item[0] == "quote" for item in context)
        is_list = any(item[0] == "list" for item in context)
        heading = HEADING.match(clean_line)
        if heading and not is_quote and not is_list:
            section_title = _clean_summary_text(heading[2])
            section_start = number

        if PRE_TAG_RE.search(masked):
            pre_lines.add(number)

        tokens = list(DETAILS_TOKEN_RE.finditer(masked))
        if stack and masked.strip() and not tokens:
            for frame in stack:
                if not frame.in_summary:
                    frame.nonempty_inner_lines += 1

        if stack and stack[-1].in_summary and not tokens:
            stack[-1].summary_chunks.append(clean_line)
            return

        cursor = 0
        orphan_summary_opened_on_line = False
        for tok in tokens:
            is_close = bool(tok.group(1))
            tag_name = tok.group(2).lower()
            attrs = (tok.group(3) or "").strip()

            if stack and stack[-1].in_summary and not (is_close and tag_name == "summary"):
                stack[-1].summary_chunks.append(clean_line[cursor:tok.start()])

            if tag_name == "details" and not is_close:
                stack.append(_DetailsFrame(
                    open_line=number,
                    attrs=attrs,
                    section_title=section_title,
                    section_start=section_start,
                    parent_open_line=stack[-1].open_line if stack else 0,
                ))
            elif tag_name == "details" and is_close:
                if not stack:
                    orphan_errors.append((
                        number,
                        "RD205 正文出现未允许的 </details> 折叠标签；请移除折叠标签，改用局部增量代码或配套源码对照",
                    ))
                else:
                    frame = stack.pop()
                    frame.close_line = number
                    completed.append(frame)
            elif tag_name == "summary" and not is_close:
                if not stack:
                    orphan_summary_opened_on_line = True
                    orphan_errors.append((
                        number,
                        "RD205 禁止在正文使用 <summary> 折叠标签；请移除折叠标签，改用局部增量代码或配套源码对照",
                    ))
                else:
                    frame = stack[-1]
                    frame.summary_count += 1
                    if frame.summary_count == 1:
                        frame.summary_line = number
                        frame.in_summary = True
                        frame.summary_chunks = []
                    else:
                        if number not in frame.extra_summary_lines:
                            frame.extra_summary_lines.append(number)
            elif tag_name == "summary" and is_close:
                if not stack:
                    if not orphan_summary_opened_on_line:
                        orphan_errors.append((
                            number,
                            "RD205 禁止在正文使用 </summary> 折叠标签；请移除折叠标签，改用局部增量代码或配套源码对照",
                        ))
                else:
                    frame = stack[-1]
                    if frame.in_summary:
                        frame.summary_chunks.append(clean_line[cursor:tok.start()])
                        frame.summary_text = _clean_summary_text(" ".join(frame.summary_chunks))
                        frame.summary_closed = True
                        frame.in_summary = False
                    elif number not in frame.extra_summary_lines:
                        frame.extra_summary_lines.append(number)
            cursor = tok.end()

        if stack and stack[-1].in_summary and cursor < len(clean_line):
            stack[-1].summary_chunks.append(clean_line[cursor:])

    for seg_kind, entries in segments:
        if seg_kind == "other":
            _, line, meta = entries[0]
            if stack and meta[0] in {"body", "code"} and line.strip():
                for frame in stack:
                    frame.nonempty_inner_lines += 1
            continue
        if seg_kind == "comment":
            number, line, _ = entries[0]
            masked, clean_line, in_comment = _mask_chunk_code_and_comments(line, in_comment or line.lstrip().startswith("<!--"))
            if clean_line.strip():
                process_text_line(number, clean_line, masked, ())
            continue
        joined = "\n".join(item[1] for item in entries)
        masked_joined, clean_joined, in_comment = _mask_chunk_code_and_comments(joined, in_comment)
        for (number, _, context), clean_line, masked_line in zip(
            entries, clean_joined.split("\n"), masked_joined.split("\n"),
        ):
            process_text_line(number, clean_line, masked_line, context)

    for frame in completed:
        if any(frame.open_line <= ln <= frame.close_line for ln in pre_lines):
            frame.has_pre = True

    for unclosed in stack:
        orphan_errors.append((
            unclosed.open_line,
            "RD205 正文出现未闭合的 <details> 折叠标签（带敲与目标站点下会裸露标签且影响阅读）；"
            "请移除折叠标签，改用带锚点的局部增量代码或关键字段节选",
        ))
    return completed, orphan_errors


def _details_inner_code_stats(
    frame: _DetailsFrame,
    primary_blocks: list[tuple[Section, Block, int]],
) -> tuple[int, int]:
    max_single = 0
    total_code = 0
    for _, block, nonempty in primary_blocks:
        if block.start >= frame.open_line and block.end <= frame.close_line:
            if nonempty > max_single:
                max_single = nonempty
            total_code += nonempty
    return max_single, total_code


def _is_structurally_clean_details(frame: _DetailsFrame) -> bool:
    if frame.attrs and not CLEAN_DETAILS_ATTR_RE.fullmatch(frame.attrs):
        return False
    if frame.summary_count != 1 or not frame.summary_closed or not frame.summary_text or frame.extra_summary_lines:
        return False
    if frame.summary_line not in {frame.open_line, frame.open_line + 1}:
        return False
    if frame.has_pre or frame.nonempty_inner_lines > DETAILS_MAX_INNER_NONEMPTY_LINES:
        return False
    if BANNED_DETAILS_SUMMARY_RE.search(frame.summary_text):
        return False
    return True


def check_burden_gates(
    text: str,
    scanner,
    config: dict | None = None,
    *,
    doc_path: Path | None = None,
    config_dir: Path | None = None,
) -> list[tuple[str, int, str, str]]:
    """Enforce hard anti-bloat reading-burden gates (RD201-RD205).

    RD205 bans raw <details>/<summary> collapsible HTML tags in prose, except
    structurally clean OS platform switcher tab groups and explicitly scoped
    non-code-wall allow_details entries in .formal-docs.json.
    """
    text = normalized_source(text)
    cfg = config or {}
    policy = sensitivity(cfg)
    allow_details_rules = _parse_allow_details(cfg, policy)
    lines = text.splitlines()
    sections = sections_from(text, scanner)
    block_ignores, findings, doc_rd201_ignore = _parse_burden_ignores(lines)

    primary_blocks: list[tuple[Section, Block, int]] = []
    for section in sections:
        for block in section.blocks:
            if block.kind != "code":
                continue
            nonempty = _nonempty_lines(block)
            if nonempty > 0:
                primary_blocks.append((section, block, nonempty))

    def record_or_ignore(rule: str, line: int, detail: str, *, allow_doc_ignore: bool = False):
        ignored = block_ignores.get(line)
        if ignored and rule in ignored[0]:
            findings.append(("INFO", line, "阅读负担闸门", f"{rule} 已按显式例外豁免：{ignored[1]}"))
            return
        if allow_doc_ignore and rule == "RD201" and doc_rd201_ignore is not None:
            findings.append(("INFO", line, "阅读负担闸门", f"RD201 已按显式例外豁免：{doc_rd201_ignore[0]}"))
            return
        findings.append(("ERROR", line, "阅读负担闸门", detail))

    # RD205: ban raw <details>/<summary> HTML tags outside fences, comments and inline code
    completed_details, orphan_details_errors = _scan_details_blocks(lines, scanner)
    for err_line, err_detail in orphan_details_errors:
        record_or_ignore("RD205", err_line, err_detail)

    frame_stats = [
        (frame, _is_structurally_clean_details(frame), *_details_inner_code_stats(frame, primary_blocks))
        for frame in completed_details
    ]
    os_tab_counts_by_section: Counter[tuple[int, str]] = Counter()
    for frame, clean, max_single_code, total_inner_code in frame_stats:
        if (
            frame.parent_open_line == 0
            and clean
            and OS_TAB_SUMMARY_RE.fullmatch(frame.summary_text)
            and max_single_code < OS_TAB_MAX_SINGLE_CODE_LINES
            and total_inner_code <= OS_TAB_MAX_TOTAL_CODE_LINES
        ):
            os_tab_counts_by_section[(frame.section_start, frame.section_title)] += 1

    matching_allow_rules = [
        rule for rule in allow_details_rules
        if _path_matches_allow_details(doc_path, config_dir, rule["paths"])
    ]

    for frame, clean, max_single_code, total_inner_code in frame_stats:
        ignored = block_ignores.get(frame.open_line)
        if ignored and "RD205" in ignored[0]:
            findings.append(("INFO", frame.open_line, "阅读负担闸门", f"RD205 已按显式例外豁免：{ignored[1]}"))
            continue

        exempt_os_tab = (
            frame.parent_open_line == 0
            and clean
            and OS_TAB_SUMMARY_RE.fullmatch(frame.summary_text) is not None
            and os_tab_counts_by_section[(frame.section_start, frame.section_title)] >= 2
            and max_single_code < OS_TAB_MAX_SINGLE_CODE_LINES
            and total_inner_code <= OS_TAB_MAX_TOTAL_CODE_LINES
        )

        exempt_configured = False
        if clean and not exempt_os_tab and matching_allow_rules:
            for rule in matching_allow_rules:
                sec_ok = not rule["sections"] or any(rx.search(frame.section_title) for rx in rule["sections"])
                sum_ok = not rule["summaries"] or any(rx.search(frame.summary_text) for rx in rule["summaries"])
                if not (sec_ok and sum_ok):
                    continue
                max_single_limit = rule["max_code_lines"]
                max_total_limit = 0 if max_single_limit <= 1 else min(25, (max_single_limit - 1) * 2)
                if max_single_code < max_single_limit and total_inner_code <= max_total_limit:
                    exempt_configured = True
                    break

        if exempt_os_tab or exempt_configured:
            continue

        record_or_ignore(
            "RD205", frame.open_line,
            "RD205 禁止在正文使用 <details>/<summary> 折叠标签（带敲与目标站点下会裸露标签且影响阅读）；"
            "请改用带锚点的局部增量代码或关键字段节选，完整对照指向配套源码或 Release",
        )
        for extra_line in frame.extra_summary_lines:
            record_or_ignore(
                "RD205", extra_line,
                "RD205 禁止在单个 <details> 内使用多个 <summary> 折叠标签；请移除折叠标签，改用局部增量代码或配套源码对照",
            )

    # RD202 (giant data/output wall) & RD203 (giant inline shell script) & RD204 (repeated full-file paste)
    seen_source_blocks: list[tuple[Block, str, Counter[str], set[str], set[str]]] = []
    for _, block, nonempty in primary_blocks:
        lang = _norm_lang(block.language)
        if lang in BURDEN_DATA_LANGUAGES and nonempty >= BURDEN_MAX_DATA_LINES:
            record_or_ignore(
                "RD202", block.start,
                f"RD202 主阅读流单个 {lang} 数据/输出块达 {nonempty} 行（上限 {BURDEN_MAX_DATA_LINES - 1} 行）；"
                "改为展示 10～25 行关键字段节选或紧凑结构并说明核对重点，完整数据指向仓库配套文件",
            )
        elif lang in BURDEN_SHELL_LANGUAGES and nonempty >= BURDEN_MAX_SHELL_LINES:
            record_or_ignore(
                "RD203", block.start,
                f"RD203 主阅读流单个 {lang} 终端命令块达 {nonempty} 行（上限 {BURDEN_MAX_SHELL_LINES - 1} 行）；"
                "精简内联脚本或拆成短命令/独立脚本文件，避免整屏命令墙",
            )
        elif lang not in BURDEN_NON_SOURCE_LANGUAGES and nonempty >= BURDEN_REPEAT_MIN_LINES:
            family = _lang_family(lang)
            counter = _substantive_code_counter(block.text)
            symbols = _defined_symbols(block.text)
            paths = _nearby_source_paths(lines, block.start)
            matched_prev: tuple[Block, float, bool] | None = None
            curr_total = sum(counter.values())
            for prev_block, prev_family, prev_counter, prev_symbols, prev_paths in seen_source_blocks:
                if prev_family != family:
                    continue
                denom = min(sum(prev_counter.values()), curr_total)
                if denom < 10:
                    continue
                shared = sum((prev_counter & counter).values())
                ratio = shared / denom
                same_path = bool(paths and prev_paths and (paths & prev_paths))
                shared_sym = bool(symbols and prev_symbols and (symbols & prev_symbols))
                if (shared >= 15 and ratio >= 0.55) or (same_path and shared_sym and shared >= 10 and ratio >= 0.35):
                    matched_prev = (prev_block, ratio, same_path)
                    break
            if matched_prev is not None:
                prev_block, ratio, same_path = matched_prev
                same_hint = "指向同一源码文件且" if same_path else ""
                record_or_ignore(
                    "RD204", block.start,
                    f"RD204 主阅读流重复展示完整源码（{same_hint}与 L{prev_block.start} 代码块重合约 {round(ratio * 100)}%）；"
                    "后续演进请改用带前后上下文锚点的局部增量代码块，完整文件对照指向配套源码或 Release",
                )
            seen_source_blocks.append((block, family, counter, symbols, paths))

    # RD201: aggregate primary long-code-wall budget across the entire document
    long_blocks = [(b, ne) for _, b, ne in primary_blocks if ne >= policy["code_lines"]]
    total_primary_lines = sum(ne for _, _, ne in primary_blocks)
    if len(long_blocks) > BURDEN_MAX_LONG_BLOCKS or total_primary_lines > BURDEN_MAX_PRIMARY_CODE_LINES:
        reasons = []
        trigger_line = primary_blocks[-1][1].start if primary_blocks else 1
        if len(long_blocks) > BURDEN_MAX_LONG_BLOCKS:
            reasons.append(f"主阅读流长代码块（>={policy['code_lines']} 行）达 {len(long_blocks)} 个（上限 {BURDEN_MAX_LONG_BLOCKS} 个）")
            trigger_line = long_blocks[BURDEN_MAX_LONG_BLOCKS][0].start
        if total_primary_lines > BURDEN_MAX_PRIMARY_CODE_LINES:
            reasons.append(f"主阅读流非空代码/记录累计 {total_primary_lines} 行（上限 {BURDEN_MAX_PRIMARY_CODE_LINES} 行）")
            running = 0
            for _, b, ne in primary_blocks:
                running += ne
                if running > BURDEN_MAX_PRIMARY_CODE_LINES:
                    trigger_line = min(trigger_line, b.start) if len(long_blocks) > BURDEN_MAX_LONG_BLOCKS else b.start
                    break
        record_or_ignore(
            "RD201", trigger_line,
            "RD201 " + "，且".join(reasons) + "；请精简冗余代码/示例，改用局部增量代码或关键字段节选（完整对照指向配套文件或 Release），或拆分课节",
            allow_doc_ignore=True,
        )

    return findings


LINK_REF_DEF_LINE = re.compile(r"^\s*\[[^\]\n]+\]:\s*\S+.*$")
THEMATIC_BREAK_LINE = re.compile(r"^\s*(?:(?:\* *){3,}|(?:- *){3,}|(?:_ *){3,})\s*$")
SETEXT_UNDERLINE_LINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
INLINE_LINK_RE = re.compile(
    r"\[([^\]]+)\]\(\s*(?:<[^<>\n]*>|(?:\\.|[^\\()\s]|\((?:\\.|[^\\()\s])*\))*)"
    r'''(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'))?\s*\)'''
)
REF_LINK_RE = re.compile(r"\[([^\]\n]+)\]\[[^\]\n]*\]")
_URL_STOP = r"\s<>()（）\[\]{}\"'“”‘’「」『』【】《》〈〉，。！？；：、…—·"
BARE_URL_RE = re.compile(
    rf"<https?://[^\s>]+>|https?://[^{_URL_STOP}]*(?:\([^{_URL_STOP}]*\)[^{_URL_STOP}]*)*"
)
PROSE_HTML_TAG_RE = re.compile(r"<[A-Za-z/!][^>\n]*>")
ANY_TABLE_DIVIDER = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
_PROSE_EMPHASIS_RE = re.compile(r"\*{1,2}|_{2}|~{2}|(?<!\w)_|_(?!\w)|`|[#|]")
_CODE_PAREN_TRANS = str.maketrans("()（）", "____")


def _table_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not escaped_at(stripped, len(stripped) - 1):
        stripped = stripped[:-1]
    return re.split(r"(?<!\\)\|", stripped)


def _split_tables_in_pending(pending: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Split a contiguous text block into ordinary prose segments, stripping embedded GFM tables."""
    segments: list[tuple[int, str]] = []
    prose_buf: list[tuple[int, str]] = []
    idx = 0
    total = len(pending)
    while idx < total:
        if idx + 1 < total:
            header_line = pending[idx][1]
            divider_line = pending[idx + 1][1]
            if (
                "|" in header_line
                and "|" in divider_line
                and ANY_TABLE_DIVIDER.fullmatch(divider_line)
                and len(_table_cells(header_line)) == len(_table_cells(divider_line))
            ):
                if prose_buf:
                    segments.append((prose_buf[0][0], "\n".join(text for _, text in prose_buf)))
                    prose_buf = []
                idx += 2
                while idx < total and "|" in pending[idx][1]:
                    idx += 1
                continue
        prose_buf.append(pending[idx])
        idx += 1
    if prose_buf:
        segments.append((prose_buf[0][0], "\n".join(text for _, text in prose_buf)))
    return segments


def _readability_paragraphs(text: str, scanner) -> list[tuple[int, str, bool]]:
    """Collect prose paragraphs from ordinary text, list items, and blockquotes.

    Returns (start_line, block_text, in_container), where in_container is True for
    list/blockquote paragraphs and False for top-level ordinary prose.
    """
    lines = text.splitlines()
    frontmatter_end = 0
    if lines and lines[0].strip() == "---":
        for idx, raw_line in enumerate(lines[1:], 2):
            if raw_line.strip() in {"---", "..."}:
                frontmatter_end = idx
                break

    paragraphs: list[tuple[int, str, bool]] = []
    pending: list[tuple[int, str]] = []
    pending_context: tuple | None = None

    def flush():
        nonlocal pending_context
        if not pending:
            pending_context = None
            return
        is_container = bool(pending_context)
        for start_line, block_text in _split_tables_in_pending(pending):
            paragraphs.append((start_line, block_text, is_container))
        pending.clear()
        pending_context = None

    for number, raw, kind, context in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind in {"open", "body", "close", "unclosed", "code", "comment"}:
            flush()
            continue
        if not raw.strip():
            flush()
            continue
        if HEADING.match(raw) or LINK_REF_DEF_LINE.fullmatch(raw):
            flush()
            continue
        if SETEXT_UNDERLINE_LINE.fullmatch(raw):
            if pending and context == pending_context:
                pending.clear()
                pending_context = None
            else:
                flush()
            continue
        if THEMATIC_BREAK_LINE.fullmatch(raw):
            flush()
            continue
        if image_spans(raw) and not without_images(raw).strip():
            flush()
            continue
        if pending:
            # Keep GFM lazy continuation lines (context == ()) attached to an open list/quote paragraph.
            if context and context != pending_context:
                flush()
                pending_context = context
            elif not context and pending_context == ():
                pass
        else:
            pending_context = context
        pending.append((number, raw))
    flush()
    return paragraphs


_SENTENCE_SPLIT_RE = re.compile(r"[。！？；]+|[!?]+(?=\s|$)")
_LEADING_CLOSE_PUNCT_RE = re.compile(r'^[”」』）》】"\'\s]+')
_LIST_ITEM_PREFIX_RE = re.compile(r"^(\s*(?:>\s*)*)(?:([-*+])|(\d+[.)]))\s+")


def _clean_paragraph_for_readability(block_text: str, *, mask_code_sentences: bool = False) -> tuple[int, str, int]:
    """Strip non-prose syntax from a paragraph, returning (visible_chars, paren_text, code_span_count)."""
    cleaned = block_text
    for match in reversed(image_spans(cleaned)):
        nl = "\n" * match.group(0).count("\n")
        cleaned = cleaned[:match.start()] + nl + cleaned[match.end():]
    ranges = _inline_code_ranges(cleaned)
    code_tokens = [cleaned[inner_start:inner_end] for _, inner_start, inner_end, _ in ranges]

    sentinel = "@@FDCODE"
    while sentinel in cleaned:
        sentinel += "_"
    parts: list[str] = []
    cursor = 0
    for idx, (span_start, _, _, span_end) in enumerate(ranges):
        parts.append(cleaned[cursor:span_start])
        parts.append(f"{sentinel}{idx}@@")
        cursor = span_end
    parts.append(cleaned[cursor:])
    tokenized = "".join(parts)

    tokenized = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), tokenized, flags=re.S)
    tokenized = INLINE_LINK_RE.sub(
        lambda m: m.group(1) + "\n" * (m.group(0).count("\n") - m.group(1).count("\n")),
        tokenized,
    )
    tokenized = REF_LINK_RE.sub(r"\1", tokenized)
    tokenized = BARE_URL_RE.sub(lambda m: "\n" * m.group(0).count("\n"), tokenized)
    tokenized = PROSE_HTML_TAG_RE.sub(lambda m: "\n" * m.group(0).count("\n"), tokenized)

    token_re = re.compile(re.escape(sentinel) + r"(\d+)@@")
    visible_count = 0
    surviving_code_spans = 0
    paren_parts: list[str] = []
    pos = 0
    for match in token_re.finditer(tokenized):
        prose_seg = _PROSE_EMPHASIS_RE.sub("", tokenized[pos:match.start()])
        visible_count += len(re.sub(r"\s+", "", prose_seg))
        paren_parts.append(prose_seg)
        code_inner = code_tokens[int(match.group(1))]
        code_non_ws = len(re.sub(r"\s+", "", code_inner))
        visible_count += code_non_ws
        if mask_code_sentences:
            # Cap each inline code span's sentence-length weight and strip punctuation so
            # backtick file-path lists do not false-trigger RD305 while preserving newlines.
            capped = "X" * min(code_non_ws, PROSE_SENTENCE_CODE_CAP)
            paren_parts.append(capped + "\n" * code_inner.count("\n"))
        else:
            paren_parts.append(code_inner.translate(_CODE_PAREN_TRANS))
        surviving_code_spans += 1
        pos = match.end()
    tail_seg = _PROSE_EMPHASIS_RE.sub("", tokenized[pos:])
    visible_count += len(re.sub(r"\s+", "", tail_seg))
    paren_parts.append(tail_seg)
    return visible_count, "".join(paren_parts), surviving_code_spans


def _overlong_parens(paren_text: str) -> list[tuple[int, int]]:
    """Return (offset, non_ws_char_count) for outermost closed parentheses meeting threshold."""
    pairs = {"（": "）", "(": ")"}
    closing_to_open = {"）": "（", ")": "("}
    stack: list[tuple[str, int]] = []
    hits: list[tuple[int, int]] = []
    for idx, ch in enumerate(paren_text):
        if ch in pairs:
            stack.append((ch, idx))
        elif ch in closing_to_open and stack and stack[-1][0] == closing_to_open[ch]:
            _, open_idx = stack.pop()
            if not stack:
                inner = paren_text[open_idx + 1:idx]
                count = len(re.sub(r"\s+", "", inner))
                if count >= PROSE_PAREN_CHARS:
                    hits.append((open_idx, count))
    return hits


GFM_SHORT_TABLE_DIVIDER = re.compile(r"^(?=.*\|)\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_YAML_FRONTMATTER_LINE = re.compile(r"^[A-Za-z0-9_.-]+\s*:")


def _yaml_frontmatter_end(lines: list[str]) -> int:
    """Return closing line number of a real YAML frontmatter block, or 0 if absent."""
    if len(lines) < 3 or lines[0] != "---":
        return 0
    if not _YAML_FRONTMATTER_LINE.match(lines[1]):
        return 0
    for idx, raw_line in enumerate(lines[1:], 2):
        if raw_line in {"---", "..."}:
            return idx
    return 0


def _extract_tables_from_group(group: list[tuple[int, str]]) -> list[tuple[int, int, str]]:
    """Extract (table_start_line, row_line, row_text) from GFM tables inside one contiguous text group."""
    rows: list[tuple[int, int, str]] = []
    idx = 0
    total = len(group)
    while idx < total:
        if idx + 1 < total:
            header_line = group[idx][1]
            divider_line = group[idx + 1][1]
            if (
                "|" in header_line
                and (ANY_TABLE_DIVIDER.fullmatch(divider_line) or GFM_SHORT_TABLE_DIVIDER.fullmatch(divider_line))
                and len(_table_cells(header_line)) == len(_table_cells(divider_line))
            ):
                table_start = group[idx][0]
                rows.append((table_start, group[idx][0], group[idx][1]))
                idx += 2
                while idx < total and "|" in group[idx][1]:
                    rows.append((table_start, group[idx][0], group[idx][1]))
                    idx += 1
                continue
        idx += 1
    return rows


def _markdown_table_rows(text: str, scanner) -> list[tuple[int, int, str]]:
    """Collect (table_start_line, row_line, row_text) for GFM table rows outside frontmatter, fences, and comments."""
    lines = text.splitlines()
    frontmatter_end = _yaml_frontmatter_end(lines)

    rows: list[tuple[int, int, str]] = []
    group: list[tuple[int, str]] = []
    group_context = None

    def flush() -> None:
        if not group:
            return
        rows.extend(_extract_tables_from_group(group))
        group.clear()

    for number, raw, kind, context in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind != "text":
            flush()
            continue
        if context != group_context:
            flush()
            group_context = context
        if (
            not raw.strip()
            or HEADING.match(raw)
            or THEMATIC_BREAK_LINE.fullmatch(raw)
            or SETEXT_UNDERLINE_LINE.fullmatch(raw)
        ):
            flush()
            continue
        group.append((number, raw))
    flush()
    return rows


def _overlong_sentences(prose_text: str) -> list[tuple[int, int]]:
    """Return (offset, non_ws_char_count) for single sentences meeting PROSE_SENTENCE_CHARS."""
    hits: list[tuple[int, int]] = []
    pos = 0
    for match in _SENTENCE_SPLIT_RE.finditer(prose_text):
        seg = _LEADING_CLOSE_PUNCT_RE.sub("", prose_text[pos:match.start()])
        chars = len(re.sub(r"\s+", "", seg))
        if chars >= PROSE_SENTENCE_CHARS:
            hits.append((pos, chars))
        pos = match.end()
    tail = _LEADING_CLOSE_PUNCT_RE.sub("", prose_text[pos:])
    tail_chars = len(re.sub(r"\s+", "", tail))
    if tail_chars >= PROSE_SENTENCE_CHARS:
        hits.append((pos, tail_chars))
    return hits


def _contiguous_list_walls(text: str, scanner) -> list[tuple[int, int, int]]:
    """Collect (start_line, item_count, clean_visible_chars) for contiguous same-kind lists (including loose lists)."""
    lines = text.splitlines()
    frontmatter_end = _yaml_frontmatter_end(lines)
    groups: list[tuple[int, int, int]] = []
    start_line = 0
    item_count = 0
    item_lines: list[str] = []
    active_key: tuple[tuple, str] | None = None

    def flush():
        nonlocal start_line, item_count, item_lines, active_key
        if item_count and item_lines:
            clean_chars, _, _ = _clean_paragraph_for_readability("\n".join(item_lines))
            groups.append((start_line, item_count, clean_chars))
        start_line = 0
        item_count = 0
        item_lines = []
        active_key = None

    for number, raw, kind, context in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind != "text":
            flush()
            continue
        if not raw.strip():
            # Allow blank lines inside loose lists without breaking the current list group.
            continue
        orig = lines[number - 1]
        in_list = any(item[0] == "list" for item in context)
        if not in_list:
            flush()
            continue
        quote_ctx = tuple(item for item in context if item[0] == "quote")
        m = _LIST_ITEM_PREFIX_RE.match(orig)
        if m:
            list_family = "ul" if m.group(2) is not None else "ol"
            key = (quote_ctx, list_family)
            if active_key is not None and key != active_key:
                flush()
            if active_key is None:
                start_line = number
                active_key = key
            item_count += 1
        elif active_key is None:
            continue
        item_lines.append(raw)
    flush()
    return groups


_FILE_PATH_EXT_RE = re.compile(
    r"(?<![A-Za-z0-9_./:-])"
    r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\."
    r"(?:py|js|jsx|ts|tsx|vue|java|go|rs|sql|html|css|scss|md|json|yaml|yml|toml|ini|env|sh|ps1|bat|txt|xml|csv|svg|png|webp|jpg|jpeg|pdf|conf|cfg|lock)"
    r"(?![A-Za-z0-9_.-])",
    re.I,
)
_FILE_PATH_MULTI_SLASH_RE = re.compile(
    r"(?<![A-Za-z0-9_./:-])"
    r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+){2,}"
    r"(?![A-Za-z0-9_.-])"
)
_PURE_NUMERIC_DATE_RE = re.compile(r"^\d{2,4}/\d{1,2}/\d{1,4}$")


def _extract_file_paths(block_text: str) -> list[str]:
    """Extract real slash-delimited file paths from a prose block (excluding URLs, dates, and A/B word pairs)."""
    cleaned = block_text
    for match in reversed(image_spans(cleaned)):
        cleaned = cleaned[:match.start()] + " " + cleaned[match.end():]
    cleaned = re.sub(r"<!--.*?-->", " ", cleaned, flags=re.S)
    cleaned = INLINE_LINK_RE.sub(r"\1", cleaned)
    cleaned = REF_LINK_RE.sub(r"\1", cleaned)
    cleaned = BARE_URL_RE.sub(" ", cleaned)
    cleaned = re.sub(r"(?:ftp|mailto|data|file)://\S+", " ", cleaned, flags=re.I)

    hits: list[tuple[int, int, str]] = []
    for m in _FILE_PATH_EXT_RE.finditer(cleaned):
        hits.append((m.start(), m.end(), m.group(0)))
    for m in _FILE_PATH_MULTI_SLASH_RE.finditer(cleaned):
        token = m.group(0)
        if _PURE_NUMERIC_DATE_RE.fullmatch(token):
            continue
        if not any(ch.isalpha() for ch in token):
            continue
        if any(s <= m.start() and m.end() <= e for s, e, _ in hits):
            continue
        hits.append((m.start(), m.end(), token))
    hits.sort(key=lambda item: item[0])
    return [tok for _, _, tok in hits]


def _visual_width(s: str) -> float:
    """Estimate visual width: ASCII non-whitespace ~0.55 of CJK full-width char."""
    width = 0.0
    for ch in s:
        if ch.isspace():
            continue
        width += 0.55 if ord(ch) < 128 else 1.0
    return width


def _inline_code_capsule_metrics(block_text: str) -> tuple[int, int, float]:
    """Return (code_span_count, raw_code_chars, code_visual_ratio) for an ordinary prose block."""
    cleaned = block_text
    for match in reversed(image_spans(cleaned)):
        cleaned = cleaned[:match.start()] + "\n" * match.group(0).count("\n") + cleaned[match.end():]
    ranges = _inline_code_ranges(cleaned)
    code_tokens = [cleaned[inner_start:inner_end] for _, inner_start, inner_end, _ in ranges]

    sentinel = "@@FDCAP"
    while sentinel in cleaned:
        sentinel += "_"
    parts: list[str] = []
    cursor = 0
    for idx, (span_start, _, _, span_end) in enumerate(ranges):
        parts.append(cleaned[cursor:span_start])
        parts.append(f"{sentinel}{idx}@@")
        cursor = span_end
    parts.append(cleaned[cursor:])
    tokenized = "".join(parts)

    tokenized = re.sub(r"<!--.*?-->", " ", tokenized, flags=re.S)
    tokenized = INLINE_LINK_RE.sub(r"\1", tokenized)
    tokenized = REF_LINK_RE.sub(r"\1", tokenized)
    tokenized = BARE_URL_RE.sub(" ", tokenized)
    tokenized = PROSE_HTML_TAG_RE.sub(" ", tokenized)

    token_re = re.compile(re.escape(sentinel) + r"(\d+)@@")
    prose_width = 0.0
    code_width = 0.0
    raw_code_chars = 0
    spans = 0
    pos = 0
    for match in token_re.finditer(tokenized):
        prose_seg = _PROSE_EMPHASIS_RE.sub("", tokenized[pos:match.start()])
        prose_width += _visual_width(prose_seg)
        code_inner = code_tokens[int(match.group(1))]
        raw_code_chars += len(re.sub(r"\s+", "", code_inner))
        code_width += _visual_width(code_inner)
        spans += 1
        pos = match.end()
    tail_seg = _PROSE_EMPHASIS_RE.sub("", tokenized[pos:])
    prose_width += _visual_width(tail_seg)
    total_width = prose_width + code_width
    ratio = (code_width / total_width) if total_width > 0 else 0.0
    return spans, raw_code_chars, ratio


def _parse_prose_ignores(lines: list[str], scanner) -> tuple[dict[int, dict[str, str]], dict[str, str], list[tuple[str, int, str, str]]]:
    """Parse `<!-- formal-docs: prose-ignore rules="..." reason="..." -->` comments.

    Returns (line_ignores, preamble_ignores, errors), where line_ignores maps a comment's
    line number to {rule: reason}, and preamble_ignores collects comments appearing before
    the first prose/heading (for multi-paragraph opening preamble RD308).
    """
    frontmatter_end = _yaml_frontmatter_end(lines)
    line_ignores: dict[int, dict[str, str]] = {}
    preamble_ignores: dict[str, str] = {}
    errors: list[tuple[str, int, str, str]] = []
    seen_content = False

    for number, raw, kind, _ in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind != "comment":
            if raw.strip():
                seen_content = True
            continue
        m = PROSE_IGNORE_COMMENT.match(raw)
        if not m:
            continue
        attrs = dict(BURDEN_IGNORE_ATTR.findall(m.group(1)))
        raw_rules = [r.strip().upper() for r in attrs.get("rules", "").split(",") if r.strip()]
        reason = attrs.get("reason", "").strip()
        if not raw_rules or "ALL" in raw_rules or not reason:
            errors.append((
                "ERROR", number, "段落可读性",
                "prose-ignore 豁免注释必须提供具体 rules（禁止 ALL）与非空 reason",
            ))
            continue
        unknown = [r for r in raw_rules if r not in PROSE_IGNORE_RULES]
        if unknown:
            errors.append((
                "ERROR", number, "段落可读性",
                f"prose-ignore 包含不支持的规则：{', '.join(unknown)}",
            ))
            continue
        rule_map = {r: reason for r in raw_rules}
        line_ignores[number] = rule_map
        if not seen_content:
            preamble_ignores.update(rule_map)
    return line_ignores, preamble_ignores, errors


def _lookup_prose_ignore(
    target_line: int,
    rule: str,
    lines: list[str],
    line_ignores: dict[int, dict[str, str]],
) -> str | None:
    """Look 1-2 lines immediately above target_line (allowing blank lines/other ignore comments) for a prose-ignore."""
    idx = target_line - 1
    checked = 0
    while idx >= 1 and checked < 4:
        if idx in line_ignores:
            if rule in line_ignores[idx]:
                return line_ignores[idx][rule]
            idx -= 1
            checked += 1
            continue
        if not lines[idx - 1].strip():
            idx -= 1
            checked += 1
            continue
        break
    return None


def _prose_no_breather_runs(text: str, scanner) -> list[list[tuple[int, int]]]:
    """Collect contiguous runs of ordinary top-level prose paragraphs unbroken by headings/code/tables/lists/quotes/images."""
    lines = text.splitlines()
    frontmatter_end = _yaml_frontmatter_end(lines)
    runs: list[list[tuple[int, int]]] = []
    cur_run: list[tuple[int, int]] = []
    pending: list[tuple[int, str]] = []

    def flush_para():
        if not pending:
            return
        # Check if pending contains an embedded GFM table; if so, tables break the run.
        idx = 0
        total = len(pending)
        prose_buf: list[tuple[int, str]] = []

        def emit_buf():
            if not prose_buf:
                return
            chars, _, _ = _clean_paragraph_for_readability("\n".join(t for _, t in prose_buf))
            if chars > 0:
                cur_run.append((prose_buf[0][0], chars))
            prose_buf.clear()

        while idx < total:
            if idx + 1 < total:
                h_line = pending[idx][1]
                d_line = pending[idx + 1][1]
                if (
                    "|" in h_line
                    and "|" in d_line
                    and ANY_TABLE_DIVIDER.fullmatch(d_line)
                    and len(_table_cells(h_line)) == len(_table_cells(d_line))
                ):
                    emit_buf()
                    flush_run()
                    idx += 2
                    while idx < total and "|" in pending[idx][1]:
                        idx += 1
                    continue
            prose_buf.append(pending[idx])
            idx += 1
        emit_buf()
        pending.clear()

    def flush_run():
        if cur_run:
            runs.append(list(cur_run))
            cur_run.clear()

    for number, raw, kind, context in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind == "comment":
            flush_para()
            continue
        if kind in {"open", "body", "close", "unclosed", "code"}:
            flush_para()
            flush_run()
            continue
        if not raw.strip():
            flush_para()
            continue
        if context:
            # Lists or blockquotes break pure-prose runs.
            flush_para()
            flush_run()
            continue
        if (
            HEADING.match(raw)
            or LINK_REF_DEF_LINE.fullmatch(raw)
            or THEMATIC_BREAK_LINE.fullmatch(raw)
            or (image_spans(raw) and not without_images(raw).strip())
        ):
            flush_para()
            flush_run()
            continue
        if SETEXT_UNDERLINE_LINE.fullmatch(raw):
            pending.clear()
            flush_run()
            continue
        pending.append((number, raw))
    flush_para()
    flush_run()
    return runs


def _first_h2_line(lines: list[str], scanner) -> int:
    """Return line number of the first H2 heading, or 0 if no H2 exists."""
    frontmatter_end = _yaml_frontmatter_end(lines)
    for number, raw, kind, _ in scanner(lines, normalized=True):
        if number <= frontmatter_end or kind != "text":
            continue
        m = HEADING.match(raw)
        if m and len(m.group(1)) == 2:
            return number
    return 0


def analyze_prose_readability(text: str, scanner) -> tuple[list[tuple[str, int, str, str]], dict[str, int]]:
    """Flag prose/table readability & visual-pressure gates (RD301-RD309) and return (findings, visual_pressure).

    ERROR hard gates (with single-block `prose-ignore` support):
    - RD301: single paragraph/list item/blockquote >= 400 chars
    - RD302: single parenthetical >= 80 chars
    - RD304 (ERROR tier): Markdown table cell >= 260 chars (150-259 stays WARN)
    - RD305: single sentence >= 200 chars
    - RD306: contiguous same-kind list >= 6 items and >= 1,200 chars
    - RD308: >= 4 slash file paths in opening preamble or single block, OR inline-code capsule wall
             (>= 12 spans AND (visual width ratio >= 45% OR raw code chars >= 180))
    - RD309: contiguous pure-prose no-breather run (>= 2 paragraphs totaling >= 1,000 chars,
             OR >= 3 consecutive dense paragraphs > 260 chars)

    WARN advisory hints:
    - RD303: ordinary paragraph >= 15 inline code spans
    - RD304 (WARN tier): Markdown table cell 150-259 chars
    - RD307: single block > 260 chars (below RD301) or >= 5 list items > 700 chars (below RD306)
    """
    text = normalized_source(text)
    lines = text.splitlines()
    line_ignores, preamble_ignores, findings = _parse_prose_ignores(lines, scanner)
    vp = {
        "capsule_wall": 0,
        "brick_para": 0,
        "long_paren": 0,
        "long_sentence": 0,
        "no_breather": 0,
    }

    def record_hard(rule: str, line_no: int, detail: str, ignore_target: int, vp_key: str | None = None, *, allow_preamble_ignore: bool = False) -> None:
        reason = _lookup_prose_ignore(ignore_target, rule, lines, line_ignores)
        if reason is None and allow_preamble_ignore:
            reason = preamble_ignores.get(rule)
        if reason is not None:
            findings.append(("INFO", line_no, "段落可读性", f"{rule} 已按显式例外豁免（{reason}）；{detail}"))
        else:
            findings.append(("ERROR", line_no, "段落可读性", detail))
            if vp_key is not None:
                vp[vp_key] += 1

    paragraphs = _readability_paragraphs(text, scanner)
    first_h2 = _first_h2_line(lines, scanner)

    # Opening preamble (before first H2) path-stacking check (RD308).
    preamble_paras = [p for p in paragraphs if first_h2 > 0 and p[0] < first_h2]
    preamble_flagged_lines: set[int] = set()
    if preamble_paras:
        preamble_paths: list[str] = []
        first_path_para_line = preamble_paras[0][0]
        found_path_para = False
        for p_line, p_text, _ in preamble_paras:
            found = _extract_file_paths(p_text)
            if found:
                if not found_path_para:
                    first_path_para_line = p_line
                    found_path_para = True
                preamble_paths.extend(found)
        if len(preamble_paths) >= PROSE_PATH_WALL_COUNT:
            detail = (
                f"RD308 开篇导语（首个 H2 前）集中堆砌 {len(preamble_paths)} 个文件路径（上限 {PROSE_PATH_WALL_COUNT - 1} 个）；"
                "开篇罗列成串路径易造成视觉压迫，请在对应小节讲到代码时就近点明，或改用简表集中对照"
            )
            record_hard(
                "RD308",
                first_path_para_line,
                detail,
                first_path_para_line,
                "capsule_wall",
                allow_preamble_ignore=True,
            )
            for p_line, _, _ in preamble_paras:
                preamble_flagged_lines.add(p_line)

    for start_line, block_text, in_container in paragraphs:
        char_count, paren_text, code_span_count = _clean_paragraph_for_readability(block_text)
        _, sent_text, _ = _clean_paragraph_for_readability(block_text, mask_code_sentences=True)
        if char_count >= PROSE_BRICK_CHARS:
            detail = (
                f"RD301 单段正文达 {char_count} 字（上限 {PROSE_BRICK_CHARS - 1} 字）；"
                "单段砖头阻断扫读，请按独立观点拆成 2～4 行短段或短列表"
            )
            record_hard("RD301", start_line, detail, start_line, "brick_para")
        elif char_count > PROSE_DENSE_PARAGRAPH_CHARS:
            findings.append((
                "WARN", start_line, "段落可读性",
                f"RD307 单段正文达 {char_count} 字（超过 {PROSE_DENSE_PARAGRAPH_CHARS} 字定位阈值）；"
                "可复核能否拆成短段、表格或删去与图/码重复的复述",
            ))

        for open_idx, paren_chars in _overlong_parens(paren_text):
            line_no = start_line + paren_text[:open_idx].count("\n")
            detail = (
                f"RD302 括号附注达 {paren_chars} 字（上限 {PROSE_PAREN_CHARS - 1} 字）；"
                "过长的括号插注会劈开主干阅读，请拆成独立短句或挪到段末"
            )
            record_hard("RD302", line_no, detail, start_line, "long_paren")

        # RD308: single-block file-path wall OR inline-code capsule wall (deduped against preamble RD308).
        rd308_hit = start_line in preamble_flagged_lines
        if not rd308_hit:
            paths = _extract_file_paths(block_text)
            if len(paths) >= PROSE_PATH_WALL_COUNT:
                detail = (
                    f"RD308 单段集中堆砌 {len(paths)} 个文件路径（上限 {PROSE_PATH_WALL_COUNT - 1} 个）；"
                    "请在讲到对应代码时就近点明路径，或改为小表/短列表"
                )
                record_hard("RD308", start_line, detail, start_line, "capsule_wall")
                rd308_hit = True
        rd308_capsule_hit = False
        if not rd308_hit and not in_container:
            cap_spans, raw_code_chars, visual_ratio = _inline_code_capsule_metrics(block_text)
            if cap_spans >= PROSE_CAPSULE_MIN_SPANS and (
                (raw_code_chars >= PROSE_CAPSULE_MIN_RAW_CHARS and visual_ratio >= PROSE_CAPSULE_VISUAL_RATIO)
                or raw_code_chars >= PROSE_CAPSULE_RAW_CHARS
            ):
                detail = (
                    f"RD308 单段形成灰色代码胶囊墙（{cap_spans} 处行内代码、累计 {raw_code_chars} 字符、视觉占比 {round(visual_ratio * 100)}%）；"
                    "请改用参数/字段对照表或短列表，避免满屏行内代码药丸"
                )
                record_hard("RD308", start_line, detail, start_line, "capsule_wall")
                rd308_hit = True
                rd308_capsule_hit = True

        if not in_container and not rd308_capsule_hit and code_span_count >= PROSE_INLINE_CODE_SPANS:
            findings.append((
                "WARN", start_line, "段落可读性",
                f"RD303 单段包含 {code_span_count} 处行内代码标记（建议不超过 {PROSE_INLINE_CODE_SPANS - 1} 处）；"
                "符号过密易增加扫读负担，建议改用参数对照表或短列表",
            ))

        for sent_offset, sent_chars in _overlong_sentences(sent_text):
            line_no = start_line + sent_text[:sent_offset].count("\n")
            detail = (
                f"RD305 单句达 {sent_chars} 字（上限 {PROSE_SENTENCE_CHARS - 1} 字）；"
                "一逗到底的长难句会加重阅读负担，请按因果或步骤拆成短句"
            )
            record_hard("RD305", line_no, detail, start_line, "long_sentence")

    # RD309: contiguous pure-prose no-breather band.
    for run in _prose_no_breather_runs(text, scanner):
        total_chars = sum(c for _, c in run)
        dense_streak = 0
        max_dense_streak = 0
        streak_start = run[0][0]
        max_streak_start = run[0][0]
        for ln, chars in run:
            if chars > PROSE_DENSE_PARAGRAPH_CHARS:
                if dense_streak == 0:
                    streak_start = ln
                dense_streak += 1
                if dense_streak > max_dense_streak:
                    max_dense_streak = dense_streak
                    max_streak_start = streak_start
            else:
                dense_streak = 0
        if len(run) >= 2 and total_chars >= PROSE_NO_BREATHER_CHARS:
            detail = (
                f"RD309 连续 {len(run)} 段纯文字累计 {total_chars} 字（上限 {PROSE_NO_BREATHER_CHARS - 1} 字）无标题/列表/表/图/代码切换；"
                "请插入结构换气点（小标题、对照表、短列表、图解或代码示例）"
            )
            record_hard("RD309", run[0][0], detail, run[0][0], "no_breather")
        elif max_dense_streak >= PROSE_NO_BREATHER_DENSE_STREAK:
            detail = (
                f"RD309 连续 {max_dense_streak} 段均为 {PROSE_DENSE_PARAGRAPH_CHARS}+ 字厚段且无结构切换；"
                "请拆短段落或穿插列表、表格、图解或代码示例提供视觉换气点"
            )
            record_hard("RD309", max_streak_start, detail, max_streak_start, "no_breather")

    for list_start, item_count, list_chars in _contiguous_list_walls(text, scanner):
        if item_count >= PROSE_LIST_WALL_ITEMS and list_chars >= PROSE_LIST_WALL_CHARS:
            detail = (
                f"RD306 连续列表达 {item_count} 条、累计 {list_chars} 字（上限 {PROSE_LIST_WALL_CHARS - 1} 字）；"
                "长列表墙不利于定位重点，请按主题拆成小节、表格或图示"
            )
            record_hard("RD306", list_start, detail, list_start)
        elif item_count >= PROSE_DENSE_LIST_ITEMS and list_chars > PROSE_DENSE_LIST_CHARS:
            findings.append((
                "WARN", list_start, "段落可读性",
                f"RD307 连续列表达 {item_count} 条、累计 {list_chars} 字（超过 {PROSE_DENSE_LIST_CHARS} 字定位阈值）；"
                "可复核能否精简复述、拆分组或改用对照表",
            ))

    for table_start, line_no, row_text in _markdown_table_rows(text, scanner):
        for col_idx, cell_text in enumerate(_table_cells(row_text), 1):
            cell_chars, _, _ = _clean_paragraph_for_readability(cell_text)
            if cell_chars >= PROSE_TABLE_CELL_ERROR_CHARS:
                detail = (
                    f"RD304 表格第 {col_idx} 列单元格达 {cell_chars} 字（阻断上限 {PROSE_TABLE_CELL_ERROR_CHARS - 1} 字）；"
                    "超长单元格会撑爆窄栏折行，请精简为关键结论，长说明移至表下列表或正文"
                )
                record_hard("RD304", line_no, detail, table_start)
            elif cell_chars >= PROSE_TABLE_CELL_WARN_CHARS:
                findings.append((
                    "WARN", line_no, "段落可读性",
                    f"RD304 表格第 {col_idx} 列单元格达 {cell_chars} 字（建议不超过 {PROSE_TABLE_CELL_WARN_CHARS - 1} 字）；"
                    "单元格过长易造成窄栏折行和扫读困难，建议精简为关键结论，长说明移至表下列表或正文",
                ))
    return findings, vp


def check_prose_readability(text: str, scanner) -> list[tuple[str, int, str, str]]:
    """Return prose/table readability findings (RD301-RD309)."""
    findings, _ = analyze_prose_readability(text, scanner)
    return findings
