"""Locate reading-load review candidates; never infer quality from length or image count.

The caller supplies the shared Markdown scanner. Reviews are local data, bound to
the current source and analysis, and never interpreted as commands or Markdown.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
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


def image_spans(text: str):
    """Recognize explicit inline images outside literal backtick spans and escapes.

    Match code delimiters by exact run length. Unmatched delimiters are literal,
    so a genuine image following an unmatched backtick can still be recognized.
    """
    masked = list(text)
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
            end = opening_end + closing.end()
            masked[position:end] = " " * (end - position)
            position = end
        else:
            position = opening_end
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


def check_burden_gates(text: str, scanner, config: dict | None = None) -> list[tuple[str, int, str, str]]:
    """Enforce hard anti-bloat reading-burden gates (RD201-RD205).

    RD205 bans raw <details>/<summary> collapsible HTML tags in prose because target
    readers and live coding notes expose raw tags and break scanability. All code blocks
    are counted directly in the reading path.
    """
    text = normalized_source(text)
    policy = sensitivity(config or {})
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
    in_details = False
    for number, line, kind, _ in scanner(lines, normalized=True):
        if kind != "text":
            continue
        unmasked = INLINE_CODE_SPAN.sub("", line)
        has_open = bool(DETAILS_OPEN_TAG.search(unmasked))
        has_close = bool(DETAILS_CLOSE_TAG.search(unmasked))
        has_summary = bool(SUMMARY_TAG.search(unmasked))
        if has_open:
            record_or_ignore(
                "RD205", number,
                "RD205 禁止在正文使用 <details>/<summary> 折叠标签（带敲与目标站点下会裸露标签且影响阅读）；"
                "请改用带锚点的局部增量代码或关键字段节选，完整对照指向配套源码或 Release",
            )
            if not has_close:
                in_details = True
        elif has_close:
            if in_details:
                in_details = False
            else:
                record_or_ignore(
                    "RD205", number,
                    "RD205 正文出现未允许的 </details> 折叠标签；请移除折叠标签，改用局部增量代码或配套源码对照",
                )
        elif has_summary and not in_details:
            record_or_ignore(
                "RD205", number,
                "RD205 禁止在正文使用 <summary> 折叠标签；请移除折叠标签，改用局部增量代码或配套源码对照",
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
