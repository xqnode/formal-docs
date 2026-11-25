"""Bind cross-lesson review obligations to real neighboring material.

Measurements nominate comparisons, never determine teaching difficulty or authorize
redistribution. No Markdown or report content is executed.
"""
from __future__ import annotations

from pathlib import Path
import re

if __package__:
    from .reading_burden import (complete_evidence, digest, generic_judgment,
                                 normalized_source, reason_identity, sections_from)
else:
    from reading_burden import (complete_evidence, digest, generic_judgment,
                                normalized_source, reason_identity, sections_from)

VERSION = "course-balance/2"
DIMENSIONS = ("learning_goals", "new_concepts", "coding_work", "environment_steps", "result_checks")
DESIGN_CHECKS = {"independent_outcome": "CBG009", "overlap": "CBG010", "merge_tradeoff": "CBG011"}
NUMBER = re.compile(r"^(\d{2,3})(?:[.、 _-]|$)")
SERIES = re.compile(r"上一节|下一节|前篇|后篇|第\s*[0-9一二三四五六七八九十]+\s*节")
PROSE = {"paragraph", "list", "table", "quote"}
OUTPUT = {"text", "plain", "plaintext", "console", "output", "mermaid"}
OUTLINES = {"课程大纲.md", "大纲.md", "outline.md", "syllabus.md"}


def judgment():
    return {"rationale": "", "evidence": []}


def document(path, role, scanner):
    path = Path(path).resolve()
    text = normalized_source(path.read_text(encoding="utf-8-sig"))
    blocks = [block for section in sections_from(text, scanner) for block in section.blocks]
    prose = [block for block in blocks if block.kind in PROSE]
    code = [block for block in blocks if block.kind == "code"]
    impl_code = [block for block in code if block.language.lower() not in OUTPUT]
    has_primary_impl = any(
        not block.collapsed and any(line.strip() for line in block.text.splitlines())
        for block in impl_code
    )
    counted_impl = [block for block in impl_code if not block.collapsed or not has_primary_impl]
    metrics = {
        "prose_chars": sum(len(re.sub(r"\s", "", block.text)) for block in prose),
        "code_lines": sum(sum(bool(line.strip()) for line in block.text.splitlines())
                          for block in counted_impl),
        "output_lines": sum(sum(bool(line.strip()) for line in block.text.splitlines())
                            for block in code if block.language.lower() in OUTPUT),
    }
    return {"role": role, "path": str(path), "source_sha256": digest(text), "metrics": metrics,
            "evidence_lines": sorted({number for block in prose
                                      for number in range(block.start, block.end + 1)})}, text


