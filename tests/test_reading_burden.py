"""Reading burden is a review obligation, not a word-count or image quota."""

import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from scripts.check_notes import check_file, load_rules, markdown_lines
from scripts.reading_burden import analyze, document_report, report_template, review_errors


LONG_RECORD = "## 请求追踪\n\n完整记录用于查阅，可以按字段定位。\n\n```json\n{\n" + ",\n".join(
    f'  "field_{i}": "保存的请求值"' for i in range(32)
) + "\n}\n```\n"
NUMERIC = ("## 温度\n\n固定候选打分，对比温度从 1.0 到 0.2 时概率如何变化。\n\n"
           "```python\nvalues = [1.0, 0.2, 0.53, 0.92]\n```\n")
STATE = ("## 证据变化\n\n原文包含完整退款条件。\n\n"
         "解析后的片段仍保留了条件，候选已召回。\n\n"
         "组装最终上下文时截断了条件，应对比输入与输出。\n")


def fill_opening(report, text):
    for document in report["documents"]:
        if not document["opening"]["required"]:
            continue
        line = document["opening"]["evidence_lines"][0]
        evidence = {"line": line, "quote": text.splitlines()[line - 1]}
        document["opening"]["review"] = {
            "status": "reviewed", "reader": "会编程、初次接触请求追踪的开发者",
            "reader_task": "按键名查阅失败请求",
            "entry": {"rationale": "从完整记录的查阅用途进入，读者先知道要按字段定位", "evidence": evidence},
            "prerequisites": {"rationale": "开头只需理解请求与字段，不依赖检索算法", "evidence": evidence},
            "transition": {"rationale": "前句说明定位方式，后面的完整JSON提供可查阅的键名", "evidence": evidence},
        }


