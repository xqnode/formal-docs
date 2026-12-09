"""Tests for RD305-RD306 paragraph/list complexity and DOC101-DOC104 whole-article complexity."""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_notes  # noqa: E402
import doc_complexity  # noqa: E402
import reading_burden  # noqa: E402


def _make_py_block(func_prefix: str, func_count: int, extra_ifs: int) -> str:
    parts = ["```python"]
    for idx in range(func_count):
        parts.append(f"def {func_prefix}_{idx}(x):")
        parts.append('    """Demo."""')
        for b in range(extra_ifs):
            parts.append(f"    if x == {b}:")
            parts.append(f"        return {b}")
        parts.append("    return -1")
    parts.append("```")
    return "\n".join(parts)


class DocAndParagraphComplexityTest(unittest.TestCase):
    def test_rd305_overlong_sentence_triggers_and_short_sentences_pass(self):
        short_doc = "## 1. 概述\n\n" + ("这是一句不超过二十字的短句。" * 12) + "\n"
        short_hits = reading_burden.check_prose_readability(short_doc, check_notes.markdown_lines)
        self.assertFalse(any("RD305" in detail for _, _, _, detail in short_hits))

        run_on = "## 1. 概述\n\n" + ("这是一个没有句号的一逗到底长难句片段，" * 13) + "结尾。\n"
        hits = reading_burden.check_prose_readability(run_on, check_notes.markdown_lines)
        rd305 = [item for item in hits if "RD305" in item[3]]
        self.assertEqual(len(rd305), 1)
        self.assertEqual(rd305[0][0], "ERROR")
        self.assertEqual(rd305[0][1], 3)

    def test_rd306_long_list_wall_triggers(self):
        # 6 items * ~210 chars = ~1260 chars (>= 1200 and >= 6 items)
        item = "- " + ("列表条目说明业务规则和字段来源，用于测试连续长列表墙检测。" * 7)
        md = "## 1. 清单\n\n" + "\n".join([item] * 6) + "\n"
        hits = reading_burden.check_prose_readability(md, check_notes.markdown_lines)
        rd306 = [h for h in hits if "RD306" in h[3]]
        self.assertEqual(len(rd306), 1)
        self.assertEqual(rd306[0][0], "ERROR")

        # Only 5 items should not trigger RD306
        md_5 = "## 1. 清单\n\n" + "\n".join([item] * 5) + "\n"
        hits_5 = reading_burden.check_prose_readability(md_5, check_notes.markdown_lines)
        self.assertFalse(any("RD306" in h[3] for h in hits_5))

    def test_doc101_prose_warn_and_error(self):
        para = "这是一段用于测试整篇字数的普通中文说明。" * 5  # 100 chars
        doc_warn = "## 1. 正文\n\n" + "\n\n".join([para] * 85) + "\n"
        _, hits_w = doc_complexity.analyze_doc_complexity(doc_warn, check_notes.markdown_lines)
        doc101_w = [h for h in hits_w if h[3].startswith("DOC101 ")]
        self.assertEqual(len(doc101_w), 1)
        self.assertEqual(doc101_w[0][0], "WARN")

        doc_err = "## 1. 正文\n\n" + "\n\n".join([para] * 125) + "\n"
        _, hits_e = doc_complexity.analyze_doc_complexity(doc_err, check_notes.markdown_lines)
        doc101_e = [h for h in hits_e if h[3].startswith("DOC101 ")]
        self.assertEqual(len(doc101_e), 1)
        self.assertEqual(doc101_e[0][0], "ERROR")

    def test_doc102_cumulative_sum_cc_warn_and_error(self):
        # 6 functions * cc=9 = 54 (>= 50 WARN, while each individual fn < 12)
        doc_warn = "## 1. 代码\n\n" + _make_py_block("fn", 6, 8) + "\n"
        metrics_w, hits_w = doc_complexity.analyze_doc_complexity(doc_warn, check_notes.markdown_lines)
        self.assertEqual(metrics_w["py_sum_cc"], 54)
        self.assertEqual([(lvl, d.split()[0]) for lvl, _, _, d in hits_w], [("WARN", "DOC102")])

        # 9 functions * cc=9 = 81 (>= 80 ERROR)
        doc_err = "## 1. 代码\n\n" + _make_py_block("fn", 9, 8) + "\n"
        metrics_e, hits_e = doc_complexity.analyze_doc_complexity(doc_err, check_notes.markdown_lines)
        self.assertEqual(metrics_e["py_sum_cc"], 81)
        self.assertEqual([(lvl, d.split()[0]) for lvl, _, _, d in hits_e], [("ERROR", "DOC102")])

    def test_doc103_h4_and_many_h3(self):
        doc_h4 = "## 1. 主节\n\n### 1.1 子节\n\n#### 过深四级标题\n\n说明。\n"
        metrics, hits = doc_complexity.analyze_doc_complexity(doc_h4, check_notes.markdown_lines)
        self.assertEqual(metrics["h4_plus"], 1)
        self.assertEqual([(lvl, line, d.split()[0]) for lvl, line, _, d in hits], [("WARN", 5, "DOC103")])

        # 14 H3 sections trigger DOC103
        sections = "\n\n".join(f"### 1.{i} 小节\n\n内容。" for i in range(1, 15))
        doc_h3 = f"## 1. 主节\n\n{sections}\n"
        metrics3, hits3 = doc_complexity.analyze_doc_complexity(doc_h3, check_notes.markdown_lines)
        self.assertEqual(metrics3["h3"], 14)
        self.assertEqual([(lvl, d.split()[0]) for lvl, _, _, d in hits3], [("WARN", "DOC103")])

    def test_doc104_visual_anchor_density(self):
        para = "这是一段用于测试长文视觉锚点密度的正文段落。" * 5  # 105 chars
        # 55 paragraphs = 5775 chars, 0 images => DOC104 WARN
        doc_no_img = "## 1. 长文\n\n" + "\n\n".join([para] * 55) + "\n"
        _, hits0 = doc_complexity.analyze_doc_complexity(doc_no_img, check_notes.markdown_lines)
        self.assertTrue(any(lvl == "WARN" and d.startswith("DOC104 ") for lvl, _, _, d in hits0))

        # 200+ lines with only 1 image => lines_per_visual > 180 => DOC104 WARN
        doc_sparse = "## 1. 长文\n\n![架构图](images/arch.webp)\n\n" + "\n\n".join([para] * 100) + "\n"
        _, hits1 = doc_complexity.analyze_doc_complexity(doc_sparse, check_notes.markdown_lines)
        self.assertTrue(any(lvl == "WARN" and d.startswith("DOC104 ") for lvl, _, _, d in hits1))

    def test_doc_complexity_ignore_top_comment_and_invalid_reject(self):
        doc_ok = (
            '<!-- formal-docs: doc-complexity-ignore rules="DOC102" reason="综合评测对比需展示完整评分函数" -->\n'
            "## 1. 代码\n\n" + _make_py_block("fn", 9, 8) + "\n"
        )
        _, hits_ok = doc_complexity.analyze_doc_complexity(doc_ok, check_notes.markdown_lines)
        self.assertEqual([(lvl, d.split()[0]) for lvl, _, _, d in hits_ok], [("INFO", "DOC102")])

        doc_bad = '<!-- formal-docs: doc-complexity-ignore rules="ALL" reason="跳过" -->\n## 1. 标题\n\n正文。\n'
        _, hits_bad = doc_complexity.analyze_doc_complexity(doc_bad, check_notes.markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and kind == "整篇复杂度豁免" for lvl, _, kind, _ in hits_bad))

    def test_doc_complexity_config_validation(self):
        doc = "## 1. 标题\n\n正文。\n"
        _, hits_bad = doc_complexity.analyze_doc_complexity(
            doc, check_notes.markdown_lines, {"doc_complexity": {"enabled": False}}
        )
        self.assertTrue(any(lvl == "ERROR" and kind == "整篇复杂度配置" for lvl, _, kind, _ in hits_bad))

        _, hits_inv = doc_complexity.analyze_doc_complexity(
            doc, check_notes.markdown_lines, {"doc_complexity": {"prose_warn": 15000, "prose_error": 10000}}
        )
        self.assertTrue(any(lvl == "ERROR" and kind == "整篇复杂度配置" for lvl, _, kind, _ in hits_inv))

    def test_check_notes_cli_prints_doc_profile(self):
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "sample.md"
            doc.write_text("## 1. 概述\n\n简短说明。\n", encoding="utf-8")
            buf = io.StringIO()
            old_argv = sys.argv
            try:
                sys.argv = ["check_notes.py", "--draft", str(doc)]
                with redirect_stdout(buf):
                    rc = check_notes.main()
            finally:
                sys.argv = old_argv
            self.assertEqual(rc, 0)
            self.assertIn("文档画像：", buf.getvalue())
            self.assertIn("综合负担：轻", buf.getvalue())

    def test_rd305_edge_cases_soft_wrap_inline_code_quotes_english(self):
        # Soft-wrapped 220-char Chinese sentence MUST trigger RD305
        wrapped = "## 1. 概述\n\n" + ("中" * 110) + "\n" + ("文" * 110) + "。\n"
        hits_wrap = reading_burden.check_prose_readability(wrapped, check_notes.markdown_lines)
        self.assertEqual(sum(1 for h in hits_wrap if "RD305" in h[3]), 1)

        # Inline code containing `。` must NOT break a 220-char sentence
        inline_dot = "## 1. 概述\n\n" + ("中" * 110) + "`x。y`" + ("文" * 110) + "。\n"
        hits_dot = reading_burden.check_prose_readability(inline_dot, check_notes.markdown_lines)
        self.assertEqual(sum(1 for h in hits_dot if "RD305" in h[3]), 1)

        # Two 110-char English sentences split by `! ` and `? ` must NOT merge into RD305
        eng = "## 1. Note\n\n" + ("a" * 110) + "! " + ("b" * 110) + "?\n"
        hits_eng = reading_burden.check_prose_readability(eng, check_notes.markdown_lines)
        self.assertFalse(any("RD305" in h[3] for h in hits_eng))

        # Closing quote `」` from prior sentence must not push a 199-char next sentence to 200
        quoted = "## 1. 概述\n\n他说：「好。」" + ("测" * 199) + "。\n"
        hits_q = reading_burden.check_prose_readability(quoted, check_notes.markdown_lines)
        self.assertFalse(any("RD305" in h[3] for h in hits_q))

        # File-path list with many long backtick spans must NOT false-trigger RD305
        paths = "、".join(f"`backend/app/agent/very_long_module_name_{i}.py`" for i in range(8))
        path_list = f"## 1. 改动\n\n- **更新文件**：{paths}。\n"
        hits_paths = reading_burden.check_prose_readability(path_list, check_notes.markdown_lines)
        self.assertFalse(any("RD305" in h[3] for h in hits_paths))

    def test_rd306_loose_list_ul_ol_split_and_hidden_comments(self):
        item = "- " + ("列表说明正文。" * 30)  # 210 chars
        # Loose list (blank line between items) => triggers RD306
        loose = "## 1. 清单\n\n" + "\n\n".join([item] * 6) + "\n"
        hits_loose = reading_burden.check_prose_readability(loose, check_notes.markdown_lines)
        self.assertEqual(sum(1 for h in hits_loose if "RD306" in h[3]), 1)

        # 3 UL items + 3 OL items => separate lists, must NOT merge into 6
        ol_item = "1. " + ("有序说明正文。" * 30)
        mixed = "## 1. 清单\n\n" + "\n".join([item] * 3 + [ol_item] * 3) + "\n"
        hits_mixed = reading_burden.check_prose_readability(mixed, check_notes.markdown_lines)
        self.assertFalse(any("RD306" in h[3] for h in hits_mixed))

        # Hidden HTML comments inside items must NOT count toward visible chars
        hidden = "- 字 <!-- " + ("藏" * 250) + " -->"
        md_hidden = "## 1. 清单\n\n" + "\n".join([hidden] * 6) + "\n"
        hits_hidden = reading_burden.check_prose_readability(md_hidden, check_notes.markdown_lines)
        self.assertFalse(any("RD306" in h[3] for h in hits_hidden))

    def test_doc_ignores_multiline_copyright_indented_and_bad_attrs(self):
        # Multi-line copyright comment before valid ignore => ignore still works
        md_copy = (
            "<!--\nCopyright notice\n-->\n"
            '<!-- formal-docs: doc-complexity-ignore rules="DOC103" reason="多级索引需保留四级" -->\n'
            "## 1. 主节\n\n#### 四级标题\n\n正文。\n"
        )
        _, hits_copy = doc_complexity.analyze_doc_complexity(md_copy, check_notes.markdown_lines)
        self.assertEqual([(lvl, d.split()[0]) for lvl, _, _, d in hits_copy], [("INFO", "DOC103")])

        # 4-space indented ignore example must NOT waive DOC103
        md_indent = (
            '    <!-- formal-docs: doc-complexity-ignore rules="DOC103" reason="示例" -->\n\n'
            "## 1. 主节\n\n#### 四级标题\n\n正文。\n"
        )
        _, hits_indent = doc_complexity.analyze_doc_complexity(md_indent, check_notes.markdown_lines)
        self.assertEqual([(lvl, d.split()[0]) for lvl, _, _, d in hits_indent], [("WARN", "DOC103")])

        # bad-rules attribute must report ERROR, not waive DOC103
        md_bad_attr = (
            '<!-- formal-docs: doc-complexity-ignore bad-rules="DOC103" reason="测试" -->\n'
            "## 1. 主节\n\n#### 四级标题\n\n正文。\n"
        )
        _, hits_bad = doc_complexity.analyze_doc_complexity(md_bad_attr, check_notes.markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and kind == "整篇复杂度豁免" for lvl, _, kind, _ in hits_bad))
        self.assertTrue(any(lvl == "WARN" and d.startswith("DOC103 ") for lvl, _, _, d in hits_bad))

        # Multi-line doc-complexity-ignore must report ERROR instead of silent drop
        md_multi = (
            '<!-- formal-docs: doc-complexity-ignore\n'
            'rules="DOC103" reason="跨行" -->\n'
            "## 1. 主节\n\n#### 四级标题\n\n正文。\n"
        )
        _, hits_multi = doc_complexity.analyze_doc_complexity(md_multi, check_notes.markdown_lines)
        self.assertTrue(any(lvl == "ERROR" and kind == "整篇复杂度豁免" for lvl, _, kind, _ in hits_multi))

    def test_frontmatter_blockquote_and_same_line_images(self):
        # YAML frontmatter containing a fenced python block must not pollute py_functions
        md_fm = (
            "---\n"
            "title: demo\n"
            "sample: |\n"
            "  ```python\n"
            "  def fake():\n"
            "      pass\n"
            "  ```\n"
            "---\n\n"
            "## 1. 正文\n\n"
            "![图1](a.webp) ![图2](b.webp)\n\n"
            "> " + ("引用正文内容。" * 20) + "\n"
        )
        metrics, _ = doc_complexity.analyze_doc_complexity(md_fm, check_notes.markdown_lines)
        self.assertEqual(metrics["py_functions"], 0)
        self.assertEqual(metrics["visuals"], 2)
        self.assertGreaterEqual(metrics["prose_chars"], 140)


if __name__ == "__main__":
    unittest.main()