def analyze(path, scanner, *, previous=None, following=None, outline=None, standalone=False):
    path = Path(path).resolve()
    current, text = document(path, "current", scanner)
    number = NUMBER.match(path.stem)
    numbered = {}
    if number and not standalone:
        for sibling in path.parent.glob("*.md"):
            match = NUMBER.match(sibling.stem)
            if match and sibling.resolve() != path:
                numbered.setdefault(int(match[1]), []).append(sibling.resolve())
        value = int(number[1])
        for role, index, explicit in (("previous", value - 1, previous),
                                      ("next", value + 1, following)):
            matches = numbered.get(index, [])
            if not explicit and len(matches) > 1:
                raise ValueError(f"{role}课节编号重复，请显式指定对应材料")
            if not explicit and matches:
                if role == "previous":
                    previous = matches[0]
                else:
                    following = matches[0]

    # Only rendered prose triggers unnumbered-series detection, not sample code.
    rendered = "\n".join(text.splitlines()[n - 1] for n in current["evidence_lines"])
    if standalone:
        # An override corrects a filename-only guess; it must not suppress known course context.
        known_context = (previous or following or outline or SERIES.search(rendered)
                         or any(p.is_file() and p.name in OUTLINES for p in path.parent.iterdir()))
        if number:
            value = int(number[1])
            known_context = known_context or any(
                NUMBER.match(p.stem) and int(NUMBER.match(p.stem)[1]) in {value - 1, value + 1}
                for p in path.parent.glob("*.md") if p.resolve() != path)
        if known_context:
            raise ValueError("standalone不能覆盖已知相邻课节、大纲或正文中的系列依赖")
    series = False if standalone else bool(number or previous or following or outline or SERIES.search(rendered))
    missing = []
    if series:
        if not previous and (not number or int(number[1]) > 1):
            missing.append("previous")
        if not following:
            missing.append("next")
    if series and missing and outline is None:
        plans = [file for file in path.parent.iterdir()
                 if file.is_file() and file.name in OUTLINES and file.resolve() != path]
        if len(plans) > 1:
            raise ValueError("存在多份大纲，请使用 --outline 明确指定")
        if plans:
            outline = plans[0]

    documents = [current]
    for role, candidate in (("previous", previous), ("next", following), ("outline", outline)):
        if candidate is not None:
            doc, _ = document(candidate, role, scanner)
            if doc["path"] in {item["path"] for item in documents}:
                raise ValueError("当前节、相邻节与大纲必须是不同的材料")
            documents.append(doc)

    signals = []
    for neighbor in documents[1:]:
        if neighbor["role"] == "outline":
            continue
        for metric in ("prose_chars", "code_lines"):
            a, b = current["metrics"][metric], neighbor["metrics"][metric]
            if max(a, b) > 0 and (min(a, b) == 0 or max(a, b) >= 2 * min(a, b)):
                signals.append({"rule": "BAL101", "neighbor": neighbor["role"], "metric": metric,
                                "current": a, "adjacent": b})
    return {
        "detector": VERSION, "scope": "series" if series else "standalone",
        "documents": documents, "missing_neighbors": missing, "signals": signals,
        "scope_override": "standalone" if standalone else None,
        "review": {
            "status": "pending", "applicability": judgment(),
            "evidence_index": {},
            "dimensions": {key: judgment() for key in DIMENSIONS},
            "boundaries": {key: judgment() for key in missing},
            "lesson_design": {key: {"decision": "pending", **judgment()} for key in DESIGN_CHECKS},
            "independent_topics": [],
            "allocation": {"decision": "pending", **judgment()},
        },
    }


