import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import check_file, load_rules


class CodeCommentGateTests(unittest.TestCase):
    def findings(self, code, language="python", prefix="", container="", kinds=("COM201",)):
        text = prefix + f"```{language}\n{code}\n```\n"
        if container:
            text = "\n".join(container + line for line in text.splitlines())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.md"
            path.write_text(text, encoding="utf-8")
            return [f for f in check_file(path, {}, None, load_rules()) if f.kind in kinds]

    @staticmethod
    def python_lines(count=20):
        return "\n".join(f"print({i})" for i in range(count))

    def test_threshold_is_twenty_effective_lines(self):
        self.assertEqual(self.findings(self.python_lines(19)), [])
        findings = self.findings(self.python_lines(20))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].level, "ERROR")
        self.assertEqual(findings[0].line, 1)

    def test_blank_lines_and_imports_do_not_reach_threshold(self):
        code = "import os\n\n" + "\n\n".join(self.python_lines(19).splitlines())
        self.assertEqual(self.findings(code), [])

    def test_header_and_function_docstrings_do_not_satisfy_gate(self):
        code = '\"\"\"Module purpose.\"\"\"\ndef work():\n    \"\"\"Function purpose.\"\"\"\n'
        code += "\n".join("    " + line for line in self.python_lines().splitlines())
        self.assertEqual(len(self.findings(code)), 1)

    def test_explanatory_comment_and_inline_comment_satisfy_minimum(self):
        for comment in ("# Missing data must stop the write.\n", ""):
            code = comment + self.python_lines()
            if not comment:
                code += "  # Preserve the original data for retries."
            self.assertEqual(self.findings(code), [])

    def test_directives_and_empty_comment_markers_are_not_explanations(self):
        for comment in (
            "#",
            "# noqa",
            "# type: ignore",
            "# TODO",
            "# coding: utf-8",
            "# backend/app/agent/inquiries.py（第 22–92 行，完整查询函数见第 4 节速览）",
            "# src/api/orders.ts",
            "# ... 中间为上一节已有的 image_part() ...",
            "# 「新增」",
        ):
            with self.subTest(comment=comment):
                self.assertEqual(len(self.findings(comment + "\n" + self.python_lines())), 1)

    def test_long_uncommented_span_fails_even_with_trailing_comment(self):
        # 25 consecutive uncommented lines followed by a single trailing comment must fail.
        code = (
            "# backend/app/agent/inquiries.py（本节新增）\n"
            + self.python_lines(25)
            + "\n# 仅在末尾写一条注释不能覆盖前面 25 行裸逻辑。\nprint('done')"
        )
        findings = self.findings(code)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].level, "ERROR")
        self.assertIn("连续 25 行", findings[0].detail)
        # Breaking the long stretch with a mid-section explanation satisfies COM201.
        fixed = (
            "# backend/app/agent/inquiries.py（本节新增）\n"
            + self.python_lines(12)
            + "\n# 校验草稿归属并依赖部分唯一索引原子占位。\n"
            + self.python_lines(13)
            + "\n# 异常时统一回滚占位行。\nprint('done')"
        )
        self.assertEqual(self.findings(fixed), [])

    def test_web_file_header_and_long_uncommented_span_fail(self):
        js_bad = "// frontend/src/views/OrderList.vue\n" + "\n".join("process(item);" for _ in range(25)) + "\n// 末尾收尾清理。\ncleanup();"
        self.assertEqual(len(self.findings(js_bad, "ts")), 1)
        js_ok = (
            "// frontend/src/views/OrderList.vue\n"
            + "\n".join("process(item);" for _ in range(12))
            + "\n// 仅在提交成功后重置表单缓存。\n"
            + "\n".join("process(item);" for _ in range(13))
            + "\n// 末尾收尾清理。\ncleanup();"
        )
        self.assertEqual(self.findings(js_ok, "ts"), [])

    def test_hash_inside_python_string_does_not_count(self):
        code = "\n".join(f'print("# explanation {i}")' for i in range(20))
        self.assertEqual(len(self.findings(code)), 1)

    def test_multiline_python_string_is_not_a_comment(self):
        code = 'payload = """\n' + "\n".join("# text" for _ in range(22)) + '\n"""\nprint(payload)'
        self.assertEqual(len(self.findings(code)), 1)

    def test_pure_imports_and_literal_configuration_are_exempt(self):
        self.assertEqual(self.findings("\n".join(f"import module{i}" for i in range(25))), [])
        self.assertEqual(self.findings("\n".join(f"SETTING_{i} = {i}" for i in range(25))), [])

    def test_schema_field_configuration_is_exempt(self):
        code = "class Settings:\n" + "\n".join(f"    field_{i}: int = Field(default={i})" for i in range(22))
        self.assertEqual(self.findings(code), [])

    def test_assignment_with_workflow_call_is_not_configuration(self):
        code = "\n".join(f"result_{i} = fetch({i})" for i in range(20))
        self.assertEqual(len(self.findings(code)), 1)

    def test_javascript_url_and_comment_like_strings_do_not_count(self):
        for language in ("javascript", "typescript", "js", "ts", "jsx", "tsx"):
            code = "\n".join('fetch("https://example.com/#comment");' for _ in range(20))
            with self.subTest(language=language):
                self.assertEqual(len(self.findings(code, language)), 1)

    def test_javascript_comments_satisfy_minimum(self):
        body = "\n".join("process(item);" for _ in range(20))
        for comment in ("// Skip data owned by other users.\n", "/* Keep the source for retries. */\n"):
            self.assertEqual(self.findings(comment + body, "js"), [])

    def test_jsdoc_and_template_text_do_not_count_as_explanation(self):
        body = "\n".join("process(item);" for _ in range(20))
        for text in ("/** Function purpose. */\n", 'const example = `// sample comment`;\n'):
            self.assertEqual(len(self.findings(text + body, "js")), 1)

    def test_regex_literal_does_not_create_fake_comments(self):
        body = "\n".join("process(item);" for _ in range(20))
        self.assertEqual(len(self.findings(r"const rule = /[//]/;" + "\n" + body, "js")), 1)

    def test_web_configuration_and_imports_are_exempt(self):
        self.assertEqual(self.findings("\n".join(f"const setting{i} = {i};" for i in range(25)), "js"), [])
        self.assertEqual(self.findings("\n".join(f'import m{i} from "m{i}";' for i in range(25)), "js"), [])
        self.assertEqual(self.findings("\n".join(f'import m{i} from "m{i}"' for i in range(25)), "js"), [])
        self.assertEqual(self.findings("\n".join(f'import {{\n name{i},\n}} from "m{i}"' for i in range(8)), "js"), [])

    def test_dynamic_member_access_is_not_literal_configuration(self):
        code = "\n".join(f"const value{i} = response.items[{i}];" for i in range(20))
        self.assertEqual(len(self.findings(code, "js")), 1)

    def test_template_interpolation_is_not_literal_configuration(self):
        code = "\n".join(f"const value{i} = `item ${{fetchData({i})}}`;" for i in range(20))
        self.assertEqual(len(self.findings(code, "js")), 1)

    def test_nested_literal_object_configuration_remains_exempt(self):
        code = "const settings = {\n" + "\n".join(f'  key{i}: [true, null, {{name: "label", count: {i}}}],' for i in range(25)) + "\n};"
        self.assertEqual(self.findings(code, "js"), [])

    def test_html_apostrophe_in_plain_text_does_not_start_a_string(self):
        code = "<p>It's the current user</p>\n" + "\n".join("<div>content</div>" for _ in range(20))
        self.assertEqual(len(self.findings(code, "html")), 1)
        self.assertEqual(len(self.findings(code, "vue")), 1)

    def test_css_unquoted_url_cannot_satisfy_comment_gate(self):
        code = ".box {\n  background-image: url(https://example.com/pic.png);\n"
        code += "\n".join(f"  --width-{i}: {i}px;" for i in range(20)) + "\n}"
        for language in ("css", "scss"):
            self.assertEqual(len(self.findings(code, language)), 1)
            self.assertEqual(self.findings("/* Match the preview panel width. */\n" + code, language), [])
        self.assertEqual(self.findings("// Match the preview panel width.\n" + code, "scss"), [])

    def test_html_attribute_cannot_supply_a_fake_comment(self):
        code = '<div data-example="<!-- not a comment -->">data</div>\n'
        code += "\n".join("<div>content</div>" for _ in range(20))
        self.assertEqual(len(self.findings(code, "html")), 1)

    def test_vue_embedded_script_and_style_use_their_own_comment_rules(self):
        script = '<template><p>It\'s data</p></template>\n<script setup>\n'
        script += "\n".join('fetch("https://example.com");' for _ in range(20)) + "\n</script>"
        self.assertEqual(len(self.findings(script, "vue")), 1)
        self.assertEqual(self.findings(script.replace('<script setup>', '<script setup>\n// Refresh only the current user\'s records.'), "vue"), [])
        style = '<style>\n.box { background: url(https://example.com/a.png); }\n'
        style += "\n".join(f".box{i} {{ width: {i}px; }}" for i in range(20)) + "\n</style>"
        self.assertEqual(len(self.findings(style, "vue")), 1)

    def test_vue_and_html_need_real_comments(self):
        code = "<template>\n" + "\n".join("<div>content</div>" for _ in range(20)) + "\n</template>"
        for language in ("vue", "html"):
            self.assertEqual(len(self.findings(code, language)), 1)
            self.assertEqual(self.findings("<!-- Display the current user's records. -->\n" + code, language), [])

    def test_fences_are_independent_and_keep_container_line_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.md"
            text = "```python\n# Validate ownership before saving.\n" + self.python_lines() + "\n```\n\n```python\n" + self.python_lines() + "\n```\n"
            path.write_text(text, encoding="utf-8")
            findings = [f for f in check_file(path, {}, None) if f.kind == "COM201"]
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0].line, 25)
        self.assertEqual(len(self.findings(self.python_lines(), container="> ")), 1)
        self.assertEqual(self.findings(self.python_lines(), "text"), [])

    def test_cli_returns_nonzero_for_uncommented_large_example(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.md"
            path.write_text("```python\n" + self.python_lines() + "\n```\n", encoding="utf-8")
            result = subprocess.run([sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(path)], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"COM201", result.stdout)

    def test_com202_requires_chinese_field_explanations_on_schema_classes(self):
        bare_state = (
            "from dataclasses import dataclass\n"
            "from typing import Required, TypedDict\n"
            "class InquiryState(TypedDict, total=False):\n"
            "    inquiry_id: Required[str]\n"
            "    shortages: list[dict]  # english only\n"
            "@dataclass\n"
            "class InquiryContext:\n"
            "    tools: dict\n"
        )
        hits = self.findings(bare_state, kinds=("COM202",))
        self.assertEqual(len(hits), 3)
        self.assertTrue(all(h.level == "ERROR" for h in hits))

        documented = (
            "from dataclasses import dataclass\n"
            "from typing import ClassVar, Required, TypedDict\n"
            "from pydantic import BaseModel, ConfigDict, Field\n"
            "class InquiryState(TypedDict, total=False):\n"
            "    inquiry_id: Required[str]  # 对外询价编号\n"
            "    # 节点写入的采购缺口明细\n"
            "    shortages: list[dict]\n"
            "@dataclass\n"
            "class InquiryContext:\n"
            "    # 绑定当前用户与会话的只读工具字典\n"
            "    tools: dict\n"
            "class StartReq(BaseModel):\n"
            "    model_config = ConfigDict(extra='forbid')\n"
            "    version: ClassVar[int] = 1\n"
            "    sales_order_id: int = Field(description='关联销售草稿主键')\n"
            "class Inquiry(Base):\n"
            "    __tablename__ = 'inquiries'\n"
            "    status: Mapped[str] = mapped_column(String(32), comment='当前询价状态')\n"
        )
        self.assertEqual(self.findings(documented, kinds=("COM202",)), [])

    def test_com202_supports_single_block_exemption_without_leak(self):
        marker = '<!-- formal-docs: code-comment-ignore rules="COM202" reason="最小演示草图" -->\n'
        code = "class State(TypedDict):\n    inquiry_id: str\n"
        hits = self.findings(code, prefix=marker, kinds=("COM202",))
        self.assertEqual([(h.level, h.kind) for h in hits], [("INFO", "COM202")])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.md"
            block = f"```python\n{code}```\n"
            path.write_text(marker + block + "\n" + block, encoding="utf-8")
            all_hits = [f for f in check_file(path, {}, None, load_rules()) if f.kind == "COM202"]
            self.assertEqual([h.level for h in all_hits], ["INFO", "ERROR"])

    def test_python_source_scan_enforces_function_inline_comments(self):
        from scripts.code_comments import check_python_source

        bare = 'def calc(x):\n    """Docstring alone is not enough."""\n' + "\n".join(
            f"    x += {i}" for i in range(12)
        ) + "\n    return x\n"
        hits = check_python_source(bare)
        self.assertEqual([(h[0], h[2]) for h in hits], [("ERROR", "COM301")])

        commented = (
            'def calc(x):\n    """Docstring."""\n'
            + "    # 按阶梯累计基础分值。\n"
            + "\n".join(f"    x += {i}" for i in range(6))
            + "\n    # 返回最终结果。\n"
            + "\n".join(f"    x += {i}" for i in range(6))
            + "\n    return x\n"
        )
        self.assertEqual(check_python_source(commented), [])

        too_dense = (
            'def calc(x):\n    """Docstring."""\n'
            + "\n".join(f"    # 第 {i} 步累加。\n    x += {i}" for i in range(11))
            + "\n    return x\n"
        )
        dense_hits = check_python_source(too_dense)
        self.assertEqual([(h[0], h[2]) for h in dense_hits], [("WARN", "COM302")])

    def test_com203_flags_uncommented_high_branch_if_except_and_finally(self):
        bare_workflow = (
            "async def advance(x):\n"
            "    try:\n"
            "        if x == 1:\n"
            "            a = 1\n"
            "            b = 2\n"
            "            c = 3\n"
            "            d = 4\n"
            "            return a + b + c + d\n"
            "        elif x == 2:\n"
            "            return 2\n"
            "    except ValueError:\n"
            "        y = 1\n"
            "        z = 2\n"
            "        return y + z\n"
            "    finally:\n"
            "        stop()\n"
            "        with suppress(RuntimeError):\n"
            "            wait()\n"
        )
        hits = self.findings(bare_workflow, kinds=("COM203",))
        self.assertEqual(len(hits), 3, hits)
        self.assertTrue(all(h.level == "WARN" for h in hits))

        commented_workflow = (
            "async def advance(x):\n"
            "    try:\n"
            "        # 命中中断恢复分支时构造新载荷继续执行。\n"
            "        if x == 1:\n"
            "            a = 1\n"
            "            b = 2\n"
            "            c = 3\n"
            "            d = 4\n"
            "            return a + b + c + d\n"
            "        elif x == 2:\n"
            "            return 2\n"
            "    except ValueError:\n"
            "        # 可预期校验失败统一回滚并记录原因。\n"
            "        y = 1\n"
            "        z = 2\n"
            "        return y + z\n"
            "    finally:\n"
            "        # 停机先等待后台任务退出再关闭数据库连接。\n"
            "        stop()\n"
            "        with suppress(RuntimeError):\n"
            "            wait()\n"
        )
        self.assertEqual(self.findings(commented_workflow, kinds=("COM203",)), [])


if __name__ == "__main__":
    unittest.main()
