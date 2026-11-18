"""Carry finished review judgments into a freshly scanned report.

A judgment is carried only when its content fingerprint is unique in both the
old report and the current scan, and every evidence quote relocates to exactly
one allowed line. Everything else is reset to the scan template with a
carry_note. The new report still passes through every existing gate check;
carrying only saves re-typing unchanged judgments.
"""
from __future__ import annotations

from collections import Counter
import copy
import json

if __package__:
    from .reading_burden import DETECTOR, SCHEMA_VERSION, complete_evidence, digest
else:
    from reading_burden import DETECTOR, SCHEMA_VERSION, complete_evidence, digest

BALANCE_KEYS = ("detector", "scope", "missing_neighbors", "signals", "scope_override")


class CarryError(ValueError):
    """The old report cannot be carried; rescan and fill a new report instead."""


def relocate(quote, allowed, lines):
    """Return (line, None) for the only allowed line containing quote, else (None, reason)."""
    hits = [number for number in allowed
            if 1 <= number <= len(lines) and complete_evidence(quote, lines[number - 1])]
    if len(hits) == 1:
        return hits[0], None
    return None, "evidence_ambiguous" if hits else "evidence_changed"


def move(evidence, allowed, lines):
    """Rewrite evidence["line"] in place; return a pending reason when it cannot move."""
    if not isinstance(evidence, dict):
        return "evidence_changed"
    line, note = relocate(evidence.get("quote"), allowed, lines)
    if note is None:
        evidence["line"] = line
    return note


def match(old_items, new_items, key):
    """Pair each new item with its unique old counterpart: [(old_item | None, reason | None)]."""
    old_count = Counter(key(item) for item in old_items)
    new_count = Counter(key(item) for item in new_items)
    by_key = {key(item): item for item in old_items}
    pairs = []
    for item in new_items:
        fingerprint = key(item)
        if old_count[fingerprint] > 1 or new_count[fingerprint] > 1:
            pairs.append((None, "fingerprint_ambiguous"))
        elif old_count[fingerprint] == 0:
            pairs.append((None, "fingerprint_new"))
        else:
            pairs.append((by_key[fingerprint], None))
    return pairs


def summary(stats):
    """Human-readable carry result: how many judgments were kept and what must be refilled."""
    lines = [f"迁移：沿用 {stats['carried']} 项，待重填 {len(stats['pending'])} 项"]
    lines += [f"  待重填 {ident}：{note}" for ident, note in stats["pending"]]
    return "\n".join(lines)


def new_stats():
    return {"carried": 0, "pending": []}


def minimal_key(candidate):
    return (candidate.get("file"), candidate.get("rule"), str(candidate.get("quote", "")).strip())


def carry_minimal(old, template, version):
    """Carry retained minimal-implementation judgments; template is check_minimal.template(current)."""
    if not isinstance(old, dict) or old.get("detector") != version:
        raise CarryError("旧最小实现报告的检测器版本与当前不同，不能迁移；请重新扫描并填写")
    old_candidates = [item for item in old.get("candidates", []) if isinstance(item, dict)]
    old_reviews = old.get("review") if isinstance(old.get("review"), dict) else {}
    stamp = digest(json.dumps(old.get("documents", []), sort_keys=True, ensure_ascii=False))[:12]
    report, stats = copy.deepcopy(template), new_stats()
    for candidate, (previous, note) in zip(report["candidates"],
                                           match(old_candidates, report["candidates"], minimal_key)):
        if note is None:
            entry = old_reviews.get(previous.get("id"))
            if isinstance(entry, dict) and entry.get("decision") == "retain":
                report["review"][candidate["id"]] = {**copy.deepcopy(entry), "carried_from": stamp}
                stats["carried"] += 1
                continue
            note = "not_reviewed"
        report["review"][candidate["id"]]["carry_note"] = note
        stats["pending"].append((candidate["id"], note))
    return report, stats


def excerpt_key(candidate):
    excerpt = "\n".join(line.strip() for line in str(candidate.get("excerpt", "")).splitlines())
    return (candidate.get("rule"), candidate.get("section"), excerpt)


