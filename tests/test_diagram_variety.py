"""Tests for DIAG101-DIAG102 editable SVG diagram-variety checks."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_notes  # noqa: E402
import diagram_variety  # noqa: E402


class DiagramVarietyTest(unittest.TestCase):
    def test_missing_diagram_type_triggers_diag101(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_dir = root / "images"
            img_dir.mkdir()
            (img_dir / "10-flow.svg").write_text("<svg viewBox='0 0 100 100'></svg>\n", encoding="utf-8")
            (img_dir / "10-flow.webp").write_bytes(b"RIFF")
            # Pure raster screenshot without sibling .svg must NOT trigger DIAG101
            (img_dir / "10-swagger.webp").write_bytes(b"RIFF")
            doc = root / "10. 示例.md"
            text = "## 1. 架构\n\n![主图](images/10-flow.webp)\n\n![截图](images/10-swagger.webp)\n"
            doc.write_text(text, encoding="utf-8")

            hits = diagram_variety.check_diagram_variety(doc, text, check_notes.markdown_lines)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0][0], "WARN")
            self.assertEqual(hits[0][1], 3)
            self.assertIn("DIAG101", hits[0][3])

    def test_adjacent_and_intra_lesson_duplicate_triggers_diag102(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_dir = root / "images"
            img_dir.mkdir()
            (img_dir / "09-a.svg").write_text(
                "<!-- diagram-type: filter-funnel -->\n<svg></svg>\n", encoding="utf-8"
            )
            (img_dir / "09-a.webp").write_bytes(b"RIFF")
            (img_dir / "10-a.svg").write_text(
                "<!-- diagram-type: filter-funnel -->\n<svg></svg>\n", encoding="utf-8"
            )
            (img_dir / "10-a.webp").write_bytes(b"RIFF")
            (img_dir / "10-b.svg").write_text(
                "<!-- diagram-type: filter-funnel -->\n<svg></svg>\n", encoding="utf-8"
            )
            (img_dir / "10-b.webp").write_bytes(b"RIFF")

            doc09 = root / "09. 上一节.md"
            doc09.write_text("## 1. 架构\n\n![图](images/09-a.webp)\n", encoding="utf-8")
            doc10 = root / "10. 本节.md"
            text10 = "## 1. 架构\n\n![图A](images/10-a.webp)\n\n![图B](images/10-b.webp)\n"
            doc10.write_text(text10, encoding="utf-8")

            hits = diagram_variety.check_diagram_variety(doc10, text10, check_notes.markdown_lines)
            rules = [(lvl, line, d.split()[0]) for lvl, line, _, d in hits]
            # 10-a collides with 09-a; 10-b collides with both 10-a (intra) and 09-a (prev)
            self.assertEqual(rules, [
                ("WARN", 3, "DIAG102"),
                ("WARN", 5, "DIAG102"),
                ("WARN", 5, "DIAG102"),
            ])

    def test_distinct_types_pass_with_check_notes_integration(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_dir = root / "images"
            img_dir.mkdir()
            (img_dir / "09-a.svg").write_text(
                "<!-- diagram-type: filter-funnel -->\n<svg></svg>\n", encoding="utf-8"
            )
            (img_dir / "10-a.svg").write_text(
                "<!-- diagram-type: protocol-handshake -->\n<svg></svg>\n", encoding="utf-8"
            )
            (img_dir / "10-b.svg").write_text(
                "<!-- diagram-type: idempotency-matrix -->\n<svg></svg>\n", encoding="utf-8"
            )
            (root / "09. 上一节.md").write_text("## 1. 架构\n\n![图](images/09-a.svg)\n", encoding="utf-8")
            doc10 = root / "10. 本节.md"
            doc10.write_text(
                "## 1. 架构\n\n![图A](images/10-a.svg)\n\n![图B](images/10-b.svg)\n\n"
                "行内示例 `![忽略](images/missing.svg)` 与外链 ![外链](https://example.com/a.svg)。\n",
                encoding="utf-8",
            )
            findings = check_notes.check_file(doc10, {}, False)
            diag = [f for f in findings if f.kind == "图型多样性"]
            self.assertEqual(diag, [])

    def test_url_encoded_path_and_code_fence_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_dir = root / "images"
            img_dir.mkdir()
            (img_dir / "10 flow.svg").write_text("<svg></svg>\n", encoding="utf-8")
            (img_dir / "10 flow.webp").write_bytes(b"RIFF")
            doc = root / "10. 示例.md"
            text = (
                "## 1. 架构\n\n"
                "```markdown\n![代码块内忽略](images/10%20flow.webp)\n```\n\n"
                "![正文引用](images/10%20flow.webp \"图标题\")\n"
            )
            doc.write_text(text, encoding="utf-8")
            hits = diagram_variety.check_diagram_variety(doc, text, check_notes.markdown_lines)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0][1], 7)
            self.assertIn("DIAG101", hits[0][3])

    def test_escaped_alt_escaped_parens_protocol_relative_and_lesson_00(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_dir = root / "images"
            img_dir.mkdir()
            (img_dir / "real.svg").write_text("<svg></svg>\n", encoding="utf-8")
            (img_dir / "foo(bar).svg").write_text("<svg></svg>\n", encoding="utf-8")
            (img_dir / "00-intro.svg").write_text(
                "<!-- diagram-type: filter-funnel -->\n<svg></svg>\n", encoding="utf-8"
            )
            (img_dir / "01-start.svg").write_text(
                "<!-- diagram-type: filter-funnel -->\n<svg></svg>\n", encoding="utf-8"
            )
            (root / "00. 导论.md").write_text("## 1. 导论\n\n![图](images/00-intro.svg)\n", encoding="utf-8")
            doc01 = root / "01. 入门.md"
            text01 = (
                "## 1. 入门\n\n"
                "![说明 \\](示例)](images/real.svg)\n\n"
                "![括号](images/foo\\(bar\\).svg)\n\n"
                "![外链](//cdn.example/share/a.svg)\n\n"
                "![撞脸](images/01-start.svg)\n"
            )
            doc01.write_text(text01, encoding="utf-8")
            hits = diagram_variety.check_diagram_variety(doc01, text01, check_notes.markdown_lines)
            rules = [(lvl, line, d.split()[0]) for lvl, line, _, d in hits]
            self.assertEqual(rules, [
                ("WARN", 3, "DIAG101"),
                ("WARN", 5, "DIAG101"),
                ("WARN", 9, "DIAG102"),
            ])

    def test_svg_density_diag103_diag104_and_ignore(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_dir = root / "images"
            img_dir.mkdir()
            dense_text = "说明文字" * 200  # 800 chars > 750 ERROR
            (img_dir / "10-dense.svg").write_text(
                "<!-- diagram-type: dense-flow -->\n"
                "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1120 600'>\n"
                "  <rect x='40' y='80' width='320' height='150'/>\n"
                "  <text x='60' y='110'>卡片标题</text>\n"
                "  <text x='60' y='135'>第2行说明</text>\n"
                "  <text x='60' y='160'>第3行说明</text>\n"
                f"  <text x='60' y='185'>{dense_text}</text>\n"
                "</svg>\n",
                encoding="utf-8",
            )
            (img_dir / "10-ignored.svg").write_text(
                "<!-- diagram-type: dense-exempt -->\n"
                '<!-- formal-docs: diagram-density-ignore rules="DIAG103,DIAG104" reason="完整对照图需保留标签" -->\n'
                "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1120 600'>\n"
                "  <rect x='40' y='80' width='320' height='150'/>\n"
                "  <text x='60' y='110'>卡片标题</text>\n"
                "  <text x='60' y='135'>第2行</text>\n"
                "  <text x='60' y='160'>第3行</text>\n"
                f"  <text x='60' y='185'>{dense_text}</text>\n"
                "</svg>\n",
                encoding="utf-8",
            )
            doc = root / "10. 密度测试.md"
            text = "## 1. 架构\n\n![密图](images/10-dense.svg)\n\n![豁免图](images/10-ignored.svg)\n"
            doc.write_text(text, encoding="utf-8")
            hits = diagram_variety.check_diagram_variety(doc, text, check_notes.markdown_lines)
            summary = [(lvl, d.split()[0]) for lvl, _, _, d in hits]
            self.assertIn(("ERROR", "DIAG103"), summary)
            self.assertIn(("WARN", "DIAG104"), summary)
            self.assertIn(("INFO", "DIAG103"), summary)
            self.assertIn(("INFO", "DIAG104"), summary)


if __name__ == "__main__":
    unittest.main()
