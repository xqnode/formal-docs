"""Structural review obligations cannot be satisfied by causal keywords."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.check_teaching import analyze, review_errors, schema_names

TEXT = '''## 1. 目标与过程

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


class TeachingReasoningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "note.md"
        self.path.write_text(TEXT, encoding="utf-8")
        self.current, self.text = analyze(self.path)

    def accepted(self):
        saved = copy.deepcopy(self.current)
        saved["course_balance"]["review"] = {
            "status": "not_applicable",
            "applicability": {
                "rationale": "独立演练岗位方向的数据交接，没有系列课节或相邻课程材料",
                "evidence": [{"document": "current", "line": 5, "quote": TEXT.splitlines()[4]}],
            },
        }
        evidence = {"learning_purpose": 3, "scanability": 3, "prior_knowledge": 3, "input_output": 5, "walkthrough": 7,
                    "design_bridge": 9, "purpose": 5, "steps_and_edges": 9,
                    "field_need": 18, "structure_choice": 20, "naming_readability": 18, "naming_semantics": 18}
        for item in saved["items"]:
            item["review"]["status"] = "reviewed"
            for key, judgment in item["review"].items():
                if key == "status":
                    continue
                line = evidence[key]
                judgment.update(rationale=f"此处用具体岗位数据解释 {key} 所需的信息及后续用途",
                                evidence={"line": line, "quote": TEXT.splitlines()[line - 1]})
        return saved

    def test_good_explanations_still_require_review(self):
        self.assertEqual([x["kind"] for x in self.current["items"]], ["lesson", "diagram", "schema"])
        self.assertTrue(review_errors(self.current, None, self.text))

    def test_pending_report_does_not_pass(self):
        self.assertTrue(review_errors(self.current, self.current, self.text))

    def test_specific_current_review_passes(self):
        self.assertEqual(review_errors(self.current, self.accepted(), self.text), [])

    def test_keywords_do_not_waive_obligations(self):
        self.path.write_text(TEXT.replace("状态需要", "因为所以为什么。状态需要"), encoding="utf-8")
        current, text = analyze(self.path)
        self.assertTrue(review_errors(current, None, text))

    def test_changed_text_invalidates_review(self):
        self.path.write_text(TEXT + "\n补充结果。", encoding="utf-8")
        current, text = analyze(self.path)
        self.assertIn("TDG002", review_errors(current, self.accepted(), text)[0])

    def test_cannot_remove_candidate(self):
        saved = self.accepted()
        saved["items"].pop()
        self.assertIn("TDG003", review_errors(self.current, saved, self.text)[0])

    def test_generic_reason_fails(self):
        saved = self.accepted()
        saved["items"][0]["review"]["walkthrough"]["rationale"] = "已检查"
        self.assertTrue(review_errors(self.current, saved, self.text))

    def test_title_is_not_evidence(self):
        saved = self.accepted()
        saved["items"][0]["review"]["walkthrough"]["evidence"] = {"line": 1, "quote": TEXT.splitlines()[0]}
        self.assertTrue(review_errors(self.current, saved, self.text))

    def test_wrong_quote_and_boolean_line_fail(self):
        for evidence in ({"line": 7, "quote": "捏造的推导"}, {"line": True, "quote": "目标"}):
            saved = self.accepted()
            saved["items"][0]["review"]["walkthrough"]["evidence"] = evidence
            self.assertTrue(review_errors(self.current, saved, self.text))

    def test_code_definition_is_not_design_reason_evidence(self):
        saved = self.accepted()
        line = next(i for i, text in enumerate(TEXT.splitlines(), 1) if text == "    direction: str")
        saved["items"][-1]["review"]["field_need"]["evidence"] = {"line": line, "quote": TEXT.splitlines()[line - 1]}
        self.assertTrue(review_errors(self.current, saved, self.text))

    def test_basic_function_is_not_schema(self):
        self.assertEqual(schema_names("def run():\n    return 1"), [])

    def test_supported_schema_forms(self):
        for source in ("class A(typing.TypedDict): pass", "class A(BaseModel): pass", "@dataclass\nclass A: pass"):
            self.assertEqual(schema_names(source), ["A"])

    def test_all_python_labels_nominate_schema(self):
        for language in ("python", "py", "python3"):
            self.path.write_text(TEXT.replace("```python", "```" + language), encoding="utf-8")
            current, _ = analyze(self.path)
            self.assertEqual([item["kind"] for item in current["items"]], ["lesson", "diagram", "schema"])

    def test_purpose_and_scanability_cannot_be_omitted(self):
        for key in ("learning_purpose", "scanability"):
            saved = self.accepted()
            del saved["items"][0]["review"][key]
            self.assertTrue(review_errors(self.current, saved, self.text))

    def test_naming_review_is_required_even_without_long_names(self):
        saved = self.accepted()
        del saved["items"][0]["review"]["naming_readability"]
        self.assertTrue(any("naming_readability" in error for error in review_errors(self.current, saved, self.text)))

    def test_semantic_naming_review_is_required_even_without_candidates(self):
        self.assertEqual(self.current["naming_candidates"], [])
        saved = self.accepted()
        del saved["items"][0]["review"]["naming_semantics"]
        self.assertTrue(any("naming_semantics" in error for error in review_errors(self.current, saved, self.text)))

    def test_repeated_long_own_name_is_only_a_candidate(self):
        text = TEXT.replace("direction", "responsibilities") + "\n`responsibilities` 是职责列表，后续读取 `responsibilities`。\n"
        self.path.write_text(text, encoding="utf-8")
        current, _ = analyze(self.path)
        self.assertEqual([item["name"] for item in current["naming_candidates"]], ["responsibilities"])
        self.assertEqual(current["naming_candidates"][0]["rule"], "NAM101")

    def test_external_calls_and_output_do_not_nominate_names(self):
        text = TEXT + '\n```python\nmodel.with_structured_output()\nmodel.with_structured_output()\nmodel.with_structured_output()\nmodel.with_structured_output()\n```\n```text\nresponsibilities responsibilities responsibilities responsibilities\n```\n'
        self.path.write_text(text, encoding="utf-8")
        current, _ = analyze(self.path)
        self.assertEqual(current["naming_candidates"], [])

    def test_short_own_names_do_not_hide_the_manual_review(self):
        self.path.write_text(TEXT.replace("direction", "duties"), encoding="utf-8")
        current, _ = analyze(self.path)
        self.assertEqual(current["naming_candidates"], [])
        self.assertIn("naming_readability", current["items"][0]["review"])

    def test_cannot_remove_naming_candidates(self):
        saved = self.accepted()
        del saved["naming_candidates"]
        self.assertTrue(any("TDG008" in error for error in review_errors(self.current, saved, self.text)))

    def test_previous_section_can_justify_later_complete_code(self):
        self.path.write_text(TEXT + '\n## 3. 完整实现\n\n```python3\nclass State(TypedDict):\n    direction: str\n```\n', encoding="utf-8")
        current, text = analyze(self.path)
        saved = copy.deepcopy(current)
        prior = self.accepted()
        saved["course_balance"]["review"] = prior["course_balance"]["review"]
        saved["items"][:-1] = prior["items"]
        review = saved["items"][-1]["review"]
        review["status"] = "reviewed"
        for key, line in (("field_need", 18), ("structure_choice", 20)):
            review[key] = {"rationale": "沿用前文对状态数据交接的具体推导，无须重复解释",
                           "association": "前文说明的 direction 就是此处完整 State 中的同一字段及读取用途",
                           "evidence": {"line": line, "quote": text.splitlines()[line - 1]}}
        self.assertEqual(review_errors(current, saved, text), [])
        review["field_need"]["association"] = ""
        self.assertTrue(any("TDG007" in error for error in review_errors(current, saved, text)))

    def test_later_explanation_cannot_justify_earlier_diagram(self):
        saved = self.accepted()
        saved["items"][1]["review"]["purpose"]["evidence"] = {"line": 18, "quote": TEXT.splitlines()[17]}
        self.assertTrue(any("TDG006" in error for error in review_errors(self.current, saved, self.text)))

    def test_old_detector_record_is_rejected(self):
        saved = self.accepted()
        saved["detector"] = "beginner-reasoning/1"
        self.assertTrue(any("TDG001" in error for error in review_errors(self.current, saved, self.text)))

    def test_output_and_comments_do_not_create_schema(self):
        self.path.write_text('## 输出\n\n```text\nclass State(TypedDict): pass\n```\n<!-- ```mermaid -->\n', encoding="utf-8")
        current, _ = analyze(self.path)
        self.assertEqual([x["kind"] for x in current["items"]], ["lesson"])

    def test_cli_scan_is_diagnostic_and_refuses_overwrite(self):
        script = Path(__file__).resolve().parents[1] / "scripts/check_teaching.py"
        report = Path(self.temp.name) / "review.json"
        args = [sys.executable, str(script), str(self.path), "--scan-only", "--report", str(report)]
        first = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("不表示", first.stdout)
        original = report.read_bytes()
        self.assertNotEqual(subprocess.run(args, capture_output=True).returncode, 0)
        self.assertEqual(report.read_bytes(), original)
        pending = subprocess.run([sys.executable, str(script), str(self.path), "--review", str(report)], capture_output=True)
        self.assertNotEqual(pending.returncode, 0)

    def test_cli_validates_completed_review(self):
        script = Path(__file__).resolve().parents[1] / "scripts/check_teaching.py"
        report = Path(self.temp.name) / "review.json"
        report.write_text(json.dumps(self.accepted(), ensure_ascii=False), encoding="utf-8")
        run = subprocess.run([sys.executable, str(script), str(self.path), "--review", str(report)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
