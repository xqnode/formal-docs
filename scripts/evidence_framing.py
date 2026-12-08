"""Conservative opening hints, not a source verifier or a prescribed intro style."""

from __future__ import annotations

import re


INCIDENT = re.compile(
    r"(?:系统|模型|服务|接口|检索器|程序|页面|查询结果|搜索结果)"
    r"[^。！？；\n]{0,30}?(?:却|反而)(?:找来|返回|检索到|命中|生成|显示|出现)"
)
HYPOTHESIS = re.compile(r"假设|设想|假定|人工构造|构造的|示意")
CONDITION = re.compile(r"例如|举例|如果|(?:若|当)[^。！？]{1,40}(?:时|则|，|：)")
RECORD = re.compile(r"实测(?:记录)?|运行记录|测试记录|实验记录|故障记录|案例记录|实际运行")
ATTRIBUTION = re.compile(r"(?:根据|据|来源|参见)\s*\[[^\]]+\]\(https?://[^)]+\)")
CERTAINTY = re.compile(r"必然|一定|必定|总会|总是|肯定会|保证(?:正确|成功|召回)")
NEGATION = re.compile(r"(?:不|未|没有|并非|不是|不能|无法)(?:任何|实际|本轮|相关|的)?$")
INLINE_CODE = re.compile(r"(`+).*?\1")
HEADING = re.compile(r"^\s*#{1,6}(?:\s|$)")
SETEXT = re.compile(r"^\s*(?:=+|-+)\s*$")
GROUP_GENERALIZATION = re.compile(
    r"(?:很多|许多|不少|大多数|大部分|绝大多数)(?:的)?"
    r"(?:开发者|工程师|程序员|同学|新手|初学者|团队|公司|企业|人)"
    r"(?:都|往往|经常|总是|容易|第一次|一上来|写过|做过|踩过|觉得|以为)"
)
UNBACKED_EXAGGERATION = re.compile(
    r"(?:性能|速度|效率|吞吐|召回)(?:提升|提高|暴涨|翻倍)(?:数倍|几倍|十倍|百倍)"
    r"|(?:90%|95%|99%|绝大多数|绝大部分)(?:的)?(?:场景|情况|业务|请求|项目)(?:都|下)"
    r"|成本极低|很容易(?:崩掉|翻车|挂掉|宕机)"
)


def full_prose_lines(lines, scanner):
    """Yield (line_number, cleaned_text) across full document prose, skipping frontmatter/headings/code/quotes."""
    frontmatter_end = 0
    if lines and lines[0].strip() == "---":
        frontmatter_end = next((i + 1 for i, line in enumerate(lines[1:], 1)
                                if line.strip() in {"---", "..."}), 0)
    for number, raw, kind, containers in scanner(lines, normalized=True):
        if number <= frontmatter_end or kind != "text" or containers or not raw.strip():
            continue
        if HEADING.match(raw) or SETEXT.fullmatch(raw):
            continue
        clean = INLINE_CODE.sub("<code>", raw)
        if clean.strip():
            yield number, clean


def unnegated(pattern, text):
    for match in pattern.finditer(text):
        if not NEGATION.search(text[max(0, match.start() - 10):match.start()]):
            yield match


def opening_paragraphs(lines, scanner):
    """Inspect at most two prose paragraphs; leave quotations and fenced data intact."""
    frontmatter_end = 0
    if lines and lines[0].strip() == "---":
        frontmatter_end = next((i + 1 for i, line in enumerate(lines[1:], 1)
                                if line.strip() in {"---", "..."}), 0)
    paragraphs, current = [], []
    for number, raw, kind, containers in scanner(lines, normalized=True):
        if number <= frontmatter_end:
            continue
        if kind == "text" and HEADING.match(raw):
            if current:
                paragraphs.append(current)
                current = []
            if paragraphs:
                break
            continue
        if kind == "text" and SETEXT.fullmatch(raw) and current:
            current = []  # A Setext title is not an opening prose paragraph.
            continue
        if kind != "text" or containers or not raw.strip():
            if current:
                paragraphs.append(current)
                current = []
            if len(paragraphs) >= 2:
                break
            continue
        clean = INLINE_CODE.sub("<code>", raw)
        if clean.strip():
            current.append((number, clean))
    if current:
        paragraphs.append(current)
    return paragraphs[:2]


def check_evidence_framing(lines, scanner):
    findings, previous = [], ""
    for rows in opening_paragraphs(lines, scanner):
        text = "\n".join(line for _, line in rows)
        for match in INCIDENT.finditer(text):
            # A later disclaimer cannot retroactively frame the first incident claim.
            prefix = previous + text[:match.start()]
            framed = (HYPOTHESIS.search(prefix) or CONDITION.search(prefix)
                      or next(unnegated(RECORD, prefix), None) or ATTRIBUTION.search(prefix))
            if not framed:
                number = rows[text[:match.start()].count("\n")][0]
                findings.append(("WARN", number, "证据边界",
                                 "EVD101：开头像在叙述已发生的故障，首次陈述前未识别到场景或来源提示；"
                                 "人工核对是真实记录、引用案例还是构造场景，勿只在后文补声明"))
                break
        for match in unnegated(CERTAINTY, text):
            if HYPOTHESIS.search(previous + text[:match.start()]):
                number = rows[text[:match.start()].count("\n")][0]
                findings.append(("WARN", number, "证据边界",
                                 "EVD102：假设或示意场景中出现确定结果措辞；"
                                 "核对条件是否足以支持结论，勿把可能表现写成必然，也不机械删除确定性表述"))
                break
        previous += text + "\n"
    for number, clean in full_prose_lines(lines, scanner):
        if ATTRIBUTION.search(clean):
            continue
        for pattern in (GROUP_GENERALIZATION, UNBACKED_EXAGGERATION):
            match = pattern.search(clean)
            if match:
                findings.append((
                    "WARN", number, "证据边界",
                    f"EVD103：出现无依据的群体泛化带入或无基准夸大（「{match.group(0)}」）；"
                    "删去臆想或立靶子表述，直接陈述具体技术边界，或补充源码、实测与官方文档出处",
                ))
                break
    return findings
