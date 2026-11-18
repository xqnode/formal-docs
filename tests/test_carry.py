"""Carrying finished judgments must never bypass the gates that check them."""
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from scripts import check_minimal as minimal_gate
from scripts.carry import CarryError, carry_minimal, carry_reading, relocate, summary
from scripts.check_notes import markdown_lines
from scripts.reading_burden import document_report, normalized_source, report_template
from scripts.reading_burden import review_errors as reading_errors
from scripts.carry import carry_teaching
from scripts.check_teaching import VERSION as TEACHING_VERSION, analyze as analyze_teaching
from scripts.check_teaching import review_errors as teaching_errors

ROOT = Path(__file__).resolve().parents[1]


class RelocateTests(unittest.TestCase):
    def test_unique_sentence_moves_to_its_line(self):
        lines = ["标题", "第一句。第二句。", "其他内容。"]
        self.assertEqual(relocate("第二句。", range(1, 4), lines), (2, None))

    def test_missing_quote_is_evidence_changed(self):
        self.assertEqual(relocate("不存在。", range(1, 3), ["甲。", "乙。"]), (None, "evidence_changed"))

    def test_repeated_quote_is_ambiguous(self):
        self.assertEqual(relocate("重复。", [1, 2], ["重复。", "重复。"]), (None, "evidence_ambiguous"))

    def test_quote_outside_allowed_lines_is_changed(self):
        self.assertEqual(relocate("第二句。", [1], ["开头。", "第二句。"]), (None, "evidence_changed"))

    def test_summary_lists_pending_reasons(self):
        text = summary({"carried": 2, "pending": [("RD101-x", "evidence_changed")]})
        self.assertIn("迁移：沿用 2 项，待重填 1 项", text)
        self.assertIn("RD101-x：evidence_changed", text)

    def test_carry_error_is_value_error(self):
        self.assertTrue(issubclass(CarryError, ValueError))


def retain_minimal(report):
    for value in report["review"].values():
        value.update(decision="retain", purpose="Service同时被HTTP和工具调用，限制提交数量",
                     simpler_option="只在Controller校验会漏掉工具调用",
                     reason="两条调用路径共享同一套DTO约束定义")
    return report


class MinimalCarryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "Service.java"
        self.path.write_text("validator.validate(request);\n", encoding="utf-8")
        self.old = retain_minimal(minimal_gate.template(minimal_gate.analyze([self.path])))

    def carry(self):
        current = minimal_gate.analyze([self.path])
        report, stats = carry_minimal(self.old, minimal_gate.template(current), minimal_gate.VERSION)
        return current, report, stats

    def test_shifted_line_keeps_judgment_and_passes_gate(self):
        self.path.write_text("// 说明调用来源\n\nvalidator.validate(request);\n", encoding="utf-8")
        current, report, stats = self.carry()
        self.assertEqual((stats["carried"], stats["pending"]), (1, []))
        self.assertEqual(minimal_gate.review_errors(current, report), [])

    def test_new_candidate_is_pending(self):
        self.path.write_text("validator.validate(request);\nother.model_validate(data);\n", encoding="utf-8")
        current, report, stats = self.carry()
        self.assertEqual(stats["carried"], 1)
        self.assertEqual([note for _, note in stats["pending"]], ["fingerprint_new"])
        self.assertTrue(any("MIG004" in error for error in minimal_gate.review_errors(current, report)))

    def test_unfinished_old_judgment_is_not_carried(self):
        self.old = minimal_gate.template(minimal_gate.analyze([self.path]))
        _, _, stats = self.carry()
        self.assertEqual([note for _, note in stats["pending"]], ["not_reviewed"])

    def test_other_detector_version_is_refused(self):
        self.old["detector"] = "minimal-implementation/0"
        with self.assertRaises(CarryError):
            self.carry()

    def test_cli_draft_and_carry(self):
        old_path = Path(self.temp.name) / "old.json"
        new_path = Path(self.temp.name) / "new.json"
        old_path.write_text(json.dumps(self.old, ensure_ascii=False), encoding="utf-8")
        self.path.write_text("// 说明调用来源\n\nvalidator.validate(request);\n", encoding="utf-8")
        script = str(ROOT / "scripts/check_minimal.py")
        run = subprocess.run([sys.executable, script, str(self.path), "--draft", "--report", str(new_path),
                              "--carry-from", str(old_path)], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("迁移：沿用 1 项，待重填 0 项", run.stdout)
        self.assertIn("草稿级", run.stdout)
        review = subprocess.run([sys.executable, script, str(self.path), "--review", str(new_path)],
                                capture_output=True, encoding="utf-8")
        self.assertEqual(review.returncode, 0, review.stdout)

    def test_cli_carry_requires_report(self):
        run = subprocess.run([sys.executable, str(ROOT / "scripts/check_minimal.py"), str(self.path),
                              "--carry-from", str(self.path)], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 2)


LONG_RECORD = "## 请求追踪\n\n完整记录用于查阅，可以按字段定位。\n\n```json\n{\n" + ",\n".join(
    f'  "field_{i}": "保存的请求值"' for i in range(32)) + "\n}\n```\n"


def accept_reading(report, text):
    lines = normalized_source(text).splitlines()
    for document in report["documents"]:
        opening = document["opening"]
        if opening["required"]:
            line = opening["evidence_lines"][0]
            evidence = {"line": line, "quote": lines[line - 1]}
            opening["review"] = {
                "status": "reviewed", "reader": "会编程、初次接触请求追踪的开发者",
                "reader_task": "按键名查阅失败请求",
                "entry": {"rationale": "从完整记录的查阅用途进入，读者先知道要按字段定位", "evidence": dict(evidence)},
                "prerequisites": {"rationale": "开头只需理解请求与字段，不依赖检索算法", "evidence": dict(evidence)},
                "transition": {"rationale": "前句说明定位方式，后面的完整JSON提供可查阅的键名", "evidence": dict(evidence)},
            }
        for index, candidate in enumerate(document["candidates"]):
            line = next(i for i in range(candidate["line"], candidate["end_line"] + 1)
                        if re.search(r"[A-Za-z0-9㐀-鿿]{2,}", lines[i - 1])
                        and not re.match(r"^\s*(?:#{1,6}\s|`{3,}|~{3,})", lines[i - 1]))
            candidate["review"] = {
                "status": "retain", "reader_task": "按字段定位失败请求的记录，而非顺序执行代码",
                "rationale": f"记录保留完整键名供复制查阅，前文已交代定位方式；候选 {index} 不要求逐行学习",
                "evidence": {"line": line, "quote": lines[line - 1]},
            }
    return report


class ReadingCarryTests(unittest.TestCase):
    def document(self, text, config=None):
        return document_report(Path("note.md"), text, markdown_lines, config or {})

    def old_report(self):
        report = accept_reading(report_template([self.document(LONG_RECORD)]), LONG_RECORD)
        self.assertEqual(reading_errors(self.document(LONG_RECORD), report, LONG_RECORD), [])
        return report

    def carry(self, text, config=None):
        document = self.document(text, config)
        report, stats = carry_reading(self.old_report(), report_template([document]),
                                      {document["path"]: normalized_source(text)})
        return document, report, stats

    def test_shifted_lines_carry_everything(self):
        text = "\n\n" + LONG_RECORD
        document, report, stats = self.carry(text)
        self.assertEqual(stats["pending"], [])
        self.assertEqual(stats["carried"], 1 + len(document["candidates"]))
        self.assertEqual(reading_errors(document, report, text), [])

    def test_changed_opening_sentence_only_resets_opening(self):
        text = LONG_RECORD.replace("可以按字段定位。", "可以按字段快速定位。")
        document, report, stats = self.carry(text)
        self.assertEqual(stats["pending"], [("opening", "evidence_changed")])
        errors = reading_errors(document, report, text)
        self.assertTrue(errors and all(error.startswith("OPG") for error in errors))

    def test_sensitivity_change_is_refused(self):
        with self.assertRaises(CarryError):
            self.carry(LONG_RECORD, {"reading_burden": {"code_lines": 10}})

    def test_cli_draft_and_reading_carry(self):
        with tempfile.TemporaryDirectory() as folder:
            note, old_path, new_path = (Path(folder) / name for name in ("note.md", "old.json", "new.json"))
            note.write_text(LONG_RECORD, encoding="utf-8")
            script = str(ROOT / "scripts/check_notes.py")
            draft = subprocess.run([sys.executable, script, str(note), "--draft", "--reading-report", str(old_path)],
                                   capture_output=True, encoding="utf-8")
            self.assertIn("草稿级", draft.stdout)
            self.assertIn("退出码 0 不表示交付已通过", draft.stdout)
            old = accept_reading(json.loads(old_path.read_text(encoding="utf-8")), LONG_RECORD)
            old_path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
            note.write_text("\n\n" + LONG_RECORD, encoding="utf-8")
            carried = subprocess.run([sys.executable, script, str(note), "--draft", "--reading-report", str(new_path),
                                      "--reading-carry-from", str(old_path)], capture_output=True, encoding="utf-8")
            self.assertIn("待重填 0 项", carried.stdout, carried.stdout + carried.stderr)
            gate = subprocess.run([sys.executable, script, str(note), "--reading-review", str(new_path)],
                                  capture_output=True, encoding="utf-8")
            self.assertNotIn("RDG", gate.stdout)
            self.assertNotIn("OPG", gate.stdout)

    def test_cli_reading_carry_requires_report(self):
        run = subprocess.run([sys.executable, str(ROOT / "scripts/check_notes.py"), str(ROOT / "SKILL.md"),
                              "--reading-carry-from", str(ROOT / "SKILL.md")], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 2)


TEACHING_TEXT = '''## 1. 目标与过程

**本节目标：在已学字典的基础上，将一步处理扩展为多步交接，能解释前一步的方向怎样交给汇总步骤。**

假设输入 Python 岗位，本节示例输出为 backend 方向，尚未比较技能。

先得到 backend，再把这个方向填入说明，最后汇总为展示结果。

步骤按数据依赖连接，后一步先要取得前一步结果，因此先判断再汇总。

```mermaid
flowchart LR
 A[判断方向] --> B[汇总]
```

## 2. 定义状态

后续汇总要使用方向，因此保存 direction 让下一步读取。

状态需要按名字读取不同属性，因此用带字段的字典描述数据。

```python
from typing import TypedDict
class State(TypedDict):
    direction: str
```
'''
TEACHING_LINES = {"learning_purpose": 3, "scanability": 3, "prior_knowledge": 3, "input_output": 5,
                  "walkthrough": 7, "design_bridge": 9, "purpose": 5, "steps_and_edges": 9,
                  "field_need": 18, "structure_choice": 20, "naming_readability": 18, "naming_semantics": 18}


def accept_teaching(current, text):
    lines = text.splitlines()
    saved = copy.deepcopy(current)
    saved["course_balance"]["review"] = {
        "status": "not_applicable",
        "applicability": {"rationale": "独立演练岗位方向的数据交接，没有系列课节或相邻课程材料",
                          "evidence": [{"document": "current", "line": 5, "quote": lines[4]}]},
    }
    for item in saved["items"]:
        item["review"]["status"] = "reviewed"
        for key, judgment in item["review"].items():
            if key == "status":
                continue
            line = TEACHING_LINES[key]
            judgment.update(rationale=f"此处用具体岗位数据解释 {key} 所需的信息及后续用途",
                            evidence={"line": line, "quote": lines[line - 1]})
    return saved


class TeachingCarryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "note.md"
        self.path.write_text(TEACHING_TEXT, encoding="utf-8")
        current, text = analyze_teaching(self.path)
        self.old = accept_teaching(current, text)
        self.assertEqual(teaching_errors(current, self.old, text), [])

    def rewrite(self, text):
        self.path.write_text(text, encoding="utf-8")
        current, text = analyze_teaching(self.path)
        report, stats = carry_teaching(self.old, current, text, TEACHING_VERSION)
        return current, text, report, stats

    def test_shifted_lines_carry_items_and_balance(self):
        current, text, report, stats = self.rewrite("\n\n" + TEACHING_TEXT)
        self.assertEqual(stats["pending"], [])
        self.assertEqual(stats["carried"], len(current["items"]) + 1)
        self.assertEqual(teaching_errors(current, report, text), [])

    def test_changed_walkthrough_only_resets_lesson(self):
        current, text, report, stats = self.rewrite(TEACHING_TEXT.replace("最后汇总为展示结果。", "最后汇总为展示文字。"))
        self.assertEqual(stats["pending"], [("lesson:1", "evidence_changed")])
        errors = teaching_errors(current, report, text)
        self.assertEqual(errors, ["TDG004 lesson:1 尚未完成逐项复核"])

    def test_changed_balance_materials_reset_whole_balance(self):
        self.old["course_balance"]["signals"] = [{"rule": "BAL101", "neighbor": "previous",
                                                  "metric": "prose_chars", "current": 1, "adjacent": 9}]
        _, _, report, stats = self.rewrite(TEACHING_TEXT)
        self.assertIn(("course_balance", "materials_changed"), stats["pending"])
        self.assertEqual(report["course_balance"]["review"]["status"], "pending")

    def test_other_detector_version_is_refused(self):
        self.old["detector"] = "beginner-reasoning/5"
        with self.assertRaises(CarryError):
            self.rewrite(TEACHING_TEXT)

    def test_cli_carry(self):
        old_path, new_path = Path(self.temp.name) / "old.json", Path(self.temp.name) / "new.json"
        old_path.write_text(json.dumps(self.old, ensure_ascii=False), encoding="utf-8")
        self.path.write_text("\n\n" + TEACHING_TEXT, encoding="utf-8")
        script = str(ROOT / "scripts/check_teaching.py")
        run = subprocess.run([sys.executable, script, str(self.path), "--draft", "--report", str(new_path),
                              "--carry-from", str(old_path)], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("待重填 0 项", run.stdout)
        self.assertIn("草稿级", run.stdout)
        review = subprocess.run([sys.executable, script, str(self.path), "--review", str(new_path)],
                                capture_output=True, encoding="utf-8")
        self.assertEqual(review.returncode, 0, review.stdout)

    def test_cli_carry_requires_report(self):
        run = subprocess.run([sys.executable, str(ROOT / "scripts/check_teaching.py"), str(self.path),
                              "--carry-from", str(self.path)], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
