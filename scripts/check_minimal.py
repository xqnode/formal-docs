#!/usr/bin/env python3
"""Bounded candidates and a source-bound manual gate; never edits or executes inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

if __package__:
    from .carry import carry_minimal, summary as carry_summary
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from carry import carry_minimal, summary as carry_summary

VERSION = "minimal-implementation/1"
RULES = {
    "MIN101": "程序化校验：核对是否重复入口已经完成的同一规则，并覆盖真实内部调用路径",
    "MIN102": "请求序号防御：核对是否存在需要处理的响应乱序及更简单的交互方案",
    "MIN103": "宽泛捕获后吞错/返回默认值：核对失败语义是否被改变以及处理层归属",
    "MIN104": "为未确定的未来需求提前预留：核对当前调用方和作者已确定的范围",
}
GENERIC = {"已检查", "通过", "没问题", "需要", "企业级", "企业级需要", "更安全", "最佳实践", "规范要求", "防御性编程", "为了扩展性", "生产需要"}
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def source_lines(path, text):
    """Yield (line, text, is_code); skip Markdown raw-output/config fences."""
    if path.suffix.lower() not in {".md", ".markdown"}:
        return [(i, line, True) for i, line in enumerate(text.splitlines(), 1)]
    code = None
    marker = None
    result = []
    for i, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if match:
            if marker is None:
                marker = match[1]
                code = match[2].strip().lower().split(" ")[0] in {"java", "python", "py", "python3", "vue", "js", "javascript", "ts", "typescript", "tsx", "jsx"}
            elif match[1][0] == marker[0] and len(match[1]) >= len(marker):
                marker = None
                code = None
            continue
        if marker is None or code:
            result.append((i, line, bool(code)))
    return result


def exception_body(lines, index):
    """Bound the small swallowing heuristic to the actual catch/except body."""
    _, header, _ = lines[index]
    python = bool(re.search(r"\bexcept\s", header))
    if python:
        indent = len(header) - len(header.lstrip())
        body = [header.split(":", 1)[1]]
        for _, value, code in lines[index + 1:index + 7]:
            if not code:
                break
            if not value.strip():
                continue
            if len(value) - len(value.lstrip()) <= indent:
                break
            body.append(value)
        return "\n".join(body)
    body, depth, started = [], 0, False
    for _, value, code in lines[index:index + 7]:
        if not code:
            break
        if not started:
            if "{" not in value:
                continue
            value = value.split("{", 1)[1]
            depth, started = 1, True
        kept = []
        for char in value:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            if depth == 0:
                break
            kept.append(char)
        body.append("".join(kept))
        if depth == 0:
            break
    return "\n".join(body)


def candidates(path, text):
    lines = source_lines(path, text)
    code_text = "\n".join(line for _, line, is_code in lines if is_code)
    ordering = bool(re.search(r"(?:let|const)\s+(?:latestRequest|requestVersion|requestSequence)\s*=", code_text)
                    and re.search(r"requestId\s*(?:!==|===|!=|==)\s*(?:latestRequest|requestVersion|requestSequence)", code_text))
    found = []
    for index, (number, line, is_code) in enumerate(lines):
        executable = is_code and not line.lstrip().startswith(("#", "//", "*"))
        rule = None
        if executable and re.search(r"\b\w*validator\.validate\s*\(|\b\w+\.model_validate\s*\(", line, re.I):
            rule = "MIN101"
        elif executable and ordering and re.search(r"(?:let|const)\s+(?:latestRequest|requestVersion|requestSequence)\s*=", line):
            rule = "MIN102"
        elif executable and re.search(r"\bexcept\s+(?:Exception|BaseException)(?:\s+as\s+\w+)?\s*:|\bcatch\s*\(\s*(?:Exception|Throwable)\s+\w+\s*\)", line):
            tail = exception_body(lines, index)
            if re.search(r"\breturn\s+(?:None|null|\[\]|\{\})\s*(?:;|$)|\bpass\s*$", tail, re.M):
                rule = "MIN103"
        elif re.search(r"提前(?:预留|抽象)|兼容未来|为(?:未来|后续).*预留|future[- ]proof", line, re.I) and not re.search(r"不要|不为|无需|避免|禁止", line):
            rule = "MIN104"
        if rule:
            identity = f"{path.as_posix()}:{number}:{rule}:{line.strip()}"
            found.append({"id": digest(identity)[:16], "rule": rule, "file": str(path), "line": number, "quote": line, "description": RULES[rule]})
    return found


def analyze(paths):
    files = sorted({Path(path).resolve() for path in paths}, key=str)
    if not files:
        raise ValueError("必须明确提供本次有关文件，不能用空输入宣称检查通过")
    documents, items = [], []
    for path in files:
        if not path.is_file():
            raise ValueError(f"输入必须是文件：{path}")
        text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        documents.append({"path": str(path), "sha256": digest(text)})
        items.extend(candidates(path, text))
    return {"detector": VERSION, "documents": documents, "candidates": items}


def template(current):
    return {**current, "review": {item["id"]: {"decision": "pending", "purpose": "", "simpler_option": "", "reason": ""} for item in current["candidates"]}}


def specific(value):
    if not isinstance(value, str):
        return False
    normalized = re.sub(r"[\s，。！？、：:,.!?；;]", "", value)
    for phrase in sorted(GENERIC | {"为了", "并且", "以及", "遵循", "确保", "和"}, key=len, reverse=True):
        normalized = normalized.replace(phrase, "")
    return bool(normalized)


def review_errors(current, saved):
    if saved is None:
        return ["MIG001 存在待判断候选；须删除无必要实现后重扫，或提交具体保留依据"] if current["candidates"] else []
    if not isinstance(saved, dict) or any(saved.get(key) != current[key] for key in ("detector", "documents", "candidates")):
        return ["MIG002 报告版本、输入文件集合、正文哈希或候选已变化，请重新扫描受影响内容"]
    reviews = saved.get("review")
    expected = {item["id"] for item in current["candidates"]}
    if not isinstance(reviews, dict) or set(reviews) != expected:
        return ["MIG003 复核记录必须逐项对应全部当前候选，不得缺失、增补或删除候选"]
    errors = []
    for item in current["candidates"]:
        entry = reviews[item["id"]]
        if not isinstance(entry, dict) or entry.get("decision") != "retain":
            errors.append(f"MIG004 {item['id']} 仍未处理；不能将待决定或未落实的删除记作已完成")
        elif any(re.search(r"待确认|尚未确定|以后删除|计划删除|准备删除|awaiting_author|\bpending\b", str(entry.get(key, "")), re.I) for key in ("purpose", "simpler_option", "reason")):
            errors.append(f"MIG004 {item['id']} 理由仍有未落实的取舍，不能标为retain")
        elif not all(specific(entry.get(key)) for key in ("purpose", "simpler_option", "reason")):
            errors.append(f"MIG005 {item['id']} 需说明当前用途、较简单方案及保留原因，不能只写企业级或更安全")
    return errors


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="最小实现复核：候选不自动等于过度设计")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--scan-only", "--draft", dest="scan_only", action="store_true",
                        help="草稿级：只列候选，不执行复核闸门；不能作为整篇交付依据")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--report", type=Path)
    group.add_argument("--review", type=Path)
    parser.add_argument("--carry-from", type=Path, help="从旧报告迁移仍有效的判断到 --report 指定的新报告")
    args = parser.parse_args(argv)
    if args.scan_only and args.review:
        parser.error("扫描模式不执行复核闸门，不能与--review合用")
    if args.carry_from and not args.report:
        parser.error("--carry-from 需要同时用 --report 指定新报告文件")
    try:
        current = analyze(args.files)
        for item in current["candidates"]:
            print(f"WARN {item['rule']} {item['file']}:{item['line']} {item['description']} id={item['id']}")
        if args.report:
            report = template(current)
            if args.carry_from:
                old = json.loads(args.carry_from.read_text(encoding="utf-8-sig"))
                report, stats = carry_minimal(old, report, VERSION)
                print(carry_summary(stats))
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(report, output, ensure_ascii=False, indent=2)
                output.write("\n")
        if args.scan_only:
            print(f"草稿级：最小实现候选 {len(current['candidates'])} 项未复核；"
                  "退出码0不表示候选已处理，不能作为整篇交付依据。")
            return 0
        saved = json.loads(args.review.read_text(encoding="utf-8-sig")) if args.review else None
        errors = review_errors(current, saved)
        for error in errors:
            print("ERROR", error)
        if not errors:
            print("已执行候选闸门；仅证明可识别候选已处理，不证明不存在过度设计或安全问题。")
        return int(bool(errors))
    except (OSError, ValueError, TypeError) as error:
        print(f"ERROR MIG000 {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