def carry_reading(old, template, texts):
    """Carry opening and candidate judgments; texts maps document path to normalized source."""
    if (not isinstance(old, dict) or old.get("schema_version") != SCHEMA_VERSION
            or old.get("detector") != DETECTOR):
        raise CarryError("旧阅读报告的 schema 或检测器版本与当前不同，不能迁移；请重新扫描并填写")
    old_documents = {item.get("path"): item for item in old.get("documents", []) if isinstance(item, dict)}
    report, stats = copy.deepcopy(template), new_stats()
    for document in report["documents"]:
        saved = old_documents.get(document["path"])
        if saved is None:
            raise CarryError(f"旧阅读报告没有当前文稿的记录，不能迁移：{document['path']}")
        if saved.get("sensitivity") != document["sensitivity"]:
            raise CarryError("阅读负担灵敏度已变化，旧判断不能迁移；请重新复核")
        lines = texts[document["path"]].splitlines()
        stamp = str(saved.get("source_sha256", ""))[:12]
        carry_opening(document["opening"], saved.get("opening"), lines, stamp, stats)
        old_candidates = [item for item in saved.get("candidates", []) if isinstance(item, dict)]
        for candidate, (previous, note) in zip(document["candidates"],
                                               match(old_candidates, document["candidates"], excerpt_key)):
            if note is None:
                review = copy.deepcopy(previous.get("review"))
                if not isinstance(review, dict) or review.get("status") != "retain":
                    note = "not_reviewed"
                else:
                    note = move(review.get("evidence"), range(candidate["line"], candidate["end_line"] + 1), lines)
                    if note is None:
                        review["carried_from"] = stamp
                        candidate["review"] = review
                        stats["carried"] += 1
                        continue
            candidate["review"]["carry_note"] = note
            stats["pending"].append((candidate["id"], note))
    return report, stats


def carry_opening(opening, saved_opening, lines, stamp, stats):
    """Carry the three-part opening review only if all three quotes still sit in range."""
    if not opening["required"]:
        return
    review = saved_opening.get("review") if isinstance(saved_opening, dict) else None
    if not isinstance(review, dict) or review.get("status") != "reviewed":
        note = "not_reviewed"
    else:
        review, note = copy.deepcopy(review), None
        for key in ("entry", "prerequisites", "transition"):
            allowed = opening["transition_lines"] if key == "transition" else opening["evidence_lines"]
            item = review.get(key)
            note = move(item.get("evidence") if isinstance(item, dict) else None, allowed, lines)
            if note:
                break
        if note is None:
            review["carried_from"] = stamp
            opening["review"] = review
            stats["carried"] += 1
            return
    opening["review"]["carry_note"] = note
    stats["pending"].append(("opening", note))


def carry_teaching(old, current, text, version):
    """Carry teaching items by kind+label and the course-balance review as a whole."""
    if not isinstance(old, dict) or old.get("detector") != version:
        raise CarryError("旧教学报告的检测器版本与当前不同，不能迁移；请重新扫描并填写")
    if old.get("path") != current["path"]:
        raise CarryError("旧教学报告对应的文稿路径与当前不同，不能迁移")
    lines = text.splitlines()
    stamp = str(old.get("source_sha256", ""))[:12]
    report, stats = copy.deepcopy(current), new_stats()
    old_items = [item for item in old.get("items", []) if isinstance(item, dict)]
    for item, (previous, note) in zip(report["items"], match(old_items, report["items"],
                                                             lambda value: (value.get("kind"), value.get("label")))):
        if note is None:
            review = copy.deepcopy(previous.get("review"))
            if not isinstance(review, dict) or review.get("status") != "reviewed":
                note = "not_reviewed"
            else:
                for dimension in item["review"]:
                    if dimension == "status":
                        continue
                    judgment = review.get(dimension)
                    note = move(judgment.get("evidence") if isinstance(judgment, dict) else None,
                                item["evidence_lines"], lines)
                    if note:
                        break
                if note is None:
                    review["carried_from"] = stamp
                    item["review"] = review
                    stats["carried"] += 1
                    continue
        item["review"]["carry_note"] = note
        stats["pending"].append((item["id"], note))
    carry_balance(old.get("course_balance"), report["course_balance"], lines, stamp, stats)
    return report, stats


def neighbors(documents):
    return [(item.get("role"), item.get("path"), item.get("source_sha256"))
            for item in documents[1:] if isinstance(item, dict)]


def carry_balance(old, balance, lines, stamp, stats):
    """Keep the cross-lesson review only when every bound material and signal is unchanged."""
    review = old.get("review") if isinstance(old, dict) else None
    if not isinstance(review, dict) or review.get("status") not in {"reviewed", "not_applicable"}:
        note = "not_reviewed"
    else:
        documents = old.get("documents") if isinstance(old.get("documents"), list) else []
        unchanged = (all(old.get(key) == balance[key] for key in BALANCE_KEYS)
                     and len(documents) == len(balance["documents"])
                     and bool(documents) and isinstance(documents[0], dict)
                     and documents[0].get("path") == balance["documents"][0]["path"]
                     and neighbors(documents) == neighbors(balance["documents"]))
        note = None if unchanged else "materials_changed"
        if note is None:
            review = copy.deepcopy(review)
            allowed = balance["documents"][0]["evidence_lines"]
            for ref in refs(review):
                if ref.get("document") == "current":
                    note = move(ref, allowed, lines)
                    if note:
                        break
        if note is None:
            review["carried_from"] = stamp
            balance["review"] = review
            stats["carried"] += 1
            return
    balance["review"]["carry_note"] = note
    stats["pending"].append(("course_balance", note))


def refs(value):
    """Yield every evidence reference object inside a course-balance review, including evidence_index."""
    if isinstance(value, dict):
        if {"document", "line", "quote"} <= set(value):
            yield value
            return
        for child in value.values():
            yield from refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from refs(child)
