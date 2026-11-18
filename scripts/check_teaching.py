"""Review obligations for beginner tutorials, not automatic judgments of pedagogy."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import sys

if __package__:
    from .course_balance import analyze as analyze_balance, review_errors as balance_errors
    from .check_notes import markdown_lines
    from .reading_burden import complete_evidence, digest, generic_judgment, normalized_source, sections_from
    from .carry import carry_teaching, summary as carry_summary
else:
    from course_balance import analyze as analyze_balance, review_errors as balance_errors
    from check_notes import markdown_lines
    from reading_burden import complete_evidence, digest, generic_judgment, normalized_source, sections_from
    from carry import carry_teaching, summary as carry_summary

VERSION = "beginner-reasoning/6"
DIMENSIONS = {
    "lesson": ("learning_purpose", "scanability", "prior_knowledge", "input_output", "walkthrough", "design_bridge", "naming_readability", "naming_semantics"),
    "diagram": ("purpose", "steps_and_edges"),
    "schema": ("field_need", "structure_choice"),
}


def naming_candidates(text, sections):
    """Only author-defined Python names; thresholds nominate, never require a rename."""
    defined = {}
    for section in sections:
        for block in section.blocks:
            if block.kind != "code" or block.language.lower() not in {"python", "py", "python3"}:
                continue
            try:
                tree = ast.parse(block.text)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                name = None
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = node.name
                elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    name = node.id
                elif isinstance(node, ast.arg):
                    name = node.arg
                if name and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
                    defined.setdefault(name, block.start)
    candidates = []
    for name, line in sorted(defined.items()):
        count = len(re.findall(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", text))
        if len(name) >= 12 and count >= 4:
            candidates.append({"rule": "NAM101", "name": name, "line": line,
                               "characters": len(name), "occurrences": count})
    return candidates


def schema_names(code):
    """Only explicit Python data schemas; other languages remain manual review."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    names = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        bases = [ast.unparse(base).split(".")[-1] for base in node.bases]
        decorators = [ast.unparse(item).split("(")[0].split(".")[-1] for item in node.decorator_list]
        if set(bases) & {"TypedDict", "BaseModel"} or "dataclass" in decorators:
            names.append(node.name)
    return names


def analyze(path, *, previous=None, following=None, outline=None, standalone=False):
    text = normalized_source(path.read_text(encoding="utf-8-sig"))
    sections = sections_from(text, markdown_lines)
    prose_lines = {number for section in sections for block in section.blocks
                   if block.kind in {"paragraph", "list", "table", "quote"}
                   for number in range(block.start, block.end + 1)}
    items = []

    def add(kind, start, end, label):
        items.append({"id": f"{kind}:{start}", "kind": kind, "label": label,
                      "line": start, "end_line": end,
                      # Earlier explanations may justify a later complete implementation.
                      "evidence_lines": sorted(n for n in prose_lines if n <= end),
                      "review": {"status": "pending", **{
                          key: {"rationale": "", "association": "", "evidence": {"line": 0, "quote": ""}}
                          for key in DIMENSIONS[kind]}}})

    # The lesson review is always required, even when no supported structure is found.
    add("lesson", 1, max(1, len(text.splitlines())), "学习目的、扫读重点、结果演练与设计推导")
    for section in sections:
        diagrams, schemas = [], []
        for block in section.blocks:
            if block.kind == "visual" and block.language == "mermaid":
                diagrams.append(block.start)
            if block.kind == "code" and block.language.lower() in {"python", "py", "python3"}:
                schemas.extend(schema_names(block.text))
        if diagrams:
            add("diagram", section.start, section.end, section.title + "：图的用途与步骤连线")
        if schemas:
            add("schema", section.start, section.end, section.title + "：" + ", ".join(schemas))
    balance = analyze_balance(path, markdown_lines, previous=previous,
                              following=following, outline=outline, standalone=standalone)
    if balance["documents"][0]["source_sha256"] != digest(text):
        raise ValueError("分析过程中当前文稿发生变化，请重新扫描")
    return {"detector": VERSION, "path": str(path.resolve()),
            "source_sha256": digest(text), "items": items,
            "naming_candidates": naming_candidates(text, sections),
            "course_balance": balance}, text


