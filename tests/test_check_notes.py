import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import check_file, load_config_with_dir, load_rules


class CheckNotesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.rules = load_rules()

    def tearDown(self):
        self.temp.cleanup()

    def write_note(self, text: str, relative: str = "note.md") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_long_multiline_arrow_flow_warns_for_rendered_diagram(self):
        note = self.write_note(
            "## 1. 路径\n\n```text\n原文件\n  → 提取文字\n  → 切分片段\n  → 生成向量\n  → 保存索引\n```\n"
        )
        findings = check_file(note, {}, None, self.rules)
        self.assertTrue(any(item.level == "WARN" and item.kind == "流程图" for item in findings))

    def test_short_text_flow_and_mermaid_are_not_flow_warnings(self):
        note = self.write_note(
            "## 1. 路径\n\n```text\n执行报错 → 是 1054？ → 修复一次\n                   → 否：直接报错\n```\n\n```mermaid\nflowchart TD\n  A --> B\n```\n"
        )
        findings = check_file(note, {}, None, self.rules)
        self.assertFalse(any(item.kind == "流程图" for item in findings))

    def test_scans_markdown_fences_but_skips_code_fences(self):
        note = self.write_note(
            "## 1. 标题\n"
            "```markdown\n讲解点：你可以运行这个例子。\n```\n"
            "```python\n# 讲解点：你\n```\n"
        )
        findings = check_file(note, {}, None, self.rules)
        categories = [item.kind for item in findings]
        self.assertIn("内部用语", categories)
        self.assertIn("人称", categories)
        self.assertEqual(sum(item.kind == "内部用语" for item in findings), 1)
        self.assertEqual(sum(item.kind == "人称" for item in findings), 1)

    def test_quote_and_data_exemptions_apply_to_pronouns(self):
        note = self.write_note(
            "## 1. 标题\n"
            "> 你和我来自引用内容。\n"
            "INSERT INTO `t` VALUES ('你');\n"
            "正文里避免你我称呼。\n"
        )
        findings = check_file(note, {}, None, self.rules)
        pronouns = [item for item in findings if item.kind == "人称"]
        self.assertEqual(len(pronouns), 1)
        self.assertEqual(pronouns[0].line, 4)

    def test_context_sensitive_terms_are_warnings_not_errors(self):
        note = self.write_note("## 1. 标题\n本集可敲可不敲。\n")
        findings = check_file(note, {}, None, self.rules)
        levels = [item.level for item in findings if item.kind == "语境用语"]
        self.assertEqual(levels, ["WARN", "WARN"])

    def test_lesson_sequencing_terms_are_warnings(self):
        note = self.write_note("## 1. 标题\n先讲第一个道理：只读是刻意的。\n")
        findings = check_file(note, {}, None, self.rules)
        hits = [item for item in findings if item.kind == "语境用语"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].level, "WARN")

    def test_plain_fence_is_treated_as_code_not_prose(self):
        note = self.write_note("## 1. 标题\n```plain\nDATABASE_URL=你的密码\n```\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertNotIn("人称", [item.kind for item in findings])

    def test_html_attribute_quotes_are_ignored(self):
        note = self.write_note('## <font style="color:red">1. 标题</font>\n正文。\n')
        findings = check_file(note, {}, None, self.rules)
        self.assertNotIn("引号", [item.kind for item in findings])

    def test_finds_project_config_in_parent_directory(self):
        config = self.root / ".formal-docs.json"
        config.write_text(json.dumps({"banned": ["PRIVATE_TERM"]}), encoding="utf-8")
        note = self.write_note("## 1. 标题\nPRIVATE_TERM\n", "docs/note.md")
        cfg, _ = load_config_with_dir(None, note)
        findings = check_file(note, cfg, None, self.rules)
        self.assertIn("项目禁用词", [item.kind for item in findings])

    def test_explicit_missing_config_fails_loudly(self):
        note = self.write_note("## 1. 标题\n")
        with self.assertRaises(FileNotFoundError):
            load_config_with_dir(self.root / "missing.json", note)

    def test_space_check_uses_config_and_cli_can_override(self):
        note = self.write_note("## 1. 标题\n中文API缺少空格。\n")
        cfg = {"space_check": True}
        enabled = check_file(note, cfg, None, self.rules)
        disabled = check_file(note, cfg, False, self.rules)
        self.assertIn("空格", [item.kind for item in enabled])
        self.assertNotIn("空格", [item.kind for item in disabled])

    def test_numbered_heading_auto_mode_handles_full_docs_and_fragments(self):
        full = self.write_note("## 1. 第一节\n## 3. 跳号\n")
        fragment = self.write_note("## 3. 摘录\n", "fragment.md")
        unnumbered = self.write_note("## Overview\n", "plain.md")
        full_findings = check_file(full, {}, None, self.rules)
        fragment_findings = check_file(fragment, {"first_heading_number": 3}, None, self.rules)
        plain_findings = check_file(unnumbered, {}, None, self.rules)
        self.assertIn("编号", [item.kind for item in full_findings])
        self.assertNotIn("编号", [item.kind for item in fragment_findings])
        self.assertNotIn("编号", [item.kind for item in plain_findings])

    def test_heading_examples_inside_fences_do_not_control_auto_mode(self):
        note = self.write_note("```markdown\n## 9. 示例\n```\n## Overview\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertNotIn("编号", [item.kind for item in findings])

    def test_quote_style_check_includes_corner_quotes(self):
        note = self.write_note('## 1. 标题\n直引号 "文本" 与中文引号「文本」。\n')
        findings = check_file(note, {}, None, self.rules)
        self.assertIn("引号", [item.kind for item in findings])

    def test_unclosed_tilde_fence_is_reported(self):
        note = self.write_note("## 1. 标题\n~~~python\nprint('x')\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertIn("围栏", [item.kind for item in findings])

    def test_instructional_style_keeps_reader_address_but_warns_first_person(self):
        note = self.write_note("你可以保存文件。\n您可以关闭窗口。\n我来演示。\n")
        findings = check_file(note, {"person_style": "instructional"}, None, self.rules)
        self.assertEqual([x.line for x in findings if x.kind == "人称"], [3])

    def test_instructional_we_is_not_spoken_or_person_warning(self):
        note = self.write_note("从这一篇开始，我们来学习 MySQL。\n我来演示。\n讲解点：操作步骤。\n")
        findings = check_file(note, {"person_style": "instructional"}, None, self.rules)
        self.assertFalse(any(x.line == 1 and x.kind in {"人称", "口播腔"} for x in findings))
        self.assertTrue(any(x.line == 2 and x.kind == "人称" for x in findings))
        self.assertTrue(any(x.line == 3 and x.level == "ERROR" for x in findings))

    def test_preserve_style_does_not_disable_internal_term_checks(self):
        note = self.write_note("你和我保留原称呼。\n讲解点：复现步骤。\n")
        findings = check_file(note, {"person_style": "preserve"}, None, self.rules)
        self.assertNotIn("人称", [x.kind for x in findings])
        self.assertTrue(any(x.kind == "内部用语" and x.level == "ERROR" for x in findings))

    def test_invalid_person_style_warns_and_uses_neutral_default(self):
        note = self.write_note("你可以保存文件。\n")
        for value in ("unknown", [], None):
            with self.subTest(value=value):
                findings = check_file(note, {"person_style": value}, None, self.rules)
                self.assertIn("配置", [x.kind for x in findings])
                self.assertIn("人称", [x.kind for x in findings])

    def test_person_style_argument_overrides_project_config(self):
        note = self.write_note("你可以保存文件。\n")
        findings = check_file(note, {"person_style": "neutral"}, None, self.rules,
                              person_style="instructional")
        self.assertNotIn("人称", [x.kind for x in findings])

    def test_bad_allow_regex_preserves_other_valid_and_default_exemptions(self):
        note = self.write_note("INSERT INTO t VALUES ('你');\n引用原文：你\n正文：你\n")
        findings = check_file(note, {"allow_line_patterns": ["^引用原文：", "["]}, None, self.rules)
        self.assertEqual([x.line for x in findings if x.kind == "人称"], [3])
        self.assertTrue(any(x.kind == "配置" and x.level == "WARN" for x in findings))

    def test_multiple_backtick_inline_code_is_not_scanned_as_prose(self):
        note = self.write_note('使用 ``print("你"); value = `x` `` 中的表达式。\n')
        findings = check_file(note, {}, None, self.rules)
        self.assertNotIn("人称", [x.kind for x in findings])

    def test_unclosed_inline_code_does_not_hide_prose(self):
        note = self.write_note("未闭合的 `代码后面仍然有你。\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertIn("人称", [x.kind for x in findings])

    def test_utf8_bom_does_not_break_heading_sequence_detection(self):
        note = self.write_note("\ufeff## 1. 开始\n## 2. 继续\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertNotIn("编号", [x.kind for x in findings])

    def test_two_spaces_for_markdown_line_break_are_preserved(self):
        note = self.write_note("合法换行。  \n多余空白。 \n")
        findings = check_file(note, {}, None, self.rules)
        self.assertEqual([x.line for x in findings if x.kind == "行尾空白"], [2])

    def test_zero_based_heading_number_is_explicitly_supported(self):
        note = self.write_note("## 0. 前置说明\n## 1. 操作\n")
        findings = check_file(note, {"first_heading_number": 0}, None, self.rules)
        self.assertFalse(any(x.kind in {"编号", "配置"} for x in findings))

    def test_timeline_term_requires_context_instead_of_being_an_error(self):
        note = self.write_note("根据事件时间绘制时间轴。\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertFalse(any(x.level == "ERROR" for x in findings))
        self.assertIn("语境用语", [x.kind for x in findings])


    def test_cli_person_style_overrides_discovered_config(self):
        note = self.write_note("你可以保存文件。\n")
        (self.root / ".formal-docs.json").write_text(
            json.dumps({"person_style": "neutral"}), encoding="utf-8",
        )
        # This test isolates person-style diagnostics, not delivery acceptance.
        command = [sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(note), "--scan-only"]
        default = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=10)
        override = subprocess.run(command + ["--person-style", "instructional"],
                                  capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(default.returncode, 0)
        self.assertEqual(override.returncode, 0)
        self.assertIn("[人称]", default.stdout)
        self.assertNotIn("[人称]", override.stdout)



    def test_h1_forms_are_errors_with_source_lines(self):
        for text, line in [("# 标题\n", 1), ("  # 标题\n", 1), ("#\n", 1),
                           ("<H1 class='title'>标题</H1>\n", 1),
                           ("标题\n====\n", 2), ("> # 引用标题\n", 1),
                           ("<h1\nclass='title'>标题</h1>\n", 1)]:
            with self.subTest(text=text):
                hits = [f for f in check_file(self.write_note(text), {}, None, self.rules) if f.kind == "H1"]
                self.assertTrue(hits)
                self.assertEqual(hits[0].level, "ERROR")
                self.assertEqual(hits[0].line, line)

    def test_heading_examples_and_comments_do_not_trigger_h1(self):
        text = ("```markdown\n# 示例\n<h1>示例</h1>\n标题\n====\n```\n"
                "~~~text\n# 原始输出\n~~~\n"
                "使用 `<h1>` 和 `# 标题` 描述语法。\n"
                "<!--\n<h1>注释</h1>\n-->\n"
                "    # 缩进代码\n## 正常标题\n#没有空格\n")
        self.assertFalse(any(f.kind == "H1" for f in check_file(self.write_note(text), {}, None, self.rules)))

    def test_comment_block_resets_blank_line_run(self):
        note = self.write_note(
            "## 1. 标题\n\n正文。\n\n"
            "<!-- 注释块：用于验证注释块前后的空行重置 -->\n\n"
            "后续正文。\n"
        )
        self.assertFalse(any(f.kind == "空行" for f in check_file(note, {}, None, self.rules)))
        doubled = self.write_note("## 1. 标题\n\n正文。\n\n\n后续正文。\n", "doubled.md")
        self.assertTrue(any(f.kind == "空行" for f in check_file(doubled, {}, None, self.rules)))

    def test_setext_does_not_bridge_fences_or_blank_lines(self):
        for text in ["正文\n\n====\n", "正文\n```text\n输出\n```\n====\n", "## 标题\n====\n"]:
            with self.subTest(text=text):
                self.assertFalse(any(f.kind == "H1" for f in check_file(self.write_note(text), {}, None, self.rules)))

    def test_raw_output_is_preserved_without_prose_findings(self):
        for language in ["text", "txt", "output", "plain", "prompt"]:
            with self.subTest(language=language):
                note = self.write_note(f"```{language}\n我的商品\n其实\n讲解点\n<h1>日志</h1>\n```\n")
                self.assertEqual(check_file(note, {}, None, self.rules), [])
        unclosed = self.write_note("```text\n我的输出\n")
        self.assertTrue(any(f.kind == "围栏" and f.level == "ERROR" for f in check_file(unclosed, {}, None, self.rules)))

    def test_review_hints_are_opt_in_and_non_authoritative(self):
        text = ("## 操作\n```bash\nGET catalog:known\n```\n"
                "[命令说明](https://example.com/docs)\n"
                "## 排错\n检查 `GET`、`catalog:known` 和 `catalog:new`。\n"
                "`WRONGTYPE` 是本段新介绍的错误示例。\n"
                "第一篇的 `catalog:previous`。\n")
        note = self.write_note(text)
        self.assertFalse(any(f.kind in {"排错引用", "外链标注"} for f in check_file(note, {}, None, self.rules)))
        findings = check_file(note, {"check_link_labels": True, "check_troubleshooting_identifiers": True}, None, self.rules)
        review = [f for f in findings if f.kind in {"排错引用", "外链标注"}]
        self.assertEqual(len(review), 3)
        self.assertTrue(all(f.level == "INFO" for f in review))
        self.assertFalse(any('catalog:known' in f.detail or 'catalog:previous' in f.detail for f in review))

    def test_external_link_hint_skips_code_and_labelled_sources(self):
        note = self.write_note("[官方说明（英文）](https://example.com/docs)\n```text\n[原始输出](https://example.com/)\n```\n")
        self.assertFalse(any(f.kind == "外链标注" for f in check_file(note, {"check_link_labels": True}, None, self.rules)))

    def test_cli_returns_nonzero_for_h1(self):
        note = self.write_note("# 标题\n")
        result = subprocess.run([sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(note)], capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("[H1]", result.stdout)



    def test_h1_inside_list_containers_is_detected(self):
        for text in ["- # 步骤\n", "1. # 步骤\n", "- 条目\n  # 步骤\n", "- 条目\n  - 子条目\n    # 步骤\n", "- 标题\n  ====\n"]:
            with self.subTest(text=text):
                self.assertTrue(any(f.kind == "H1" for f in check_file(self.write_note(text), {}, None, self.rules)))

    def test_indented_list_code_and_root_underline_are_not_h1(self):
        for text in ["- 条目\n\n      # 缩进代码\n", "-     # 缩进代码\n", "- 条目\n====\n", "> 引用\n====\n"]:
            with self.subTest(text=text):
                self.assertFalse(any(f.kind == "H1" for f in check_file(self.write_note(text), {}, None, self.rules)))



    def test_quoted_fenced_examples_do_not_trigger_h1(self):
        text = "> ```html\n> <h1>示例</h1>\n> ```\n> ```text\n> 我的商品\n> 其实\n> ```\n"
        self.assertEqual(check_file(self.write_note(text), {}, None, self.rules), [])

    def test_list_state_does_not_leak_into_a_new_quote_container(self):
        note = self.write_note("- 条目\n>     # 引用中的缩进代码\n")
        self.assertFalse(any(f.kind == "H1" for f in check_file(note, {}, None, self.rules)))

    def test_list_fenced_examples_preserve_code_and_source_lines(self):
        for text in [
            "- ```html\n  <h1>示例</h1>\n  ```\n",
            "1. ~~~html\n   <h1>示例</h1>\n   ~~~\n",
            "- 条目\n  - ```html\n    <h1>示例</h1>\n    ```\n",
            "> - ```html\n>   <h1>示例</h1>\n>   ```\n",
            "- > ```html\n  > <h1>示例</h1>\n  > ```\n",
        ]:
            with self.subTest(text=text):
                findings = check_file(self.write_note(text + "# 正文标题\n"), {}, None, self.rules)
                self.assertEqual([(f.kind, f.line) for f in findings],
                                 [("H1", len(text.splitlines()) + 1)])

    def test_list_markdown_fences_still_scan_prose_but_not_headings(self):
        note = self.write_note("- ```markdown\n  # 示例标题\n  讲解点：你\n  ```\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertTrue(any(f.kind == "内部用语" and f.line == 3 for f in findings))
        self.assertTrue(any(f.kind == "人称" and f.line == 3 for f in findings))
        self.assertFalse(any(f.kind in {"H1", "围栏"} for f in findings))

    def test_unclosed_list_fence_reports_actual_opening_line(self):
        note = self.write_note("## 操作\n- ```html\n  <h1>示例</h1>\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertEqual([(f.kind, f.line) for f in findings], [("围栏", 2)])

    def test_list_markers_inside_code_do_not_close_fence(self):
        note = self.write_note("- ```text\n  - ```\n  <h1>示例</h1>\n  ```\n")
        self.assertEqual(check_file(note, {}, None, self.rules), [])

    def test_list_fences_do_not_enable_numbering_or_link_hints(self):
        note = self.write_note(
            "- ```text\n  ## 99. 示例\n  [示例](https://example.com/)\n  ```\n## Overview\n"
        )
        findings = check_file(note, {"check_link_labels": True}, None, self.rules)
        self.assertEqual(findings, [])

    def test_cli_relative_document_discovers_parent_project_config(self):
        note = self.write_note("PRIVATE_TERM\n你可以操作。\n", "docs/note.md")
        (self.root / ".formal-docs.json").write_text(
            json.dumps({"banned": ["PRIVATE_TERM"], "person_style": "instructional"}),
            encoding="utf-8",
        )
        result = subprocess.run(
            [sys.executable, "-B", str(SKILL_ROOT / "scripts/check_notes.py"), "note.md"],
            cwd=note.parent, capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("[项目禁用词]", result.stdout)
        self.assertNotIn("[人称]", result.stdout)

    def test_quote_markers_inside_root_fences_are_literal(self):
        for text in [
            "```text\n> ```\n# literal title\n讲解点：原始输出\n```\n",
            "~~~text\n> ~~~\n<h1>示例</h1>\n~~~\n",
        ]:
            with self.subTest(text=text):
                self.assertEqual(check_file(self.write_note(text), {}, None, self.rules), [])

    def test_container_exit_ends_fence_without_swallowing_prose(self):
        for prefix in ["> ```text\n> literal\n", "- ```text\n  literal\n",
                       "> - ```text\n>   literal\n"]:
            with self.subTest(prefix=prefix):
                findings = check_file(
                    self.write_note(prefix + "# Real title\n讲解点：正文\n"), {}, None, self.rules,
                )
                self.assertTrue(any(f.kind == "H1" and f.line == 3 for f in findings))
                self.assertTrue(any(f.kind == "内部用语" and f.line == 4 for f in findings))
                self.assertFalse(any(f.kind == "围栏" for f in findings))

    def test_indented_fence_markers_do_not_swallow_following_prose(self):
        for indent in ["    ", "\t"]:
            with self.subTest(indent=repr(indent)):
                note = self.write_note(indent + "```text\n\n# Real title\n讲解点：正文\n")
                findings = check_file(note, {}, None, self.rules)
                self.assertTrue(any(f.kind == "H1" and f.line == 3 for f in findings))
                self.assertTrue(any(f.kind == "内部用语" and f.line == 4 for f in findings))
                self.assertFalse(any(f.kind == "围栏" for f in findings))

    def test_three_space_fences_and_list_continuation_remain_supported(self):
        for text in ["   ```html\n<h1>示例</h1>\n   ```\n",
                     "- 操作\n\n  ```html\n  <h1>示例</h1>\n  ```\n"]:
            with self.subTest(text=text):
                self.assertEqual(check_file(self.write_note(text), {}, None, self.rules), [])

    def test_literal_quote_fence_does_not_leak_numbering_or_link_hints(self):
        note = self.write_note(
            "```text\n> ```\n## 99. 示例\n[示例](https://example.com/)\n```\n## Overview\n"
        )
        self.assertEqual(check_file(note, {"check_link_labels": True}, None, self.rules), [])

    def test_empty_list_item_retains_fence_container(self):
        for marker, indent in [("-", "  "), ("1.", "   ")]:
            with self.subTest(marker=marker):
                text = f"{marker}\n{indent}```text\n{indent}output\n# Real title\n讲解点：正文\n"
                findings = check_file(self.write_note(text), {}, None, self.rules)
                self.assertTrue(any(f.kind == "H1" and f.line == 4 for f in findings))
                self.assertTrue(any(f.kind == "内部用语" and f.line == 5 for f in findings))
                self.assertFalse(any(f.kind == "围栏" for f in findings))

    def test_indentation_cannot_interrupt_an_existing_paragraph(self):
        continuation = self.write_note("正文。\n    讲解点：你\n")
        findings = check_file(continuation, {}, None, self.rules)
        self.assertTrue(any(f.kind == "内部用语" and f.line == 2 for f in findings))
        self.assertTrue(any(f.kind == "人称" and f.line == 2 for f in findings))
        separated = self.write_note("正文。\n\n    讲解点：你\n")
        self.assertEqual(check_file(separated, {}, None, self.rules), [])

    def test_heading_underlines_and_thematic_breaks_end_paragraphs(self):
        for prefix in ["---\n", "* * *\n", "___\n", "标题\n---\n", "标题\n====\n"]:
            with self.subTest(prefix=prefix):
                text = prefix + "    讲解点：你\n"
                findings = check_file(self.write_note(text), {}, None, self.rules)
                self.assertFalse(any(f.kind in {"内部用语", "人称"} for f in findings))

    def test_h1_in_mixed_list_and_quote_containers_is_detected(self):
        for text, expected_line in [
            ("- > # Real title\n", 1),
            ("1. > # Real title\n", 1),
            ("> - > <h1>标题</h1>\n", 1),
            ("- > 标题\n  > ====\n", 2),
        ]:
            with self.subTest(text=text):
                findings = check_file(self.write_note(text), {}, None, self.rules)
                self.assertEqual([(f.kind, f.line) for f in findings], [("H1", expected_line)])

    def test_mixed_container_code_is_not_misreported_as_h1(self):
        for text in ["- >     # literal title\n", "- > ```html\n  > <h1>示例</h1>\n  > ```\n",
                     "- > 标题\n====\n"]:
            with self.subTest(text=text):
                self.assertFalse(any(f.kind == "H1" for f in check_file(self.write_note(text), {}, None, self.rules)))

    def test_comment_fences_cannot_swallow_following_prose(self):
        for comment in ["<!--\n```text\n# hidden title\n-->\n",
                        "<!--\n~~~markdown\n讲解点：隐藏内容\n-->\n",
                        "<!-- ```text -->\n"]:
            with self.subTest(comment=comment):
                note = self.write_note(comment + "# Real title\n讲解点：正文\n")
                findings = check_file(note, {}, None, self.rules)
                next_line = len(comment.splitlines()) + 1
                self.assertEqual([(f.kind, f.line) for f in findings],
                                 [("H1", next_line), ("内部用语", next_line + 1)])

    def test_comment_blocks_in_containers_end_with_their_container(self):
        for prefix in ["- <!--\n  ```text\n", "> <!--\n> ```text\n",
                       "- > <!--\n  > ```text\n"]:
            with self.subTest(prefix=prefix):
                note = self.write_note(prefix + "# Real title\n讲解点：正文\n")
                findings = check_file(note, {}, None, self.rules)
                self.assertEqual([(f.kind, f.line) for f in findings],
                                 [("H1", 3), ("内部用语", 4)])

    def test_comment_examples_in_code_are_literal(self):
        for text in ["```text\n<!--\n```\n# Real title\n",
                     "    <!--\n\n# Real title\n",
                     "`<!--`\n# Real title\n"]:
            with self.subTest(text=text):
                findings = check_file(self.write_note(text), {}, None, self.rules)
                self.assertTrue(any(f.kind == "H1" and f.line == len(text.splitlines()) for f in findings))
                self.assertFalse(any(f.kind == "围栏" for f in findings))

    def test_comments_do_not_enable_numbering_or_link_hints(self):
        text = "<!--\n```text\n## 99. 隐藏标题\n[示例](https://example.com/)\n-->\n## Overview\n"
        findings = check_file(self.write_note(text), {"check_link_labels": True}, None, self.rules)
        self.assertEqual(findings, [])

    def test_unclosed_html_comment_does_not_open_a_fence(self):
        note = self.write_note("<!--\n```text\n# hidden title\n讲解点：隐藏内容\n")
        self.assertEqual(check_file(note, {}, None, self.rules), [])

    def test_comment_block_terminator_clears_prior_inline_comment_state(self):
        note = self.write_note("说明 <!--\n<!-- 注释 -->\n# Real title\n")
        findings = check_file(note, {}, None, self.rules)
        self.assertEqual([(f.kind, f.line) for f in findings], [("H1", 3)])

    def test_setext_cannot_cross_distinct_list_items_with_identical_shapes(self):
        for text in ["- > title\n- > ====\n", "1. > title\n2. > ====\n",
                     "- title\n- ====\n"]:
            with self.subTest(text=text):
                self.assertFalse(any(f.kind == "H1" for f in check_file(self.write_note(text), {}, None, self.rules)))
        continuation = self.write_note("- > title\n  > ====\n")
        findings = check_file(continuation, {}, None, self.rules)
        self.assertEqual([(f.kind, f.line) for f in findings], [("H1", 2)])

    def test_screenshot_placeholder_comments_and_tags_are_errors(self):
        cases = [
            ("<!-- 待截图 S01 | 网络面板 | 操作：提交 | 保留：payload | 核对：有字段 -->\n", 1),
            ("<!--\n待截图 S02 | 列表页\n-->\n", 2),
            ("<!--\nTODO：\n补截图\n-->\n", 2),
            ("操作结果如下：<!-- 待截图 S03 -->\n", 1),
            ("操作结果如下：<!--\n待截图 S04\n-->\n", 2),
            ("> <!-- 待截图 S05 | 引用块内 -->\n", 1),
            ("- <!-- 此处配图：状态流转 -->\n", 1),
            ("<!-- TODO: 补截图 -->\n", 1),
            ("![待截图：登录页面](图/login.webp)\n", 1),
            ("![订单列表]()\n", 1),
            ("待截图：订单列表\n", 1),
            ("结果展示（待截图）如下。\n", 1),
            ("本步骤待补截图后再核对。\n", 1),
        ]
        for text, expected_line in cases:
            with self.subTest(text=text):
                note = self.write_note(text)
                hits = [f for f in check_file(note, {}, None, self.rules) if f.kind == "截图占位"]
                self.assertEqual([(h.level, h.line) for h in hits], [("ERROR", expected_line)])

    def test_valid_screenshots_inline_examples_and_directives_do_not_trigger_placeholder_error(self):
        img_path = self.root / "图/19-对话阶段交接.webp"
        img_path.parent.mkdir(parents=True, exist_ok=True)
        img_path.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
        note = self.write_note(
            "## 1. 运行结果\n\n"
            "不要在正文写 `<!-- 待截图 S01 -->` 或 `（待截图）` 占位标记。\n\n"
            "跨行反引号语法示例：`<!--\n待截图 S01 -->` 仅作说明。\n\n"
            "<!-- formal-docs: burden-gate-ignore rules=\"RD202\" reason=\"保留完整示例，不含待截图\" -->\n"
            "```text\n结果日志\n```\n\n"
            "```html\n<!-- 待截图 S01 | 示例代码块 -->\n```\n\n"
            "    <!-- 待截图 S02 | 缩进代码块 -->\n\n"
            "<!-- 等待截图插件就绪后保存结果 -->\n"
            "系统会等待截图任务完成后返回图片路径。\n\n"
            "![圈选待截图区域时的界面](图/region.webp)\n\n"
            "![对话页展示查询分析结果与动作计划卡片](图/19-对话阶段交接.webp)\n"
        )
        findings = check_file(note, {}, None, self.rules)
        self.assertFalse(any(f.kind == "截图占位" for f in findings))

    def test_cli_draft_fails_on_screenshot_placeholder_comment(self):
        note = self.write_note("## 1. 界面结果\n\n<!-- 待截图 S01 | 页面 | 保留：表格 -->\n")
        result = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(note), "--draft"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("[截图占位]", result.stdout)

    def test_raw_br_tags_in_prose_and_tables_fail(self):
        cases = [
            ("正文第一行<br>正文第二行\n", 1),
            ("| 场景 | 说明 |\n| --- | --- |\n| 重试 | 第一步<br/>第二步 |\n", 3),
            ("| 场景 | 说明 |\n| --- | --- |\n| 重试 | 第一步<BR />第二步 |\n", 3),
            ("> 引用里的换行<br>会被拦截\n", 1),
        ]
        for text, expected_line in cases:
            with self.subTest(text=text):
                note = self.write_note(text)
                hits = [f for f in check_file(note, {}, None, self.rules) if f.kind == "排版渲染"]
                self.assertEqual([(h.level, h.line) for h in hits], [("ERROR", expected_line)])

    def test_escaped_pipe_inside_table_inline_code_fails(self):
        note = self.write_note(
            "## 1. 接口说明\n\n"
            "字段约束如下：\n"
            "| 接口 | 参数 |\n"
            "| --- | --- |\n"
            "| `POST /feedback` | `{\"rating\": 1 \\| -1}` |\n"
            "| 按钮状态 | `` `confirming \\|\\| !done` `` |\n"
        )
        hits = [f for f in check_file(note, {}, None, self.rules) if f.kind == "排版渲染"]
        self.assertEqual([(h.level, h.line) for h in hits], [("ERROR", 6), ("ERROR", 7)])

    def test_safe_br_and_pipe_contexts_are_allowed(self):
        note = self.write_note(
            "## 1. 渲染说明\n\n"
            "文档写法里不要写 `<br>` 或 `<br/>`，`branch`、`<!-- <br> -->` 也不应误报。\n\n"
            "跨行示例：`<br\n/>` 也不应误报。\n\n"
            "<!--\n多行注释里允许写 <br>\n-->\n\n"
            "正则说明：`grep 'foo\\|bar'` 在普通段落中不受表格限制。\n\n"
            "```mermaid\nflowchart TD\n  A[\"第一行<br/>第二行\"] --> B[\"完成\"]\n```\n\n"
            "```html\n<p>第一行<br>第二行</p>\n```\n\n"
            "| 条件 | 写法 |\n"
            "| --- | --- |\n"
            "| 逻辑或 | `confirming` 或 `!done` |\n"
            "| 非代码竖线 | a \\| b |\n"
            "| 注释中代码 | <!-- `x \\| y` --> `normal` |\n"
        )
        hits = [f for f in check_file(note, {}, None, self.rules) if f.kind == "排版渲染"]
        self.assertEqual(hits, [])

    def test_ai_fluff_phrases_are_errors_and_block_draft_cli(self):
        note = self.write_note(
            "## 1. 接入说明\n\n"
            "前 18 节已经搭完全栈底座，也走熟了页面、路由与常规接口的写法。\n"
            "先帮助读者建立全局认知，再守住安全底线。\n"
            "综上所述，这套底层逻辑可以无缝接入并实现全链路赋能，为后续打下坚实基础。\n"
            "此外支持全链路打通，绝不会重复触发冗余告警。\n"
        )
        findings = check_file(note, {}, None, self.rules)
        ai_errors = [f for f in findings if f.kind == "AI套话"]
        jargon_warns = [f for f in findings if f.kind == "黑话抽象"]
        fillers = [f for f in findings if f.kind == "套话"]

        self.assertTrue(all(f.level == "ERROR" for f in ai_errors))
        # L3 catches both 搭完全栈底座 and 走熟了...写法
        l3_details = [f.detail for f in ai_errors if f.line == 3]
        self.assertEqual(len(l3_details), 2, l3_details)
        self.assertTrue(any("搭完全栈底座" in d for d in l3_details))
        self.assertTrue(any("走熟了" in d for d in l3_details))
        # L4 catches both 建立全局认知 and 守住安全底线
        l4_details = [f.detail for f in ai_errors if f.line == 4]
        self.assertEqual(len(l4_details), 2, l4_details)
        # L5/L6: overlapping spans (全链路赋能 / 全链路打通 / 综上所述) do not double-fire WARN or INFO
        self.assertEqual([f for f in ai_errors if f.line == 6 and "全链路打通" in f.detail], [f for f in ai_errors if f.line == 6])
        self.assertEqual(jargon_warns, [])
        self.assertEqual(fillers, [])

        result = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(note), "--draft"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("[AI套话]", result.stdout)

    def test_jargon_terms_are_warnings_with_plain_chinese_suggestions(self):
        note = self.write_note(
            "## 1. 记录方式\n\n"
            "通过旁路方式实现零侵入日志，按天分桶并统一统计口径与接口契约。\n"
            "这套闭环方案配合兜底处理，完成服务解耦并打通数据查询，统一在入口收口。\n"
            "全链路耗时可控，内存水位稳定，大幅提升响应速度，让结果一目了然。\n"
            "缓存落盘后通过原子替换更新目标文件，原图字段直接透传，不改原有图拓扑。\n"
            "评测明细落库后跑通整链，并通过原子发布完成规则的原子切换。\n"
        )
        findings = check_file(note, {}, None, self.rules)
        self.assertFalse(any(f.level == "ERROR" for f in findings), [(f.level, f.kind, f.detail) for f in findings])
        warns = [f for f in findings if f.kind == "黑话抽象"]
        self.assertTrue(all(f.level == "WARN" and "：" in f.detail for f in warns))
        joined = "\n".join(f.detail for f in warns)
        for token in (
            "旁路", "零侵入", "分桶", "口径", "契约", "闭环", "兜底", "解耦",
            "打通", "收口", "全链路", "整链", "水位", "大幅提升", "一目了然",
            "落盘", "落库", "原子替换", "原子发布", "原子切换", "透传", "图拓扑",
        ):
            self.assertIn(f"“{token}”", joined)

        result = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(note), "--draft"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("[黑话抽象]", result.stdout)

    def test_normal_technical_terms_and_non_prose_contexts_are_not_false_positives(self):
        note = self.write_note(
            "---\n"
            "title: 全栈底座与零侵入配置\n"
            "---\n\n"
            "## 1. 系统架构与分布式链路追踪\n\n"
            "系统架构采用分布式链路追踪与全链路压测，配合令牌桶限流、漏桶整形和哈希桶索引。\n"
            "查询层需要防止缓存穿透，避免内网穿透配置泄露，页面保持表格左对齐并防止点击穿透，并通过契约测试校验返回结构。\n"
            "商品示例包含充电底座、散热底座和硬件旁路电容；流式任务按水位线推进，模型基于权重矩阵计算相似度。\n"
            "反引号示例不报错：`全栈底座`、`零侵入` 与跨行 `示例\n建立全局认知`。\n"
            "注释不报错：<!-- 守住底线 --> 以及多行 <!--\n总而言之，搭完全栈底座。\n--> 结束。\n"
            "链接与图片地址不报错：![流程图](图/19-全闭环与全栈底座.webp)、[查看说明](https://example.com/全栈底座/零侵入) 与 [ref][r1]。\n\n"
            "[r1]: https://example.com/守住底线\n\n"
            "```python\n"
            "# 搭完全栈底座，零侵入旁路分桶\n"
            "x = '建立全局认知'\n"
            "```\n\n"
            "    缩进代码：全栈底座与守住底线\n"
        )
        findings = check_file(note, {}, None, self.rules)
        style_hits = [f for f in findings if f.kind in {"AI套话", "黑话抽象"}]
        self.assertEqual(style_hits, [], [(f.level, f.line, f.kind, f.detail) for f in style_hits])

    def test_word_boundaries_and_markdown_edge_cases_from_review(self):
        # 1. Substring word boundaries and table pipes must NOT false-positive.
        safe_note = self.write_note(
            "## 1. 正常边界词\n\n"
            "读取磁盘活动时间，再下拉通知栏查看「天赋能力」。\n"
            "此设置通过接口径直传入；点击修改「接收口令」按钮。\n"
            "搭建充电底座后，为后续请求打上基础标签；在底层逻辑卷上建立文件系统。\n"
            "采用哈希分桶并在异常日志中并不难发现问题。\n\n"
            "| 为后续 | 打下基础 |\n"
            "| --- | --- |\n"
            "| 正常项 | 说明 |\n",
            "safe.md",
        )
        safe_hits = [f for f in check_file(safe_note, {}, None, self.rules) if f.kind in {"AI套话", "黑话抽象"}]
        self.assertEqual(safe_hits, [], [(f.level, f.line, f.kind, f.detail) for f in safe_hits])

        # 2. Math comparison < ... >, [标签]: prose, trailing prose after <!-- -->,
        #    unclosed <!-- before blank line, and leading --- non-frontmatter must STILL be caught!
        tricky_note = self.write_note(
            "---\n"
            "## 1. 误吞防护\n\n"
            "在 1 < x 且系统采用全栈底座时，检查 y > 0。\n"
            "[状态]: 先检查输入再建立全局认知。\n"
            "<!-- 隐藏注释 --> 综上所述。\n"
            "这一段以未配对的 <!-- 结束。\n\n"
            "总而言之，不应被漏检。\n"
            "---\n",
            "tricky.md",
        )
        tricky_hits = [(f.line, f.kind, f.detail) for f in check_file(tricky_note, {}, None, self.rules) if f.kind == "AI套话"]
        self.assertEqual([ln for ln, _, _ in tricky_hits], [4, 5, 6, 9], tricky_hits)

    def test_markdown_prose_fence_and_legacy_rules_dict_work(self):
        note = self.write_note(
            "## 1. 写作示例\n\n"
            "```markdown\n"
            "这里建立全局认知，采用零侵入方案。\n"
            "```\n"
        )
        findings = check_file(note, {}, None, self.rules)
        self.assertTrue(any(f.kind == "AI套话" and f.level == "ERROR" and f.line == 4 for f in findings))
        self.assertTrue(any(f.kind == "黑话抽象" and f.level == "WARN" and f.line == 4 for f in findings))

        legacy_rules = {
            "internal_error": [],
            "context_warn": [],
            "spoken_warn": [],
            "filler_info": [],
            "pronoun_pattern": "[你我您]",
            "prose_fence_languages": ["markdown", "md"],
        }
        self.assertEqual(check_file(note, {}, None, legacy_rules), [])

        bad_rules = dict(legacy_rules, ai_fluff_error=[{"pattern": "[unclosed"}])
        bad_findings = check_file(note, {}, None, bad_rules)
        self.assertTrue(any(f.kind == "规则配置" and f.level == "ERROR" for f in bad_findings))

    def test_text_fence_ascii_table_wide_terminal_and_series_opening(self):
        note = self.write_note(
            "第 10 节已接入基础查询。\n\n"
            "## 1. 查询结果\n\n"
            "```text\n"
            " step | source | status\n"
            "------+--------+--------\n"
            "    0 | loop   | ok\n"
            "```\n\n"
            "```text\n"
            "0 ('prepare',) ['inquiry_id', 'sales_order_id'] None\n"
            "1 ('select_suppliers',) ['inquiry_id', 'sales_order', 'sales_order_id', 'shortages'] None\n"
            "2 ('send_to_suppliers',) ['inquiry_id', 'rule_refs', 'rule_requirements', 'sales_order', 'shortages', 'suppliers'] None\n"
            "3 () ['inquiry_id', 'rule_refs', 'sales_order', 'shortages', 'status', 'suppliers'] waiting_replies\n"
            "```\n",
            "11. 持久化检查点.md",
        )
        findings = check_file(note, {}, None, self.rules)
        self.assertTrue(any(f.level == "ERROR" and "FMT301" in f.detail for f in findings), findings)
        self.assertTrue(any(f.level == "WARN" and "FMT302" in f.detail for f in findings), findings)
        self.assertTrue(any(f.level == "WARN" and "OPN101" in f.detail for f in findings), findings)

        clean_first = self.write_note("第 1 节介绍环境搭建。\n\n## 1. 启动\n", "01. 课程介绍.md")
        clean_findings = check_file(clean_first, {}, None, self.rules)
        self.assertFalse(any("OPN101" in f.detail for f in clean_findings), clean_findings)

    def test_missing_runtime_screenshot_detection_excludes_svg_diagrams(self):
        img_dir = Path(self.temp.name) / "images"
        img_dir.mkdir(exist_ok=True)
        (img_dir / "arch.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
        (img_dir / "arch.webp").write_bytes(b"RIFF")
        (img_dir / "swagger.webp").write_bytes(b"RIFF")

        no_shot = self.write_note(
            "## 1. 架构\n\n![架构](images/arch.webp)\n\n"
            "## 2. 运行验证\n\n打开 Swagger 文档并点击 Execute 执行接口。\n",
            "demo_no_shot.md",
        )
        findings = check_file(no_shot, {}, None, self.rules)
        self.assertTrue(any(f.level == "ERROR" and "SHOT101" in f.detail for f in findings), findings)

        workbench_no_shot = self.write_note(
            "## 1. 验证\n\n登录工作台并刷新浏览器核对结果。\n",
            "demo_workbench_no_shot.md",
        )
        findings_wb = check_file(workbench_no_shot, {}, None, self.rules)
        self.assertTrue(any(f.level == "ERROR" and "SHOT101" in f.detail for f in findings_wb), findings_wb)

        waived_shot = self.write_note(
            '<!-- formal-docs: runtime-shot-ignore reason="纯后端逻辑已在前节截过同页面" -->\n'
            "## 1. 验证\n\n登录工作台并刷新浏览器核对结果。\n",
            "demo_waived_shot.md",
        )
        findings_waived = check_file(waived_shot, {}, None, self.rules)
        self.assertFalse(any("SHOT101" in f.detail for f in findings_waived), findings_waived)

        with_shot = self.write_note(
            "## 1. 架构\n\n![架构](images/arch.webp)\n\n"
            "## 2. 运行验证\n\n打开 Swagger 文档并点击 Execute 执行接口。\n\n"
            "![接口响应](images/swagger.webp)\n",
            "demo_with_shot.md",
        )
        findings_ok = check_file(with_shot, {}, None, self.rules)
        self.assertFalse(any("SHOT101" in f.detail for f in findings_ok), findings_ok)

    def test_shell_inline_script_and_added_tag_spam_blocked(self):
        bad = self.write_note(
            "## 1. 验证\n\n"
            "```powershell\n"
            "@'\n"
            "import asyncio\n"
            "print('a')\n"
            "print('b')\n"
            "'@ | uv run --directory backend python -\n"
            "```\n\n"
            "```python\n"
            "def f(x):\n"
            "    a = x + 1  # 「新增」\n"
            "    b = a + 2  # 「新增」\n"
            "    return b\n"
            "```\n",
            "bad_fmt303_304.md",
        )
        findings = check_file(bad, {}, None, self.rules)
        self.assertTrue(any(f.level == "ERROR" and "FMT303" in f.detail for f in findings), findings)
        self.assertTrue(any(f.level == "ERROR" and "FMT304" in f.detail for f in findings), findings)

        bad_py_c = self.write_note(
            "## 1. 验证\n\n"
            "```powershell\n"
            "uv run python -c \"import asyncio\n"
            "async def f():\n"
            "    print(1)\n"
            "asyncio.run(f())\"\n"
            "```\n",
            "bad_fmt303_py_c.md",
        )
        self.assertTrue(
            any(f.level == "ERROR" and "FMT303" in f.detail for f in check_file(bad_py_c, {}, None, self.rules))
        )

        good = self.write_note(
            "## 1. 验证\n\n"
            "```powershell\n"
            "uv run --locked python -m unittest tests/test_demo.py -v\n"
            "uv run --locked ruff check\n"
            "```\n\n"
            "```python\n"
            "def f(x):\n"
            "    # 仅保留正常中文说明，避免行尾刷屏标记。\n"
            "    return x + 1\n"
            "```\n",
            "good_fmt303_304.md",
        )
        good_findings = check_file(good, {}, None, self.rules)
        self.assertFalse(any("FMT303" in f.detail or "FMT304" in f.detail for f in good_findings), good_findings)


if __name__ == "__main__":
    unittest.main()
