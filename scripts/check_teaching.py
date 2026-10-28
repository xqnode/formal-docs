"""Review obligations for beginner tutorials, not automatic judgments of pedagogy."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import sys

if __package__:
    from .check_notes import markdown_lines
    from .reading_burden import complete_evidence, digest, generic_judgment, normalized_source, sections_from
else:
    from check_notes import markdown_lines
    from reading_burden import complete_evidence, digest, generic_judgment, normalized_source, sections_from

VERSION = "beginner-reasoning/2"
DIMENSIONS = {
    "lesson": ("learning_purpose", "scanability", "prior_knowledge", "input_output", "walkthrough", "design_bridge"),
    "diagram": ("purpose", "steps_and_edges"),
    "schema": ("field_need", "structure_choice"),
}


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


def analyze(path):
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
    return {"detector": VERSION, "path": str(path.resolve()),
            "source_sha256": digest(text), "items": items}, text


def review_errors(current, saved, text):
    if not isinstance(saved, dict) or saved.get("detector") != VERSION:
        return ["TDG001 缺少当前检测器版本的教学复核记录"]
    if any(saved.get(key) != current[key] for key in ("path", "source_sha256")):
        return ["TDG002 文稿或路径已变化，请重新扫描并复核"]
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
    return errors


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="新手课程教学推导复核；只查记录，不判断是否真的讲懂")
    parser.add_argument("file", type=Path)
    parser.add_argument("--scan-only", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--report", type=Path, help="创建待复核 JSON，拒绝覆盖")
    group.add_argument("--review", type=Path)
    args = parser.parse_args()
    if args.scan_only and args.review:
        parser.error("扫描模式不能验证复核记录")
    try:
        current, text = analyze(args.file)
        if args.report:
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(current, output, ensure_ascii=False, indent=2)
                output.write("\n")
        if args.scan_only:
            print(f"仅扫描：{len(current['items'])} 项待复核，退出码 0 不表示教学交付通过。")
            return 0
        saved = json.loads(args.review.read_text(encoding="utf-8-sig")) if args.review else None
        errors = review_errors(current, saved, text)
        for error in errors:
            print(error)
        if not errors:
            print("教学复核记录完整且对应当前文稿；不保证推导正确或真实新手能看懂。")
        return int(bool(errors))
    except (OSError, ValueError) as error:
        print(f"教学检查失败：{error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