def review_errors(current, saved, text):
    if not isinstance(saved, dict) or saved.get("detector") != VERSION:
        return ["TDG001 缺少当前检测器版本的教学复核记录"]
    if any(saved.get(key) != current[key] for key in ("path", "source_sha256")):
        return ["TDG002 文稿或路径已变化，请重新扫描并复核"]
    if saved.get("naming_candidates") != current["naming_candidates"]:
        return ["TDG008 高频名称候选被删除或改动，请使用当前报告复核"]
    records = saved.get("items")
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        return ["TDG003 复核项必须为对象数组"]
    if [item.get("id") for item in records] != [item["id"] for item in current["items"]]:
        return ["TDG003 复核项缺失、重复或被替换，请重新生成报告"]
    errors = []
    lines = text.splitlines()
    for item, record in zip(current["items"], records):
        review = record.get("review")
        if not isinstance(review, dict) or review.get("status") != "reviewed":
            errors.append(f"TDG004 {item['id']} 尚未完成逐项复核")
            continue
        for dimension in DIMENSIONS[item["kind"]]:
            judgment = review.get(dimension)
            if not isinstance(judgment, dict) or generic_judgment(judgment.get("rationale")):
                errors.append(f"TDG005 {item['id']}/{dimension} 需具体判断，不能仅写已检查或通过")
                continue
            evidence = judgment.get("evidence")
            line = evidence.get("line") if isinstance(evidence, dict) else None
            if (type(line) is not int or line not in item["evidence_lines"]
                    or line > len(lines) or not complete_evidence(evidence.get("quote"), lines[line - 1])):
                errors.append(f"TDG006 {item['id']}/{dimension} 需引用本节或此前正文的完整原句及行号")
                continue
            if line < item["line"] and generic_judgment(judgment.get("association")):
                errors.append(f"TDG007 {item['id']}/{dimension} 跨小节引用需说明前文依据与当前图或结构的具体关联")
    errors.extend(balance_errors(current["course_balance"], saved.get("course_balance")))
    return errors


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="新手课程教学推导复核；只查记录，不判断是否真的讲懂")
    parser.add_argument("file", type=Path)
    parser.add_argument("--scan-only", "--draft", dest="scan_only", action="store_true",
                        help="草稿级：只生成待复核项，不执行教学闸门；不能作为整篇交付依据")
    parser.add_argument("--previous-lesson", type=Path, help="显式指定前节材料，覆盖同目录编号发现")
    parser.add_argument("--next-lesson", type=Path, help="显式指定后节材料，覆盖同目录编号发现")
    parser.add_argument("--standalone", action="store_true", help="纠正仅因编号识别为系列的独立查阅页；仍需具体不适用理由和正文证据，已知系列不能豁免")
    parser.add_argument("--outline", type=Path, help="相邻原稿未完成时使用的大纲依据")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--report", type=Path, help="创建待复核 JSON，拒绝覆盖")
    group.add_argument("--review", type=Path)
    parser.add_argument("--carry-from", type=Path, help="从旧教学报告迁移仍有效的判断到 --report 指定的新报告")
    args = parser.parse_args()
    if args.scan_only and args.review:
        parser.error("扫描模式不能验证复核记录")
    if args.carry_from and not args.report:
        parser.error("--carry-from 需要同时用 --report 指定新报告文件")
    try:
        current, text = analyze(args.file, previous=args.previous_lesson,
                                following=args.next_lesson, outline=args.outline, standalone=args.standalone)
        for signal in current["course_balance"]["signals"]:
            print(f"BAL101 {signal['neighbor']}/{signal['metric']}：当前{signal['current']}，"
                  f"相邻{signal['adjacent']}；仅提示负担对照，不按比例自动拆节或判不合格")
        for candidate in current["naming_candidates"]:
            print(f"NAM101 L{candidate['line']} `{candidate['name']}`：{candidate['characters']}字符，出现{candidate['occurrences']}次；辅助提示：人工复核所有名称是否易懂、符合实际作用，再考虑是否缩短；不按长度自动判错")
        if args.report:
            report = current
            if args.carry_from:
                old = json.loads(args.carry_from.read_text(encoding="utf-8-sig"))
                report, stats = carry_teaching(old, current, text, VERSION)
                print(carry_summary(stats))
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(report, output, ensure_ascii=False, indent=2)
                output.write("\n")
        if args.scan_only:
            print(f"草稿级：教学项 {len(current['items'])} 项及跨课节分配未复核；"
                  "退出码 0 不表示教学交付通过，不能作为整篇交付依据。")
            return 0
        saved = json.loads(args.review.read_text(encoding="utf-8-sig")) if args.review else None
        errors = review_errors(current, saved, text)
        for error in errors:
            print(error)
        if not errors:
            print("教学与跨课节负担复核记录完整且对应当前材料；不保证教学判断正确或真实新手能看懂。")
        return int(bool(errors))
    except (OSError, ValueError) as error:
        print(f"教学检查失败：{error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
