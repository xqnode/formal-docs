"""Opening evidence checks warn about narration, never require a fixed opening."""

import tempfile
import unittest
from pathlib import Path

from scripts.check_notes import check_file, load_rules


class EvidenceFramingTests(unittest.TestCase):
    def check(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.md"
            path.write_text(text, encoding="utf-8")
            return [item for item in check_file(path, {}, None, load_rules())
                    if item.kind == "证据边界"]

    def test_unframed_incident_is_a_warning(self):
        findings = self.check("知识库已经接入向量检索，系统却找来另一台设备的说明。\n")
        self.assertEqual([(item.level, item.line) for item in findings], [("WARN", 1)])
        self.assertIn("EVD101", findings[0].detail)

    def test_later_disclaimer_cannot_retroactively_frame_incident(self):
        findings = self.check("系统却返回了错误的设备说明。\n\n下面比较两种检索。\n\n本文全部为人工构造。\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].line, 1)

    def test_disclaimer_after_incident_in_same_paragraph_is_not_a_prefix(self):
        self.assertTrue(self.check("系统却返回错误结果。这是一个假设场景。\n"))

    def test_hypothetical_opening_and_possible_outcome_pass(self):
        self.assertFalse(self.check("假设一个设备问答场景：系统却返回另一型号的说明。改用全文检索后，型号可能更容易匹配。\n"))

    def test_assumption_does_not_justify_inevitable_result(self):
        findings = self.check("假设一个检索场景：改用向量检索后，系统一定返回正确资料。\n")
        self.assertEqual(len(findings), 1)
        self.assertIn("EVD102", findings[0].detail)

    def test_assumption_context_continues_into_next_opening_paragraph(self):
        findings = self.check("假设一个设备问答场景。\n\n系统必然返回正确结果。\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].line, 3)

    def test_negated_certainty_is_not_an_error(self):
        self.assertFalse(self.check("假设一个检索场景。系统不一定返回正确资料，结果并非必然正确，也不能保证成功。\n"))

    def test_runtime_record_is_a_source_hint_not_an_automated_proof(self):
        self.assertFalse(self.check("根据运行记录（版本 v1、输入 E104）：系统却返回了另一型号的说明。\n"))

    def test_external_case_has_attribution_at_first_mention(self):
        self.assertFalse(self.check("据[官方故障报告](https://example.org/report)，系统却返回了错误结果。\n"))

    def test_unverified_disclaimer_is_not_runtime_evidence(self):
        self.assertTrue(self.check("没有实测记录，系统却返回了错误结果。\n"))

    def test_concept_opening_does_not_need_hypothesis_marker(self):
        self.assertFalse(self.check("全文检索与向量检索采用不同的相关性信号。选择方案需要比较证据覆盖与成本。\n"))

    def test_code_and_quoted_material_are_preserved(self):
        self.assertFalse(self.check('> 系统却返回错误结果。\n\n```text\n系统却返回错误结果。\n```\n\n`系统却返回错误结果` 是一段待讨论的原文。\n'))

    def test_frontmatter_and_title_do_not_consume_opening(self):
        findings = self.check('---\ntitle: 系统却返回错误结果\n---\n\n## 检索选型\n\n系统却返回另一型号的说明。\n')
        self.assertEqual([(item.level, item.line) for item in findings], [("WARN", 7)])

    def test_checks_are_limited_to_opening_not_every_section(self):
        self.assertFalse(self.check("全文检索基于词项。\n\n向量检索比较向量。\n\n## 故障原文\n\n系统却返回错误结果。\n"))

    def test_evd103_flags_full_doc_group_generalization_and_unbacked_exaggeration(self):
        text = (
            "## 背景\n\n基础检索实现简单。\n\n"
            "## 常见问题\n\n很多开发者都写过基础 RAG Demo。\n\n"
            "切到新索引后性能提升数倍，90% 的场景都能直接上线。\n"
        )
        findings = self.check(text)
        self.assertEqual([(item.level, item.line) for item in findings], [("WARN", 7), ("WARN", 9)])
        self.assertTrue(all("EVD103" in item.detail for item in findings))

    def test_evd103_allows_objective_boundaries_attribution_and_code_quotes(self):
        text = (
            "基础向量检索在精确错误码场景下容易漏检。\n\n"
            "据[年度报告](https://example.org/survey)，大多数团队都采用了混合检索。\n\n"
            "> 很多开发者都写过基础 Demo。\n\n"
            "```text\n很多开发者都写过基础 Demo，性能提升数倍。\n```\n"
        )
        self.assertFalse(self.check(text))

    def test_ai_fluff_error_blocks_reader_mind_reading_and_strawman_bashing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.md"
            path.write_text(
                "你可能会想为什么不用图数据库。\n\n"
                "市面上绝大多数教程都只会讲纯向量检索。\n\n"
                "常规多范式架构通常组合多个存储引擎。\n",
                encoding="utf-8",
            )
            errors = [item for item in check_file(path, {}, None, load_rules()) if item.level == "ERROR"]
            self.assertEqual([item.line for item in errors], [1, 3])


if __name__ == "__main__":
    unittest.main()