def review_errors(current, saved):
    if not isinstance(saved, dict) or saved.get("detector") != VERSION:
        return ["CBG001 缺少当前版本的跨课节负担复核记录"]
    keys = ("scope", "documents", "missing_neighbors", "signals", "scope_override")
    if any(saved.get(key) != current[key] for key in keys):
        return ["CBG002 当前节、相邻材料、大纲或候选变化，必须重新扫描并评估分配"]
    review = saved.get("review")
    if not isinstance(review, dict):
        return ["CBG001 跨课节复核记录结构缺失"]
    docs = {item["role"]: item for item in current["documents"]}
    try:
        texts = {role: normalized_source(Path(doc["path"]).read_text(encoding="utf-8-sig"))
                 for role, doc in docs.items()}
    except OSError:
        return ["CBG002 已绑定材料无法读取，请确认原稿并重新扫描"]
    for role, doc in docs.items():
        if digest(texts[role]) != doc["source_sha256"]:
            return ["CBG002 复核前材料已变化，请重新扫描"]
    sources = {role: text.splitlines() for role, text in texts.items()}
    index = review.get('evidence_index', {})
    if not isinstance(index, dict):
        return ['CBG005 evidence_index必须是证据编号到引用对象的映射']
    used_roles = set()

    def reference(ref):
        return index.get(ref) if isinstance(ref, str) else ref

    def valid(value, required):
        if not isinstance(value, dict) or generic_judgment(value.get("rationale")):
            return False
        evidence = value.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            return False
        roles, seen = set(), set()
        for ref in evidence:
            ref = reference(ref)
            if not isinstance(ref, dict):
                return False
            role, line = ref.get("document"), ref.get("line")
            if (not isinstance(role, str) or role not in docs or type(line) is not int
                    or line not in docs[role]["evidence_lines"] or line > len(sources[role])
                    or not complete_evidence(ref.get("quote"), sources[role][line - 1])):
                return False
            key = (role, line, ref["quote"])
            if key in seen:
                return False
            seen.add(key)
            roles.add(role)
        if not set(required) <= roles:
            return False
        used_roles.update(roles)
        return True

    if current["scope"] == "standalone":
        if review.get("status") != "not_applicable" or not valid(review.get("applicability"), {"current"}):
            return ["CBG003 独立文章需说明不适用相邻课节对照的具体原因，并引用正文"]
        return []
    errors = []
    if review.get("status") != "reviewed":
        errors.append("CBG004 系列课程尚未完成跨课节复核，不能按独立文章跳过")
    if len(docs) < 2:
        errors.append("CBG006 系列课节缺少任何相邻原稿或大纲，不能仅凭本节自行宣称分配合理")
    dimensions = review.get("dimensions")
    identities = []
    for key in DIMENSIONS:
        value = dimensions.get(key) if isinstance(dimensions, dict) else None
        if not valid(value, set()):
            errors.append(f"CBG005 {key} 必须填写具体判断并引用有关材料的有效正文证据，可复用evidence_index")
        else:
            identities.append(reason_identity(value["rationale"]))
    if len(set(identities)) != len(identities):
        errors.append("CBG005 五个维度不能复制同一段判断，仅更换标点也不接受")
    boundaries = review.get("boundaries")
    for role in current["missing_neighbors"]:
        value = boundaries.get(role) if isinstance(boundaries, dict) else None
        if not valid(value, {"outline"} if "outline" in docs else {"current"}):
            errors.append(f"CBG006 {role}未有原稿，需说明大纲依据或材料缺失和当前学习边界，不得虚构相邻内容")
    topics = review.get("independent_topics")
    if not isinstance(topics, list) or not topics:
        errors.append("CBG007 必须逐项说明新增独立知识点的归属，不能追加后直接堆入当前节")
    else:
        seen_topics = set()
        for topic in topics:
            if (not isinstance(topic, dict) or generic_judgment(topic.get("topic"))
                    or not isinstance(topic.get("decision"), str)
                    or topic.get("decision") not in {"retain", "redistributed", "none_added"}
                    or not valid(topic, {"current"})):
                errors.append("CBG007 独立知识点仍待评估、待作者确认或缺少具体归属理由与证据")
                continue
            if topic["decision"] == "none_added":
                if len(topics) != 1 or not any(reference(ref)["document"] != "current" for ref in topic["evidence"]):
                    errors.append("CBG007 none_added必须单独使用并对照相邻原稿或大纲，不能与新增知识点混列")
            identity = reason_identity(topic["topic"])
            if identity in seen_topics:
                errors.append("CBG007 新增独立知识点重复，需逐项核对真实归属")
            seen_topics.add(identity)
            if (topic["decision"] == "redistributed" and len(docs) > 1
                    and not any(reference(ref)["document"] != "current" for ref in topic["evidence"])):
                errors.append("CBG007 已重新分配的知识点必须引用相邻材料或大纲中的实际落点")
    design = review.get("lesson_design")
    design_identities = []
    for key, rule in DESIGN_CHECKS.items():
        value = design.get(key) if isinstance(design, dict) else None
        if (not isinstance(value, dict) or not isinstance(value.get("decision"), str)
                or value.get("decision") not in {"keep", "adjusted"}
                or not valid(value, {"current"})):
            errors.append(f"{rule} {key}缺少具体课节设计判断、仍待取舍或证据无效")
            continue
        if not any(reference(ref)["document"] != "current" for ref in value["evidence"]):
            errors.append(f"{rule} {key}必须引用相邻原稿或大纲，不能只凭本节自证")
        design_identities.append(reason_identity(value["rationale"]))
    if len(set(design_identities)) != len(design_identities):
        errors.append("CBG011 三项课节设计判断不能复制同一段理由")
    allocation = review.get("allocation")
    if (not isinstance(allocation, dict) or not isinstance(allocation.get("decision"), str)
            or allocation.get("decision") not in {"balanced", "resolved"}
            or not valid(allocation, {"current"})):
        errors.append("CBG008 课节分配未解决、待作者确认或缺少对照依据，不能宣称教学检查完成")
    if not set(docs) <= used_roles:
        errors.append('CBG005 整体复核的实际引用必须覆盖全部已绑定材料，不能仅登记证据却从未引用')
    return errors