class ReadingBurdenTests(unittest.TestCase):
    def scan(self, text, config=None):
        return analyze(text, markdown_lines, config)

    def document(self, text=LONG_RECORD):
        return document_report(Path("note.md"), text, markdown_lines, {})

    def accepted(self, text=LONG_RECORD):
        document = self.document(text)
        report = report_template([document])
        fill_opening(report, text)
        lines = text.splitlines()
        for index, candidate in enumerate(report["documents"][0]["candidates"]):
            line = next(i for i in range(candidate["line"], candidate["end_line"] + 1)
                        if re.search(r"[A-Za-z0-9\u3400-\u9fff]{2,}", lines[i - 1])
                        and not re.match(r"^\s*(?:#{1,6}\s|`{3,}|~{3,})", lines[i - 1]))
            candidate["review"] = {
                "status": "retain", "reader_task": "按字段定位失败请求的记录，而非顺序执行代码",
                "rationale": f"记录保留完整键名供复制查阅，前文已交代定位方式；候选 {index} 不要求逐行学习",
                "evidence": {"line": line, "quote": lines[line - 1]},
            }
        return document, report

    def test_short_prose_without_image_has_no_review_obligation(self):
        self.assertEqual(self.scan("## 判断\n\n先核对请求是否包含证据，再决定改哪一层。\n")["candidates"], [])

    def test_long_single_paragraph_is_not_automatically_a_quality_failure(self):
        result = self.scan("## 引文说明\n\n" + "这是连续解释。" * 200)
        self.assertEqual(result["candidates"], [])

    def test_dense_run_needs_multiple_paragraphs_and_reports_its_position(self):
        text = "## 机制\n\n" + "\n\n".join("连续解释机制与条件。" * 30 for _ in range(4))
        candidate = self.scan(text)["candidates"][0]
        self.assertEqual(candidate["rule"], "RD101")
        self.assertEqual(candidate["line"], 3)
        self.assertIn("不要求加图", candidate["reason"])

    def test_table_breaks_dense_prose_run(self):
        paragraph = "解释机制与适用条件。" * 35
        text = "## 说明\n\n" + "\n\n".join([paragraph, paragraph,
            "| 现象 | 判断 |\n| --- | --- |\n| A | B |", paragraph, paragraph])
        self.assertNotIn("RD101", [c["rule"] for c in self.scan(text)["candidates"]])

    def test_long_json_is_reviewable_and_not_a_mandatory_rewrite(self):
        result = self.scan(LONG_RECORD)
        self.assertEqual([c["rule"] for c in result["candidates"]], ["RD102"])
        doc, report = self.accepted()
        self.assertEqual(review_errors(doc, report, LONG_RECORD), [])

    def test_indented_code_is_also_reviewed(self):
        text = "## 记录\n\n" + "\n".join(f"    field_{i} = {i}" for i in range(32))
        self.assertEqual([c["rule"] for c in self.scan(text)["candidates"]], ["RD102"])

    def test_numeric_comparison_detects_formula_section(self):
        self.assertEqual([c["rule"] for c in self.scan(NUMERIC)["candidates"]], ["RD104"])

    def test_score_incentive_comparison_is_reviewed(self):
        text = "## 评分\n\n答对得 1 分，答错和不知道得 0 分，猜测的期望得分高于弃答。\n"
        self.assertEqual(self.scan(text)["candidates"][0]["rule"], "RD104")

    def test_json_identifiers_are_not_a_numeric_comparison(self):
        text = '## 追踪\n\n比较原文和最终上下文。\n\n```json\n{"rank":1,"temperature":0,"id":"D3"}\n```\n'
        self.assertEqual(self.scan(text)["candidates"], [])

    def test_state_change_can_need_review_without_length_threshold(self):
        self.assertIn("RD103", [c["rule"] for c in self.scan(STATE)["candidates"]])

    def test_short_opening_is_not_a_full_state_walkthrough(self):
        text = "原文、候选和最终上下文需要比较，检查证据在哪一步丢失。\n\n先保存失败请求。\n"
        self.assertEqual(self.scan(text)["candidates"], [])

    def test_local_graph_supports_state_explanation_but_not_long_code(self):
        text = STATE + "\n```mermaid\nflowchart TD\n A-->B\n```\n" + LONG_RECORD.split("\n\n", 2)[2]
        rules = [c["rule"] for c in self.scan(text)["candidates"]]
        self.assertNotIn("RD103", rules)
        self.assertIn("RD102", rules)

    def test_graph_in_another_section_does_not_waive_comparison(self):
        text = "## 概览\n\n```mermaid\nflowchart TD\n A-->B\n```\n\n" + NUMERIC
        self.assertIn("RD104", [c["rule"] for c in self.scan(text)["candidates"]])

    def test_table_is_valid_comparison_support(self):
        text = NUMERIC + "\n| 温度 | 概率 |\n| --- | --- |\n| 1.0 | 53% |\n| 0.2 | 92% |\n"
        self.assertNotIn("RD104", [c["rule"] for c in self.scan(text)["candidates"]])

    def test_comment_and_frontmatter_are_not_reading_content(self):
        text = "---\ntitle: 温度 1.0 与 0.2 对比概率变化\n---\n\n<!--\n" + NUMERIC + "\n-->\n\n## 概念\n\n简短说明。\n"
        self.assertEqual(self.scan(text)["candidates"], [])

    def test_fenced_examples_cannot_inject_headings_or_graph_support(self):
        text = "## 示例\n\n````markdown\n## 不是正文标题\n```mermaid\nA-->B\n```\n````\n"
        result = self.scan(text)
        self.assertEqual(len(result["sections"]), 1)
        self.assertEqual(result["sections"][0]["visuals"], 0)

    def test_quote_heading_does_not_split_sections(self):
        self.assertEqual(len(self.scan("## 正文\n\n> ## 引用标题\n> 原话。\n")["sections"]), 1)

    def test_sensitivity_changes_candidates_not_quality(self):
        self.assertEqual(self.scan(LONG_RECORD, {"reading_burden": {"code_lines": 80}})["candidates"], [])
        for value in (False, [], {"enabled": False}, {"code_lines": True}, {"code_lines": 0}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.scan(LONG_RECORD, {"reading_burden": value})

    def test_line_endings_do_not_invalidate_equivalent_source(self):
        self.assertEqual(self.document()["source_sha256"], self.document(LONG_RECORD.replace("\n", "\r\n"))["source_sha256"])

    def test_missing_review_blocks_candidate(self):
        self.assertIn("RDG001", review_errors(self.document(), None, LONG_RECORD)[0])

    def test_pending_revise_and_defer_never_pass(self):
        doc, report = self.accepted()
        for status in ("pending", "revise", "defer", "resolved", "unknown"):
            with self.subTest(status=status):
                modified = copy.deepcopy(report)
                modified["documents"][0]["candidates"][0]["review"]["status"] = status
                self.assertTrue(review_errors(doc, modified, LONG_RECORD))

    def test_generic_or_empty_reasons_do_not_count_as_review(self):
        doc, report = self.accepted()
        for key in ("reader_task", "rationale"):
            for value in ("", "已检查", "无需配图。", "同上", [], None):
                modified = copy.deepcopy(report)
                modified["documents"][0]["candidates"][0]["review"][key] = value
                self.assertTrue(review_errors(doc, modified, LONG_RECORD), (key, value))

    def test_evidence_must_match_current_candidate_span(self):
        doc, report = self.accepted()
        for evidence in ({"line": 1, "quote": "不在原文的证据"}, {"line": 1, "quote": "## 请求追踪"},
                         {"line": True, "quote": "## 请求追踪"}, {"line": 5, "quote": ""},
                         {"line": 6, "quote": "{"}, {"line": 5, "quote": "json"}, None):
            modified = copy.deepcopy(report)
            modified["documents"][0]["candidates"][0]["review"]["evidence"] = evidence
            self.assertTrue(review_errors(doc, modified, LONG_RECORD))

    def test_deleting_or_duplicating_candidates_cannot_waive_them(self):
        doc, report = self.accepted()
        for records in ([], report["documents"][0]["candidates"] * 2, [{"id": "unknown"}], [None]):
            modified = copy.deepcopy(report)
            modified["documents"][0]["candidates"] = records
            self.assertTrue(review_errors(doc, modified, LONG_RECORD))

    def test_changed_source_invalidates_review_even_if_candidate_stays(self):
        _, report = self.accepted()
        changed = LONG_RECORD + "\n新增说明。\n"
        self.assertIn("RDG003", review_errors(self.document(changed), report, changed)[0])

    def test_changed_sensitivity_invalidates_review(self):
        _, report = self.accepted()
        doc = document_report(Path("note.md"), LONG_RECORD, markdown_lines, {"reading_burden": {"code_lines": 29}})
        self.assertIn("RDG003", review_errors(doc, report, LONG_RECORD)[0])

    def test_detector_upgrade_invalidates_previous_version_reviews(self):
        doc, report = self.accepted()
        report["detector"] = "reading-burden/1"
        self.assertIn("RDG003", review_errors(doc, report, LONG_RECORD)[0])

    def test_wrong_document_or_detector_or_schema_cannot_pass(self):
        doc, report = self.accepted()
        for key, value in (("detector", "old"), ("schema_version", 9), ("schema_version", True), ("documents", []), ("documents", {})):
            modified = copy.deepcopy(report)
            modified[key] = value
            self.assertTrue(review_errors(doc, modified, LONG_RECORD))

    def test_duplicate_document_cannot_hide_incomplete_review(self):
        doc, report = self.accepted()
        report["documents"] *= 2
        self.assertTrue(review_errors(doc, report, LONG_RECORD))

    def test_blanket_reason_cannot_be_reused_for_multiple_candidates(self):
        text = NUMERIC + LONG_RECORD
        doc, report = self.accepted(text)
        records = report["documents"][0]["candidates"]
        records[1]["review"]["rationale"] = records[0]["review"]["rationale"]
        self.assertTrue(review_errors(doc, report, text))

    def test_templates_do_not_mutate_analysis_or_self_approve(self):
        doc = self.document()
        report = report_template([doc])
        self.assertNotIn("review", doc["candidates"][0])
        self.assertEqual(report["documents"][0]["candidates"][0]["review"]["status"], "pending")

    def test_combined_generic_judgments_do_not_count_as_reasons(self):
        doc, report = self.accepted()
        for value in ("已检查，无需配图。", "已复核；符合要求，因此保留原样。", "OK, no problem",
                      "「已检查」，并且「无需修改」。", "已检查无需配图"):
            with self.subTest(value=value):
                changed = copy.deepcopy(report)
                changed["documents"][0]["candidates"][0]["review"]["rationale"] = value
                self.assertTrue(review_errors(doc, changed, LONG_RECORD))

    def test_reading_the_article_is_not_a_specific_reader_task(self):
        doc, report = self.accepted()
        report["documents"][0]["candidates"][0]["review"]["reader_task"] = "阅读本文"
        self.assertTrue(review_errors(doc, report, LONG_RECORD))

    def test_concrete_short_reasons_and_generic_prefixes_can_pass(self):
        doc, report = self.accepted()
        review = report["documents"][0]["candidates"][0]["review"]
        review["reader_task"] = "核对字段"
        for reason in ("按字段查阅", "已检查，完整键名用于复制查阅，不要求逐行执行"):
            with self.subTest(reason=reason):
                review["rationale"] = reason
                self.assertEqual(review_errors(doc, report, LONG_RECORD), [])

    def test_evidence_cannot_be_an_arbitrary_substring(self):
        doc, report = self.accepted()
        for quote in ("保存", "保存的请求值", '"field_0"'):
            with self.subTest(quote=quote):
                report["documents"][0]["candidates"][0]["review"]["evidence"] = {"line": 7, "quote": quote}
                self.assertTrue(review_errors(doc, report, LONG_RECORD))

    def test_complete_sentence_can_locate_evidence_inside_a_paragraph(self):
        text = "## 温度\n\n固定温度从 1.0 到 0.2，对比概率变化。先观察概率分布，再核对事实。\n"
        doc, report = self.accepted(text)
        review = report["documents"][0]["candidates"][0]["review"]
        review["evidence"] = {"line": 3, "quote": "先观察概率分布，再核对事实。"}
        self.assertEqual(review_errors(doc, report, text), [])

    def test_same_reason_with_different_punctuation_is_still_a_duplicate(self):
        text = NUMERIC + LONG_RECORD
        doc, report = self.accepted(text)
        reviews = [c["review"] for c in report["documents"][0]["candidates"]]
        reviews[0]["rationale"] = "保留完整键名，供查阅。"
        reviews[1]["rationale"] = "保留完整键名, 供查阅!"
        self.assertTrue(review_errors(doc, report, text))

    def test_literal_and_escaped_image_syntax_cannot_waive_candidates(self):
        variants = [
            '`![图解](example.png)`', '``![图解](example.png)``',
            '``含 ` 的代码 ![图解](example.png)``', r'\![图解](example.png)',
            r'\\\![图解](example.png)', r'!\[图解](example.png)',
            '![图解](not a valid destination)',
        ]
        for text, rule in ((NUMERIC, "RD104"), (STATE, "RD103")):
            for image in variants:
                with self.subTest(rule=rule, image=image):
                    result = self.scan(text + "\n语法示例：" + image + "。\n")
                    self.assertEqual(result["sections"][0]["visuals"], 0)
                    self.assertIn(rule, [c["rule"] for c in result["candidates"]])

    def test_real_image_after_literal_or_even_backslashes_is_still_support(self):
        variants = [
            '![实际图解](example.png)',
            '`![语法](fake.png)` 与 ![实际图解](real.png)',
            r'\\![实际图解](example.png)',
            '`未闭合的反引号 ![实际图解](example.png)',
            '![实际图解](example.png "说明")',
            r'![实际图解](path\(1\).png)',
        ]
        for image in variants:
            with self.subTest(image=image):
                result = self.scan(NUMERIC + "\n" + image + "\n")
                self.assertEqual(result["sections"][0]["visuals"], 1)
                self.assertNotIn("RD104", [c["rule"] for c in result["candidates"]])

    def test_indented_code_with_internal_blank_lines_is_one_reading_block(self):
        for blank in ("", "    ", "\t"):
            chunks = ["\n".join(f"    field_{i} = {i}" for i in range(start, start + 10))
                      for start in range(0, 40, 10)]
            text = "## 记录\n\n" + ("\n" + blank + "\n").join(chunks)
            with self.subTest(blank=repr(blank)):
                result = self.scan(text)
                candidates = [c for c in result["candidates"] if c["rule"] == "RD102"]
                self.assertEqual(len(candidates), 1)
                self.assertEqual(candidates[0]["signals"]["nonempty_code_lines"], 40)

    def test_actual_prose_ends_indented_code_block(self):
        group = "\n".join(f"    field_{i} = {i}" for i in range(20))
        text = "## 记录\n\n" + group + "\n\n这段解释结束前一份代码。\n\n" + group
        self.assertNotIn("RD102", [c["rule"] for c in self.scan(text)["candidates"]])

    def test_quote_container_can_keep_internal_blank_lines(self):
        group = "\n".join(f">     field_{i} = {i}" for i in range(20))
        result = self.scan("## 引用记录\n\n" + group + "\n>\n" + group)
        self.assertEqual([c["rule"] for c in result["candidates"]], ["RD102"])

    def test_container_change_ends_indented_code_even_across_blank(self):
        quote = "\n".join(f">     field_{i} = {i}" for i in range(20))
        plain = "\n".join(f"    field_{i} = {i}" for i in range(20))
        result = self.scan("## 记录\n\n" + quote + "\n\n" + plain)
        self.assertNotIn("RD102", [c["rule"] for c in result["candidates"]])

    def test_check_file_exposes_candidates_as_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "doc.md"
            p.write_text(LONG_RECORD, encoding="utf-8")
            results = [f for f in check_file(p, {}, None, load_rules()) if f.kind == "阅读负担"]
            self.assertEqual([f.level for f in results], ["WARN"])


class ReadingGateCLITests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.doc = self.root / "article.md"
        self.doc.write_text(LONG_RECORD, encoding="utf-8")
        self.report = self.root / "review.json"
        self.script = Path(__file__).resolve().parents[1] / "scripts/check_notes.py"

    def cli(self, *options):
        return subprocess.run([sys.executable, str(self.script), str(self.doc), *map(str, options)],
                              capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    def test_default_command_blocks_without_review(self):
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("RDG001", result.stdout)

    def test_scan_mode_is_explicit_and_generates_pending_report(self):
        result = self.cli("--scan-only", "--reading-report", self.report)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("退出码 0 不表示交付已通过", result.stdout)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(report["documents"][0]["candidates"][0]["review"]["status"], "pending")
        self.assertEqual(self.cli("--reading-review", self.report).returncode, 1)

    def test_report_generation_does_not_overwrite_existing_records(self):
        self.report.write_text('"keep existing review"', encoding="utf-8")
        result = self.cli("--scan-only", "--reading-report", self.report)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.report.read_text(encoding="utf-8"), '"keep existing review"')

    def test_specific_retention_review_passes_without_adding_images(self):
        self.cli("--scan-only", "--reading-report", self.report)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        fill_opening(report, LONG_RECORD)
        c = report["documents"][0]["candidates"][0]
        c["review"] = {"status": "retain", "reader_task": "根据字段查找请求记录",
                       "rationale": "该代码是供复制查阅的完整字段样本，正文已说明按字段定位，不需要顺序执行",
                       "evidence": {"line": c["line"] + 2, "quote": '"field_0": "保存的请求值",'}}
        self.report.write_text(json.dumps(report), encoding="utf-8")
        result = self.cli("--reading-review", self.report)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.doc.write_text(LONG_RECORD + "\n文字修改后需要重新复核。\n", encoding="utf-8")
        self.assertEqual(self.cli("--reading-review", self.report).returncode, 1)

    def test_review_cannot_waive_mechanical_errors(self):
        self.doc.write_text("# 不允许的正文H1\n\n", encoding="utf-8")
        self.assertEqual(self.cli().returncode, 1)

    def test_bad_json_review_and_missing_input_fail(self):
        for data in ("not json", "null", "[]"):
            self.report.write_text(data, encoding="utf-8")
            self.assertEqual(self.cli("--reading-review", self.report).returncode, 1)
        self.doc.unlink()
        self.assertEqual(self.cli().returncode, 1)

    def test_scan_and_review_cannot_be_confused(self):
        result = self.cli("--scan-only", "--reading-review", self.report)
        self.assertNotEqual(result.returncode, 0)

    def test_repeated_inputs_do_not_generate_duplicate_document_records(self):
        result = self.cli(str(self.doc), "--scan-only", "--reading-report", self.report)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(len(json.loads(self.report.read_text(encoding="utf-8"))["documents"]), 1)

    def test_empty_directory_is_not_a_successful_delivery_check(self):
        self.doc.unlink()
        result = subprocess.run([sys.executable, str(self.script), str(self.root)], capture_output=True)
        self.assertEqual(result.returncode, 1)

    def test_review_report_rejects_each_independently_weak_component(self):
        self.cli("--scan-only", "--reading-report", self.report)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        valid = {"status": "retain", "reader_task": "核对请求字段",
                 "rationale": "完整键名供复制查阅，不要求逐行执行",
                 "evidence": {"line": 7, "quote": '"field_0": "保存的请求值",'}}
        for changes in ({"reader_task": "阅读本文"}, {"rationale": "已检查，无需配图。"},
                        {"evidence": {"line": 7, "quote": "保存"}}):
            with self.subTest(changes=changes):
                report["documents"][0]["candidates"][0]["review"] = valid | changes
                self.report.write_text(json.dumps(report), encoding="utf-8")
                result = self.cli("--reading-review", self.report)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("RDG002", result.stdout)

    def test_literal_image_does_not_bypass_default_gate(self):
        for image in ('`![图解](example.png)`', r'\![图解](example.png)'):
            with self.subTest(image=image):
                self.doc.write_text(NUMERIC + "\n" + image + "\n", encoding="utf-8")
                self.assertEqual(self.cli().returncode, 1)

    def test_blank_lines_do_not_bypass_long_indented_code_gate(self):
        group = "\n".join(f"    field_{i} = {i}" for i in range(10))
        self.doc.write_text("## 记录\n\n" + "\n\n".join([group] * 4), encoding="utf-8")
        result = self.cli()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("RD102", result.stdout)

    def test_collapsed_details_backup_code_skips_rd102_only_when_primary_snippet_exists(self):
        full_file = "```jsx\n" + "\n".join(f"// line {i}\nconst item_{i} = {i}" for i in range(20)) + "\n```"
        incremental = (
            "## 新增商品表单\n\n"
            "在 `App` 组件末尾加入提交处理函数：\n\n"
            "```jsx\nfunction handleSubmit(e) {\n  e.preventDefault()\n}\n```\n\n"
            "<details>\n<summary>展开核对完整 src/App.jsx</summary>\n\n"
            f"{full_file}\n\n</details>\n"
        )
        result = analyze(incremental, markdown_lines)
        self.assertNotIn("RD102", [c["rule"] for c in result["candidates"]])
        self.assertEqual(result["sections"][0]["code_lines"], 3)

        # Hiding the only code block inside <details> without a primary incremental snippet still triggers RD102.
        hidden_only = (
            "## 新增商品表单\n\n直接查看完整文件：\n\n"
            "<details>\n<summary>展开完整代码</summary>\n\n"
            f"{full_file}\n\n</details>\n"
        )
        self.assertIn("RD102", [c["rule"] for c in analyze(hidden_only, markdown_lines)["candidates"]])

        # <details open> stays in the primary reading path and still triggers RD102.
        expanded = incremental.replace("<details>", "<details open>")
        self.assertIn("RD102", [c["rule"] for c in analyze(expanded, markdown_lines)["candidates"]])

        # Inline backtick mention of `<details>` does not mask subsequent long code blocks.
        inline_mention = "## 说明\n\n正文提及 `<details>` 标签用法：\n\n" + full_file + "\n"
        self.assertIn("RD102", [c["rule"] for c in analyze(inline_mention, markdown_lines)["candidates"]])


if __name__ == "__main__":
    unittest.main()
