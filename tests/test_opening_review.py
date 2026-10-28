"""Opening evidence is required; a story, rhetorical question or length is not."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.check_notes import markdown_lines
from scripts.reading_burden import document_report, report_template, review_errors


ARTICLE = ("假设商店规定30天内凭小票退货，AI却回答15天。\n\n"
           "这类与事实或所给资料不符的回答，称为幻觉。\n\n"
           "为什么说得自然却答错？先看回答怎样生成。\n\n"
           "## 回答怎样生成\n\n模型根据提问和已有文字，逐步生成后续内容。\n\n"
           "## 其他内容\n\n这句后文不能代替开头证据。\n")


class OpeningReviewTests(unittest.TestCase):
    def document(self, text=ARTICLE):
        return document_report(Path("opening.md"), text, markdown_lines, {})

    def accepted(self, text=ARTICLE):
        doc = self.document(text)
        report = report_template([doc])
        opening = report["documents"][0]["opening"]
        first = opening["evidence_lines"][0]
        final = opening["transition_lines"][-1]
        def evidence(n):
            return {"line": n, "quote": text.splitlines()[n - 1]}
        opening["review"] = {
            "status": "reviewed", "reader": "未做过AI项目的转行读者",
            "reader_task": "区分流畅回答与事实核验",
            "entry": {"rationale": "退货天数冲突让读者先看见要解释的错误", "evidence": evidence(first)},
            "prerequisites": {"rationale": "退货和天数是日常概念，幻觉在具体错误之后定义", "evidence": evidence(first)},
            "transition": {"rationale": "疑问落在回答如何产生，首节接着解释逐步生成", "evidence": evidence(final)},
        }
        return doc, report

    def test_no_reading_candidates_still_requires_opening_record(self):
        doc = self.document()
        self.assertEqual(doc["candidates"], [])
        self.assertTrue(any("OPG001" in e for e in review_errors(doc, None, ARTICLE)))

    def test_pending_record_blocks(self):
        doc = self.document()
        self.assertTrue(any("OPG001" in e for e in review_errors(doc, report_template([doc]), ARTICLE)))

    def test_complete_specific_record_passes(self):
        doc, report = self.accepted()
        self.assertEqual(review_errors(doc, report, ARTICLE), [])

    def test_all_three_checks_required(self):
        for key in ("entry", "prerequisites", "transition"):
            doc, report = self.accepted()
            del report["documents"][0]["opening"]["review"][key]
            with self.subTest(key=key):
                self.assertTrue(any("OPG002" in e for e in review_errors(doc, report, ARTICLE)))

    def test_pending_revise_defer_or_boolean_status_blocks(self):
        for status in ("pending", "revise", "defer", True, "pass", None):
            doc, report = self.accepted()
            report["documents"][0]["opening"]["review"]["status"] = status
            with self.subTest(status=status):
                self.assertTrue(review_errors(doc, report, ARTICLE))

    def test_missing_or_forged_opening_metadata_cannot_skip_review(self):
        for value in (None, False, {}, {"required": False}, []):
            doc, report = self.accepted()
            report["documents"][0]["opening"] = value
            with self.subTest(value=value):
                self.assertTrue(review_errors(doc, report, ARTICLE))

    def test_forged_allowed_lines_do_not_expand_scope(self):
        doc, report = self.accepted()
        opening = report["documents"][0]["opening"]
        opening["evidence_lines"] = [13]
        opening["review"]["entry"]["evidence"] = {"line": 13, "quote": ARTICLE.splitlines()[12]}
        self.assertTrue(any("OPG002" in e for e in review_errors(doc, report, ARTICLE)))

    def test_generic_combinations_cannot_pass(self):
        for reason in ("", "自然流畅", "开头自然，并且衔接自然。", "已检查，无需修改。", None, 42,
                       "能看懂，所以符合初学者", "引导自然，适合初学者。", "术语已解释，没有陌生术语", "因此，开头自然。"):
            doc, report = self.accepted()
            report["documents"][0]["opening"]["review"]["entry"]["rationale"] = reason
            with self.subTest(reason=reason):
                self.assertTrue(any("OPG002" in e for e in review_errors(doc, report, ARTICLE)))

    def test_short_specific_reason_is_allowed(self):
        doc, report = self.accepted()
        report["documents"][0]["opening"]["review"]["entry"]["rationale"] = "天数冲突"
        self.assertEqual(review_errors(doc, report, ARTICLE), [])

    def test_specific_reason_with_generic_prefix_is_allowed(self):
        doc, report = self.accepted()
        report["documents"][0]["opening"]["review"]["entry"]["rationale"] = "已检查，30天和15天的冲突说明需要核对规则"
        self.assertEqual(review_errors(doc, report, ARTICLE), [])

    def test_same_reason_with_different_punctuation_is_rejected(self):
        doc, report = self.accepted()
        review = report["documents"][0]["opening"]["review"]
        review["entry"]["rationale"] = "用退货天数说明错误"
        review["prerequisites"]["rationale"] = "用退货天数，说明错误。"
        self.assertTrue(any("复用了" in e for e in review_errors(doc, report, ARTICLE)))

    def test_reader_context_and_task_are_required(self):
        for key, value in (("reader", ""), ("reader_task", "阅读本文"), ("reader", []),
                           ("reader", "自然流畅"), ("reader_task", "能看懂")):
            doc, report = self.accepted()
            report["documents"][0]["opening"]["review"][key] = value
            self.assertTrue(review_errors(doc, report, ARTICLE))

    def test_partial_wrong_or_boolean_evidence_is_rejected(self):
        for evidence in ({"line": 1, "quote": "退货"}, {"line": True, "quote": ARTICLE.splitlines()[0]},
                         {"line": 7, "quote": "## 回答怎样生成"}, {"line": 1, "quote": "原文没有这句话。"}, None):
            doc, report = self.accepted()
            report["documents"][0]["opening"]["review"]["entry"]["evidence"] = evidence
            with self.subTest(evidence=evidence):
                self.assertTrue(any("OPG002" in e for e in review_errors(doc, report, ARTICLE)))

    def test_body_first_paragraph_allowed_for_transition_only(self):
        doc, report = self.accepted()
        self.assertIn(9, doc["opening"]["transition_lines"])
        self.assertNotIn(9, doc["opening"]["evidence_lines"])
        report["documents"][0]["opening"]["review"]["entry"]["evidence"] = {"line": 9, "quote": ARTICLE.splitlines()[8]}
        self.assertTrue(review_errors(doc, report, ARTICLE))

    def test_source_and_detector_changes_invalidate_review(self):
        doc, report = self.accepted()
        self.assertTrue(any("RDG003" in e for e in review_errors(self.document(ARTICLE+"补充。"), report, ARTICLE+"补充。")))
        report["detector"] = "reading-burden/2"
        self.assertTrue(any("RDG003" in e for e in review_errors(doc, report, ARTICLE)))

    def test_lf_crlf_bom_are_equivalent(self):
        doc, report = self.accepted()
        changed = "\ufeff" + ARTICLE.replace("\n", "\r\n")
        self.assertEqual(review_errors(self.document(changed), report, changed), [])

    def test_reference_instruction_comparison_and_direct_conclusion_can_pass(self):
        for text in ("按字段名查找请求参数。\n", "保存文件后重新运行程序。\n",
                     "选向量库前，先确认数据量与过滤要求。\n", "温度为0也不能保证事实正确。\n"):
            doc, report = self.accepted(text)
            self.assertEqual(review_errors(doc, report, text), [])
            self.assertTrue(doc["opening"]["required"])

    def test_single_sentence_can_support_all_checks_without_distinct_quotes(self):
        text = "查看错误码即可定位下载失败的处理方式。\n"
        doc, report = self.accepted(text)
        self.assertEqual(review_errors(doc, report, text), [])

    def test_no_heading_does_not_allow_late_body_to_replace_opening(self):
        doc = self.document("第一段提出下载失败。\n\n第二段解释原因。\n\n第三段是后文。\n")
        self.assertEqual(doc["opening"]["evidence_lines"], [1])
        self.assertEqual(doc["opening"]["transition_lines"], [1, 3])

    def test_heading_first_does_not_allow_whole_chapter_as_opening(self):
        doc = self.document("## 下载失败\n\n先看错误码。\n\n再核对路径。\n\n最后重试。\n")
        self.assertEqual(doc["opening"]["evidence_lines"], [3])
        self.assertEqual(doc["opening"]["transition_lines"], [3, 5])

    def test_code_comments_metadata_and_images_are_not_prose_evidence(self):
        for text in ("```python\nprint('hello')\n```\n", "    print('hello')\n",
                     "<!-- 注释不是开头 -->\n", "---\ntitle: 元数据\n---\n", "![示意图](image.webp)\n"):
            with self.subTest(text=text):
                doc = self.document(text)
                self.assertFalse(doc["opening"]["required"])
                self.assertEqual(review_errors(doc, None, text), [])

    def test_code_line_inside_preamble_cannot_be_evidence(self):
        text = "先看出错的调用。\n\n```python\nprint(1)\n```\n\n## 原因\n\n解释调用。\n"
        doc, report = self.accepted(text)
        report["documents"][0]["opening"]["review"]["entry"]["evidence"] = {"line": 4, "quote": "print(1)"}
        self.assertTrue(review_errors(doc, report, text))

    def test_template_is_independent_and_has_no_implied_approval(self):
        doc = self.document()
        saved = copy.deepcopy(doc)
        report = report_template([doc])
        self.assertEqual(doc, saved)
        self.assertEqual(report["documents"][0]["opening"]["review"]["status"], "pending")

    def test_cli_without_candidates_blocks_then_complete_record_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            note = Path(tmp)/"note.md"
            report_file = Path(tmp)/"review.json"
            note.write_text(ARTICLE, encoding="utf-8")
            command = [sys.executable, str(Path(__file__).resolve().parents[1]/"scripts/check_notes.py"), str(note)]
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"OPG001", result.stdout)
            doc, report = self.accepted()
            report["documents"][0]["path"] = str(note.resolve())
            report_file.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(command+["--reading-review", str(report_file)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
