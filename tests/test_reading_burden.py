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
from scripts.reading_burden import (
    analyze, check_burden_gates, check_prose_readability,
    document_report, report_template, review_errors,
)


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

    def test_rd205_blocks_raw_details_and_summary_tags_but_allows_code_and_inline_mentions(self):
        full_file = "```jsx\n" + "\n".join(f"// line {i}\nconst item_{i} = {i}" for i in range(20)) + "\n```"
        with_details = (
            "## 新增商品表单\n\n"
            "在 `App` 组件末尾加入提交处理函数：\n\n"
            "```jsx\nfunction handleSubmit(e) {\n  e.preventDefault()\n}\n```\n\n"
            "<details>\n<summary>展开核对完整 src/App.jsx</summary>\n\n"
            f"{full_file}\n\n</details>\n"
        )
        # <details> is banned by RD205 and no longer waives RD102.
        findings = check_burden_gates(with_details, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD205" in msg for lvl, _, _, msg in findings))
        self.assertIn("RD102", [c["rule"] for c in analyze(with_details, markdown_lines)["candidates"]])

        # Orphan </details> or <summary> also triggers RD205.
        for orphan in ("## 说明\n\n这里残留了一行：\n\n</details>\n", "## 说明\n\n<summary>标题</summary>\n"):
            with self.subTest(orphan=orphan):
                res = check_burden_gates(orphan, markdown_lines)
                self.assertTrue(any(lvl == "ERROR" and "RD205" in msg for lvl, _, _, msg in res))

        # Inline backtick mention and fenced HTML code examples do NOT trigger RD205.
        safe = (
            "## HTML 折叠标签说明\n\n"
            "正文提到 `<details>` 和 `</details>` 与 `<summary>` 的写法：\n\n"
            "```html\n<details>\n  <summary>示例</summary>\n  <p>内容</p>\n</details>\n```\n"
        )
        self.assertEqual(check_burden_gates(safe, markdown_lines), [])


class BurdenHardGateTests(unittest.TestCase):
    def run_cli(self, content: str, *options: str):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "note.md"
            doc.write_text(content, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "check_notes.py"), str(doc), *options],
                capture_output=True, text=True, encoding="utf-8",
            )

    def test_rd202_blocks_giant_json_and_allows_concise_excerpt(self):
        giant_json = "```json\n{\n" + ",\n".join(f'  "k{i}": {i}' for i in range(46)) + "\n}\n```"
        bad = f"## 核对结果\n\n核对以下完整字段：\n\n{giant_json}\n"
        findings = check_burden_gates(bad, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD202" in msg for lvl, _, _, msg in findings))

        # Draft CLI must fail with exit code 1 on RD202.
        res = self.run_cli(bad, "--draft")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("RD202", res.stdout)

        # Showing a concise excerpt and pointing to repo fixture passes cleanly.
        good = (
            "## 核对结果\n\n关键字段节选如下（完整文件见 `data/expected.json`）：\n\n"
            "```json\n{\"k0\": 0, \"k1\": 1}\n```\n"
        )
        self.assertEqual(check_burden_gates(good, markdown_lines), [])

        # Wrapping giant JSON in <details> fails BOTH RD205 and RD202.
        wrapped = (
            "## 核对结果\n\n完整记录：\n\n"
            "<details>\n<summary>展开完整 JSON</summary>\n\n"
            f"{giant_json}\n\n</details>\n"
        )
        wrapped_findings = check_burden_gates(wrapped, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD205" in msg for lvl, _, _, msg in wrapped_findings))
        self.assertTrue(any(lvl == "ERROR" and "RD202" in msg for lvl, _, _, msg in wrapped_findings))

    def test_rd203_blocks_giant_shell_script_and_allows_concise_command(self):
        long_ps = "```powershell\n" + "\n".join(f'$v{i} = "val_{i}"' for i in range(42)) + "\n```"
        bad = f"## 运行反例\n\n复制执行：\n\n{long_ps}\n"
        findings = check_burden_gates(bad, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD203" in msg for lvl, _, _, msg in findings))

        short_ps = "```powershell\n" + "\n".join(f'$v{i} = "val_{i}"' for i in range(25)) + "\n```"
        self.assertEqual(check_burden_gates(f"## 运行反例\n\n{short_ps}\n", markdown_lines), [])

    def test_rd204_blocks_repeated_full_file_and_allows_incremental_snippet(self):
        base_lines = [
            "import asyncio",
            "import base64",
            "from app.core.config import get_settings",
            "async def extract_quote(image: bytes, mime_type: str) -> str:",
            '    """抽取报价。"""',
            "    settings = get_settings()",
            "    if not settings.vl_model_api_key.strip():",
            '        raise ValueError("missing key")',
        ] + [f"    step_{i} = image[{i}:{i + 1}]" for i in range(28)] + [
            "    return str(step_0)",
            "async def main() -> None:",
            '    """入口。"""',
            "    print(await extract_quote(b'x', 'image/png'))",
        ]
        first_block = "```python\n" + "\n".join(base_lines) + "\n```"
        second_block = "```python\n" + "\n".join(base_lines[:-1] + ["    print('upgraded', await extract_quote(b'x', 'image/png'))"]) + "\n```"
        repeated = (
            "## 1. 初版 `backend/app/agent/model_client.py`\n\n"
            f"{first_block}\n\n"
            "## 2. 升级 `backend/app/agent/model_client.py`\n\n"
            f"{second_block}\n"
        )
        findings = check_burden_gates(repeated, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD204" in msg for lvl, _, _, msg in findings))

        incremental = (
            "## 1. 初版 `backend/app/agent/model_client.py`\n\n"
            f"{first_block}\n\n"
            "## 2. 升级 `backend/app/agent/model_client.py`\n\n"
            "仅修改 `main()` 打印方式（完整文件对照本节 Release）：\n\n"
            "```python\nasync def main() -> None:\n    \"\"\"入口。\"\"\"\n    print('upgraded', await extract_quote(b'x', 'image/png'))\n```\n"
        )
        self.assertEqual(check_burden_gates(incremental, markdown_lines), [])

    def test_rd205_draft_cli_blocks_details_tag(self):
        doc = "## 折叠示例\n\n<details>\n<summary>展开</summary>\n\n内容\n\n</details>\n"
        res = self.run_cli(doc, "--draft")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("RD205", res.stdout)

    def test_rd201_blocks_too_many_long_blocks_or_total_primary_lines(self):
        sections = []
        for idx in range(5):
            code = "\n".join(f"val_{idx}_{line} = {line} + {idx}" for line in range(30))
            sections.append(f"## {idx + 1}. 模块 {idx}\n\n```python\n{code}\n```")
        doc = "\n\n".join(sections) + "\n"
        findings = check_burden_gates(doc, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD201" in msg for lvl, _, _, msg in findings))

    def test_burden_gate_ignore_honors_specific_rule_and_rejects_empty_or_all(self):
        giant_json = "```json\n{\n" + ",\n".join(f'  "k{i}": {i}' for i in range(46)) + "\n}\n```"
        ignored = (
            "## 协议样本\n\n"
            '<!-- formal-docs: burden-gate-ignore rules="RD202" reason="协议核对必须展示完整报文" -->\n\n'
            f"{giant_json}\n"
        )
        findings = check_burden_gates(ignored, markdown_lines)
        self.assertFalse(any(lvl == "ERROR" for lvl, _, _, _ in findings))
        self.assertTrue(any(lvl == "INFO" and "RD202" in msg and "协议核对必须展示完整报文" in msg for lvl, _, _, msg in findings))

        for bad_marker in (
            '<!-- formal-docs: burden-gate-ignore rules="ALL" reason="跳过全部" -->',
            '<!-- formal-docs: burden-gate-ignore rules="RD202" reason="" -->',
        ):
            with self.subTest(bad_marker=bad_marker):
                doc = f"## 协议样本\n\n{bad_marker}\n\n{giant_json}\n"
                res = check_burden_gates(doc, markdown_lines)
                self.assertTrue(any(lvl == "WARN" for lvl, _, _, _ in res))
                self.assertTrue(any(lvl == "ERROR" and "RD202" in msg for lvl, _, _, msg in res))

    def test_rd205_allows_paired_os_tabs_and_fixes_nested_details_stack(self):
        os_tabs = (
            "## 安装 Python\n\n"
            "<details>\n<summary>Windows</summary>\n\n下载安装管理器。\n\n</details>\n\n"
            "<details>\n<summary>macOS</summary>\n\n打开 pkg 安装。\n\n</details>\n\n"
            "<details>\n<summary>Linux</summary>\n\n```bash\nsudo apt install python3\n```\n\n</details>\n"
        )
        self.assertEqual(check_burden_gates(os_tabs, markdown_lines), [])

        # Nested unauthorized <details> inside Windows must only flag inner L5, not outer closing tag L9.
        nested = (
            "## 安装 Python\n\n"
            "<details>\n<summary>Windows</summary>\n\n"
            "<details>\n<summary>传统安装包</summary>\n\n勾选 PATH。\n\n</details>\n\n"
            "</details>\n\n"
            "<details>\n<summary>macOS</summary>\n\n打开 pkg。\n\n</details>\n"
        )
        nested_findings = check_burden_gates(nested, markdown_lines)
        rd205_lines = [ln for lvl, ln, _, msg in nested_findings if lvl == "ERROR" and "RD205" in msg]
        self.assertEqual(rd205_lines, [6])

        # Isolated single Windows tab, open attribute, <pre>, duplicate <summary>, unclosed <details>,
        # or large code wall inside OS tab must ALL still fail RD205.
        long_code = "```bash\n" + "\n".join(f"echo step_{i}" for i in range(16)) + "\n```"
        two_medium = "\n\n".join(
            "```bash\n" + "\n".join(f"echo m_{j}_{i}" for i in range(14)) + "\n```"
            for j in range(2)
        )
        bad_cases = (
            ("isolated-single", "## 安装\n\n<details>\n<summary>Windows</summary>\n\n孤立标签。\n\n</details>\n", [3]),
            (
                "nested-os-only",
                "## 安装\n\n<details>\n<summary>Windows</summary>\n\n<details>\n<summary>Linux</summary>\n\nok\n\n</details>\n\n</details>\n",
                [3, 6],
            ),
            (
                "invalid-sibling-drops-group",
                f"## 安装\n\n<details>\n<summary>Windows</summary>\n\n{long_code}\n\n</details>\n\n"
                "<details>\n<summary>macOS</summary>\n\nok\n\n</details>\n",
                [3, 27],
            ),
            (
                "two-medium-blocks",
                f"## 安装\n\n<details>\n<summary>Windows</summary>\n\n{two_medium}\n\n</details>\n\n"
                "<details>\n<summary>macOS</summary>\n\nok\n\n</details>\n",
                [3, 42],
            ),
            (
                "open-attr",
                "## 安装\n\n<details open>\n<summary>Windows</summary>\n\nok\n\n</details>\n\n"
                "<details>\n<summary>macOS</summary>\n\nok\n\n</details>\n",
                [3, 10],
            ),
            (
                "same-line-pre",
                "## 安装\n\n<details><summary>Windows</summary><pre>echo 1</pre></details>\n\n"
                "<details>\n<summary>macOS</summary>\n\nok\n\n</details>\n",
                [3, 5],
            ),
            (
                "duplicate-summary",
                "## 安装\n\n<details>\n<summary>Windows</summary>\n\n<summary>展开</summary>\n\n</details>\n\n"
                "<details>\n<summary>macOS</summary>\n\nok\n\n</details>\n",
                [3, 6, 10],
            ),
            (
                "trailing-close-summary",
                "## 安装\n\n<details>\n<summary>Windows</summary></summary>\n\nok\n\n</details>\n\n"
                "<details>\n<summary>macOS</summary>\n\nok\n\n</details>\n",
                [3, 4, 10],
            ),
            (
                "comment-followed-by-details",
                "## 说明\n\n<!-- 备注 --> <details><summary>展开</summary>内容</details>\n",
                [3],
            ),
            ("unclosed", "## 安装\n\n<details>\n<summary>Windows</summary>\n\n未闭合。\n", [3]),
        )
        for name, bad, expected_lines in bad_cases:
            with self.subTest(case=name):
                res = check_burden_gates(bad, markdown_lines)
                got_lines = sorted(ln for lvl, ln, _, msg in res if lvl == "ERROR" and "RD205" in msg)
                self.assertEqual(got_lines, expected_lines, res)

        # Inline HTML comments, summary comments, and multi-line backtick code spans must not misfire.
        safe_cases = (
            "## 说明\n\n正文 <!-- <details> --> 与 `<details>` 示例。\n",
            "## 说明\n\n跨行反引号 `<details>\n</details>` 示例。\n",
            "## 安装\n\n<details>\n<summary>Windows<!-- 备注 --></summary>\n\nok\n\n</details>\n\n"
            "<details>\n<summary>Linux</summary>\n\nok\n\n</details>\n",
        )
        for safe_doc in safe_cases:
            with self.subTest(safe_doc=safe_doc[:40]):
                self.assertEqual(check_burden_gates(safe_doc, markdown_lines), [])

    def test_rd205_allow_details_config_validation_and_anchoring(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "data" / "foundations" / "python" / "lessons" / "01.md"
            other = root / "src" / "db" / "content" / "ekb" / "01.md"
            cfg = {
                "allow_details": [
                    {
                        "paths": ["data/foundations/python/lessons/01.md"],
                        "sections": ["^常见错误$"],
                        "max_code_lines": 1,
                    },
                    {
                        "paths": ["data/foundations/python/lessons/*.md"],
                        "sections": ["^安装 Python$"],
                        "summaries": ["^如果你下载的是传统 \\.exe 安装包$"],
                        "max_code_lines": 1,
                    },
                ],
            }
            good = (
                "# 标题\n\n## 安装 `Python`\n\n"
                "<details>\n<summary>如果你下载的是传统 .exe 安装包</summary>\n\n勾选 PATH。\n\n</details>\n\n"
                "## 常见错误\n\n"
                "<details>\n<summary>找不到 `main.py`</summary>\n\n检查工作目录。\n\n</details>\n"
            )
            self.assertEqual(check_burden_gates(good, markdown_lines, cfg, doc_path=target, config_dir=root), [])
            # Legacy check_file(path, load_config(None, path), ...) must match CLI behavior when .formal-docs.json exists.
            (root / ".formal-docs.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(good.replace("# 标题\n\n", ""), encoding="utf-8")
            from scripts.check_notes import load_config_with_dir
            legacy_findings = check_file(target, load_config_with_dir(None, target)[0], None, load_rules())
            self.assertFalse(any(f.level == "ERROR" for f in legacy_findings), [f.detail for f in legacy_findings])

            # Relative path traversal/dotdir must NOT match anchored notes/guide.md.
            rel_cfg = {"allow_details": {"paths": ["notes/guide.md"], "sections": ["^常见错误$"], "max_code_lines": 1}}
            rel_doc = "## 常见错误\n\n<details>\n<summary>展开</summary>\n\n内容。\n\n</details>\n"
            for bogus in (Path("../notes/guide.md"), Path(".notes/guide.md")):
                self.assertTrue(any(
                    lvl == "ERROR" and "RD205" in msg
                    for lvl, _, _, msg in check_burden_gates(rel_doc, markdown_lines, rel_cfg, doc_path=bogus)
                ))

            # Same filename in another directory must NOT match anchored config_dir glob.
            other_findings = check_burden_gates(good, markdown_lines, cfg, doc_path=other, config_dir=root)
            self.assertTrue(any(lvl == "ERROR" and "RD205" in msg for lvl, _, _, msg in other_findings))

            # Full-file summary or code block inside max_code_lines=1 must STILL be rejected.
            sneaky_summary = "## 常见错误\n\n<details>\n<summary>核对完整 src/App.jsx</summary>\n\n说明。\n\n</details>\n"
            self.assertTrue(any(
                lvl == "ERROR" and "RD205" in msg
                for lvl, _, _, msg in check_burden_gates(sneaky_summary, markdown_lines, cfg, doc_path=target, config_dir=root)
            ))
            sneaky_code = "## 常见错误\n\n<details>\n<summary>代码</summary>\n\n```python\nprint(1)\n```\n\n</details>\n"
            self.assertTrue(any(
                lvl == "ERROR" and "RD205" in msg
                for lvl, _, _, msg in check_burden_gates(sneaky_code, markdown_lines, cfg, doc_path=target, config_dir=root)
            ))

            # Malformed or overly permissive allow_details configs must fail loudly.
            bad_configs = (
                {"allow_details": {}},
                {"allow_details": []},
                {"allow_details": {"paths": ["data/01.md"]}},
                {"allow_details": {"sections": ["^常见错误$"]}},
                {"allow_details": {"paths": ["**/*.md"], "sections": ["^常见错误$"]}},
                {"allow_details": {"paths": ["*.md"], "sections": ["^常见错误$"]}},
                {"allow_details": {"paths": ["data/**"], "sections": ["^常见错误$"]}},
                {"allow_details": {"paths": ["data/01.md"], "summaries": [".+"]}},
                {"allow_details": {"paths": ["data/01.md"], "summaries": ["^(?!.*展开完整).+"]}},
                {"allow_details": {"paths": ["data/01.md"], "summaries": [""]}},
                {"allow_details": {"paths": ["data/01.md"], "sections": ["^常见错误$"], "max_code_lines": 25}},
                {"allow_details": {"paths": ["data/01.md"], "sections": ["^常见错误$"], "max_code_lines": True}},
                {"allow_details": {"paths": ["data/01.md"], "sections": ["^常见错误$"], "enabled": True}},
            )
            for bad_cfg in bad_configs:
                with self.subTest(bad_cfg=bad_cfg), self.assertRaises(ValueError):
                    check_burden_gates("## 常见错误\n\n正文。\n", markdown_lines, bad_cfg, doc_path=target, config_dir=root)


class ProseReadabilityTests(unittest.TestCase):
    def run_cli(self, content: str, *options: str):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "note.md"
            doc.write_text(content, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "check_notes.py"), str(doc), *options],
                capture_output=True, text=True, encoding="utf-8",
            )

    def test_rd301_flags_brick_paragraph_and_ignores_non_prose_or_urls(self):
        brick = "## 说明\n\n" + "这是连续解释机制与边界条件的内容。" * 24 + "\n"
        findings = check_prose_readability(brick, markdown_lines)
        self.assertEqual([(lvl, ln, kind) for lvl, ln, kind, _ in findings], [("ERROR", 3, "段落可读性")])
        self.assertIn("RD301", findings[0][3])

        # Wrapped multi-line single paragraph also triggers RD301.
        wrapped = "## 说明\n\n" + "\n".join("连续解释同一个核心机制的细节。" * 8 for _ in range(4)) + "\n"
        self.assertTrue(any("RD301" in msg for _, _, _, msg in check_prose_readability(wrapped, markdown_lines)))

        # Normal tutorial paragraph (240 chars) and long link URL do NOT trigger RD301.
        long_url = "https://example.com/" + "segment/" * 60
        normal = (
            "## 说明\n\n"
            + "这段说明把前提、步骤和预期输出交代清楚。" * 10
            + f" 参考 [官方接口文档]({long_url})。\n"
        )
        self.assertEqual(check_prose_readability(normal, markdown_lines), [])

        # Non-prose containers (fences, tables, standalone images, comments, headings, Setext) do NOT trigger RD301.
        long_text = "这是一段超过四百字的内容用于验证非自然段容器不会被误报。" * 20
        non_prose = (
            f"## {long_text}\n\n"
            f"{long_text}\n====\n\n"
            f"```text\n{long_text}\n```\n\n"
            f"| 列 |\n| --- |\n| {long_text} |\n\n"
            f"| 列1 | 列2 |\n| --- | --- |\n| {long_text} | 说明 |\n\n"
            f"说明如下：\n| 列 |\n| --- |\n| {long_text} |\n\n"
            f"![{long_text}](img.png)\n\n"
            f"<!-- {long_text} -->\n\n"
            f"> ![{long_text}](img.png)\n"
        )
        non_prose_findings = check_prose_readability(non_prose, markdown_lines)
        self.assertFalse(any("RD301" in msg for _, _, _, msg in non_prose_findings), non_prose_findings)
        self.assertEqual(sum("RD304" in msg for _, _, _, msg in non_prose_findings), 3)

        # Brick blockquotes and list items (including lazy continuations) DO trigger RD301.
        container_bricks = (
            f"> {long_text}\n\n"
            f"- ![图](icon.png) {long_text}\n\n"
            f"- 列表首行\n{long_text}\n"
        )
        container_findings = check_prose_readability(container_bricks, markdown_lines)
        self.assertEqual(
            [(lvl, ln) for lvl, ln, _, msg in container_findings if "RD301" in msg],
            [("ERROR", 1), ("ERROR", 3), ("ERROR", 5)],
        )

        # Thematic break (***) splits adjacent 210-char paragraphs; mismatched table divider does not hide 400-char prose.
        half = "这是两百一十字的普通解释段落用于验证分隔线会独立拆分段落避免合并。" * 7
        split_by_hr = f"## 分隔\n\n{half}\n***\n{half}\n"
        self.assertEqual(check_prose_readability(split_by_hr, markdown_lines), [])

        bad_table_after_brick = "## 误判防护\n\n" + "这是连续解释机制与边界条件的内容。" * 24 + "\n| --- | --- |\n"
        self.assertTrue(any("RD301" in msg for _, _, _, msg in check_prose_readability(bad_table_after_brick, markdown_lines)))

        # Inline image inside prose text line keeps the paragraph together; bare URL stops before CJK punctuation.
        mid_img = "## 图文同行\n\n" + "这是连续解释机制内容。" * 20 + "\n补充 ![图标](icon.png) 说明\n" + "继续解释后续内容细节。" * 20 + "\n"
        self.assertTrue(any("RD301" in msg for _, _, _, msg in check_prose_readability(mid_img, markdown_lines)))

        url_then_prose = "## 链接后正文\n\n见 https://example.org/doc。" + "这是紧跟句号后的大段说明文字。" * 28 + "\n"
        self.assertTrue(any("RD301" in msg for _, _, _, msg in check_prose_readability(url_then_prose, markdown_lines)))
        zh_url = "## 中文链接\n\n参考 https://zh.wikipedia.org/wiki/" + "人工智能_" * 60 + " 即可。\n"
        self.assertEqual(check_prose_readability(zh_url, markdown_lines), [])

    def test_rd302_flags_overlong_parenthesis_with_accurate_line_and_low_false_positives(self):
        long_inner = (
            "这里补充说明了多个背景条件与环境限制以及版本差异还有前置数据准备和权限边界与并发校验及失败回滚等关键注意要点"
            "同时交代了配置文件与数据库表的对应关系确保读者在执行命令前不会遗漏任何前提参数"
        )
        self.assertGreaterEqual(len(long_inner), 80)
        doc_cn = f"## 流程\n\n第一行说明。\n第二行主体（{long_inner}）结束。\n"
        findings = check_prose_readability(doc_cn, markdown_lines)
        self.assertEqual([(lvl, ln) for lvl, ln, _, _ in findings], [("ERROR", 4)])
        self.assertIn("RD302", findings[0][3])

        doc_ascii = f"## 流程\n\n主体({long_inner})结束。\n"
        ascii_findings = check_prose_readability(doc_ascii, markdown_lines)
        self.assertEqual([(lvl, ln) for lvl, ln, _, _ in ascii_findings], [("ERROR", 3)])
        self.assertIn("RD302", ascii_findings[0][3])

        # Markdown emphasis markers (**...**) inside parens do not inflate visible char count (75 visible vs 83 raw), and multiline links keep line numbers exact.
        bold_75 = "## 流程\n\n说明（" + "测" * 70 + "**版本**与**权限**）。\n"
        self.assertEqual(check_prose_readability(bold_75, markdown_lines), [])

        multiline_link_doc = (
            "## 链接跨行\n\n"
            "第一行说明 [点击\n"
            "查看](https://example.com/path)\n"
            f"第三行（{long_inner}）结束。\n"
        )
        ml_findings = check_prose_readability(multiline_link_doc, markdown_lines)
        self.assertEqual([(lvl, ln) for lvl, ln, _, _ in ml_findings], [("ERROR", 5)])

        # Setext heading containing an 80-char paren is NOT reported as prose RD302.
        setext_title = f"标题（{long_inner}）\n====\n\n正文。\n"
        self.assertEqual(check_prose_readability(setext_title, markdown_lines), [])

        # Nested inline code calls and stray `1)` inside Chinese parens do not break outer paren detection.
        mixed = (
            "## 流程\n\n"
            "下面核对事务边界（`_write_report()` 与 `_send_alert()` 均遵循 1) 先校验白名单、2) 顺序执行 `db.flush()`，最终由外层 `action_service.execute_actions()` 统一提交并在任意一步失败时整组回滚）：\n"
        )
        mixed_findings = check_prose_readability(mixed, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD302" in msg for lvl, _, _, msg in mixed_findings))

        # Long URLs, inline code calls, images, comments, tables, and normal short parens must NOT trigger RD302.
        safe_doc = (
            "## 安全边界\n\n"
            "正常附注（不超过四十字的简短提示）不会触发。\n\n"
            "链接跳转见 [详细说明](https://docs.example.com/" + "path/" * 25 + ")。\n\n"
            "带括号路径见 [词条](https://en.wikipedia.org/wiki/" + "Topic_" * 15 + "(disambiguation))。\n\n"
            "参考地址（https://docs.example.com/" + "path/" * 25 + "）与 <https://docs.example.com/" + "path/" * 25 + ">。\n\n"
            "调用 `confirm_actions(" + ", ".join(f"param_{i}=True" for i in range(12)) + ")` 即可。\n\n"
            f"<!-- 注释里的长括号（{long_inner}）不报警 -->\n\n"
            f"| 说明 |\n| --- |\n| 表格内（{long_inner}）不报警 |\n"
        )
        self.assertEqual(check_prose_readability(safe_doc, markdown_lines), [])

        # Overlong parentheticals inside list items and blockquotes DO trigger RD302.
        container_parens = (
            f"## 容器括号\n\n"
            f"- 列表项说明（{long_inner}）结束。\n\n"
            f"> 引用提示（{long_inner}）结束。\n"
        )
        cp_findings = check_prose_readability(container_parens, markdown_lines)
        self.assertEqual(
            [(lvl, ln) for lvl, ln, _, msg in cp_findings if "RD302" in msg],
            [("ERROR", 3), ("ERROR", 5)],
        )

    def test_rd303_flags_dense_inline_code_as_warn_and_spares_normal_tutorials(self):
        normal_13 = "## 核对\n\n" + "，".join(f"`field_{i}`" for i in range(13)) + " 依次对应返回字段。\n"
        self.assertEqual(check_prose_readability(normal_13, markdown_lines), [])

        dense_16 = "## 核对\n\n" + "，".join(f"`f_{i}`" for i in range(16)) + " 全部挤在同一自然段里但总代码长度未达胶囊墙阻断线。\n"
        findings = check_prose_readability(dense_16, markdown_lines)
        self.assertEqual([(lvl, ln, kind) for lvl, ln, kind, _ in findings], [("WARN", 3, "段落可读性")])
        self.assertIn("RD303", findings[0][3])

        # Dense inline code inside table (1-col or 2-col, with or without leading prose), list, or HTML comment is ignored.
        table_20 = (
            "## 表格\n\n| 字段 |\n| --- |\n| " + "、".join(f"`f_{i}`" for i in range(20)) + " |\n\n"
            "| 字段 | 含义 |\n| --- | --- |\n| " + "、".join(f"`g_{i}`" for i in range(20)) + " | 说明 |\n\n"
            "说明如下：\n| 字段 | 含义 |\n| --- | --- |\n| " + "、".join(f"`h_{i}`" for i in range(20)) + " | 说明 |\n\n"
            "正文可见<!-- " + "、".join(f"`c_{i}`" for i in range(16)) + " -->结束。\n"
        )
        self.assertEqual(check_prose_readability(table_20, markdown_lines), [])

    def test_rd304_flags_overlong_table_cell_and_ignores_urls_or_short_cells(self):
        long_cell = "这段说明把前提、接口约束、并发锁顺序、异常回滚逻辑与页面刷新现象全部塞进了单个表格单元格里。" * 5
        self.assertGreaterEqual(len(long_cell), 180)
        long_url = "https://github.com/example/repo/blob/main/" + "subdir/" * 35 + "file.py"
        doc = (
            "## 表格核对\n\n"
            "| 场景 | 处理说明 |\n"
            "| --- | --- |\n"
            f"| 正常短格 | [file.py]({long_url}) <!-- {'注释' * 120} --> **简短结论**，仅交代核对入口。 |\n"
            f"| 过长单元格 | {long_cell} |\n\n"
            "> | 引用表 | 说明 |\n"
            "> | --- | --- |\n"
            f"> | 嵌套过长 | {long_cell} |\n\n"
            "```markdown\n"
            "| 示例 | 说明 |\n"
            "| --- | --- |\n"
            f"| 围栏内 | {long_cell} |\n"
            "```\n\n"
            f"普通段落里的竖线 | {long_cell[:190]} | 不算表格。\n"
        )
        findings = check_prose_readability(doc, markdown_lines)
        rd304 = [item for item in findings if "RD304" in item[3]]
        self.assertEqual([(lvl, ln) for lvl, ln, _, _ in rd304], [("WARN", 6), ("WARN", 10)], rd304)
        self.assertIn("第 2 列", rd304[0][3])
        self.assertIn("第 2 列", rd304[1][3])

        # Short GFM delimiter (| :-: | - |) and leading --- non-frontmatter still trigger RD304.
        short_delim = (
            "---\n"
            "## 说明\n\n"
            "| 字段 | 说明 |\n"
            "| :-: | - |\n"
            f"| 过长 | {long_cell} |\n"
            "---\n"
        )
        short_rd304 = [item for item in check_prose_readability(short_delim, markdown_lines) if "RD304" in item[3]]
        self.assertEqual([(lvl, ln) for lvl, ln, _, _ in short_rd304], [("WARN", 6)], short_rd304)

    def test_check_notes_draft_blocks_on_rd301_rd302_and_prints_visual_pressure(self):
        long_inner = (
            "这里补充说明了多个背景条件与环境限制以及版本差异还有前置数据准备和权限边界与并发校验及失败回滚等关键注意要点"
            "同时交代了配置文件与数据库表的对应关系确保读者在执行命令前不会遗漏任何前提参数"
        )
        long_cell = "这段表格说明把多个步骤的输入参数、校验规则、回滚条件与异常提示全部堆在一个单元格里。" * 5
        doc = (
            "## 检查示例\n\n"
            + "这是连续解释机制与边界条件的内容。" * 24 + "\n\n"
            + f"操作说明（{long_inner}）完成。\n\n"
            + "，".join(f"`sym_{i}`" for i in range(16)) + "。\n\n"
            + f"| 项 | 说明 |\n| --- | --- |\n| 过长 | {long_cell} |\n"
        )
        res = self.run_cli(doc, "--draft")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("视觉压迫：胶囊墙 0 / 砖头段 1 / 长括号 1 / 长句 0 / 无呼吸带 0", res.stdout)
        self.assertIn("RD301", res.stdout)
        self.assertIn("RD302", res.stdout)
        self.assertIn("RD303", res.stdout)
        self.assertIn("RD304", res.stdout)

    def test_rd308_path_wall_capsule_wall_dedup_and_false_positive_guards(self):
        # Preamble (before first H2) stacking 4 paths on L3 after a clean L1 -> single RD308 ERROR reported at L3
        preamble_doc = (
            "上一节我们已经完成了基础数据建模，接下来继续完善检索链路。\n\n"
            "本节涉及 `backend/app/api/routes.py`、`backend/app/services/graph.py`、"
            "`backend/app/models/chunk.py` 和 `backend/tests/test_graph.py` 四个核心文件。\n\n"
            "## 正文\n\n简短说明。\n"
        )
        p_findings = check_prose_readability(preamble_doc, markdown_lines)
        p_rd308 = [f for f in p_findings if "RD308" in f[3]]
        self.assertEqual(len(p_rd308), 1, p_findings)
        self.assertEqual((p_rd308[0][0], p_rd308[0][1]), ("ERROR", 3))

        # Slash word pairs (PDF/Markdown, ERROR/WARN, GET/POST), dates (2026/12/09), and URLs must NOT trigger RD308.
        safe_slashes = (
            "## 正常说明\n\n"
            "支持 PDF/Markdown 解析，按 ERROR/WARN 分级，兼容 GET/POST 请求，记录日期 2026/12/09，"
            "参考 https://example.com/a/b/c/d.py 与 `SET LOCAL hnsw.iterative_scan = relaxed_order`。\n"
        )
        self.assertEqual(check_prose_readability(safe_slashes, markdown_lines), [])

        # Capsule wall: >=12 inline code spans + >=120 raw code chars + >=45% visual ratio -> RD308 ERROR (and no duplicate RD303)
        capsule_doc = (
            "## 胶囊墙\n\n"
            "参数依次包括 "
            + "、".join(f"`config_option_item_{i}`" for i in range(16))
            + " 共十六项。\n"
        )
        cap_findings = check_prose_readability(capsule_doc, markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and "RD308" in msg for lvl, _, _, msg in cap_findings), cap_findings)
        self.assertFalse(any("RD303" in msg for _, _, _, msg in cap_findings), cap_findings)

        # Normal 8-span technical paragraph with long identifiers must NOT false-trigger RD308
        normal_tech = (
            "## 正常技术段\n\n"
            "执行前先在事务里设置 `SET LOCAL hnsw.iterative_scan = relaxed_order`，再传 `allowed_kb_ids`、"
            "`active_version_id`、`live_chunks`、`chunk_hash`、`version_chunks`、`base_revision_id` 与 `wiki_citations` 即可完成隔离过滤。\n"
        )
        self.assertFalse(any("RD308" in msg for _, _, _, msg in check_prose_readability(normal_tech, markdown_lines)))

    def test_rd309_no_breather_and_prose_ignore_binding(self):
        # 5 paragraphs * 220 chars = 1100 chars without any heading/list/table/code/image -> RD309 ERROR at first para
        p220 = "这是一段用于说明系统设计背景与模块职责边界的正常说明段落内容。" * 7 + "完成。"  # ~213 chars
        no_breather = "## 原理\n\n" + "\n\n".join([p220] * 5) + "\n"
        nb_findings = check_prose_readability(no_breather, markdown_lines)
        nb_rd309 = [f for f in nb_findings if "RD309" in f[3]]
        self.assertEqual(len(nb_rd309), 1, nb_findings)
        self.assertEqual((nb_rd309[0][0], nb_rd309[0][1]), ("ERROR", 3))

        # 3 consecutive dense paragraphs (>260 chars each, total ~840 < 1000) -> RD309 ERROR
        p280 = "这是一段较厚的技术解释段落用于测试三连厚段无呼吸带规则触发。" * 10  # 290 chars
        streak_doc = "## 原理\n\n" + "\n\n".join([p280] * 3) + "\n"
        st_rd309 = [f for f in check_prose_readability(streak_doc, markdown_lines) if "RD309" in f[3]]
        self.assertEqual(len(st_rd309), 1)
        self.assertEqual(st_rd309[0][0], "ERROR")

        # prose-ignore downgrades RD301, RD304 (above table), and RD309 to INFO; ALL/empty reason errors
        huge_cell = "超长表格单元格说明内容用于验证阻断阈值与整表豁免机制。" * 12  # > 260 chars
        exempt_doc = (
            "## 豁免测试\n\n"
            '<!-- formal-docs: prose-ignore rules="RD309" reason="连续推导需完整阅读" -->\n'
            + "\n\n".join([p220] * 5) + "\n\n"
            '<!-- formal-docs: prose-ignore rules="RD304" reason="对照表保留完整说明" -->\n'
            "| 项 | 说明 |\n| --- | --- |\n"
            f"| 长格 | {huge_cell} |\n\n"
            '<!-- formal-docs: prose-ignore rules="ALL" reason="不允许全豁免" -->\n'
            "短句。\n"
        )
        ex_findings = check_prose_readability(exempt_doc, markdown_lines)
        self.assertTrue(any(lvl == "INFO" and "RD309" in msg for lvl, _, _, msg in ex_findings), ex_findings)
        self.assertTrue(any(lvl == "INFO" and "RD304" in msg for lvl, _, _, msg in ex_findings), ex_findings)
        self.assertTrue(any(lvl == "ERROR" and "禁止 ALL" in msg for lvl, _, _, msg in ex_findings), ex_findings)

    def test_rd307_flags_dense_paragraph_and_list_without_overlapping_rd301_or_rd306(self):
        dense_para = "这是需要拆分讲解的较长段落内容说明。" * 18  # 306 chars (>260 and <400)
        short_para = "简短说明。" * 10  # 50 chars
        dense_list = "\n".join(
            f"- 第 {i} 条列表项：" + "解释具体执行条件与边界表现。" * 12  # ~162 chars each, 5 items = ~810 chars > 700
            for i in range(1, 6)
        )
        doc = f"## 定位检查\n\n{dense_para}\n\n{short_para}\n\n{dense_list}\n"
        findings = check_prose_readability(doc, markdown_lines)
        rd307 = [item for item in findings if "RD307" in item[3]]
        rd301 = [item for item in findings if "RD301" in item[3]]
        rd306 = [item for item in findings if "RD306" in item[3]]
        self.assertEqual(len(rd307), 2, findings)
        self.assertEqual(rd301, [])
        self.assertEqual(rd306, [])


if __name__ == "__main__":
    unittest.main()
