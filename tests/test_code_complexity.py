"""Tests for CX101-CX104 Python code complexity checks."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_notes  # noqa: E402
import code_complexity  # noqa: E402


def _make_branched_func(name: str, extra_ifs: int) -> str:
    lines = [f"def {name}(x):", '    """Branch demo."""']
    for i in range(extra_ifs):
        lines.append(f"    if x == {i}:")
        lines.append(f"        return {i}")
    lines.append("    return -1")
    return "\n".join(lines)


def _make_long_func(name: str, body_stmts: int, *, comment_lines: int = 0) -> str:
    lines = [f"def {name}(x):", '    """Long demo.\n\n    Multi-line docstring.\n    """']
    for i in range(comment_lines):
        lines.append(f"    # teaching comment {i}")
    for i in range(body_stmts):
        lines.append(f"    v_{i} = x + {i}")
    lines.append("    return v_0")
    return "\n".join(lines)


class CodeComplexityTest(unittest.TestCase):
    def check_md(self, md: str, cfg: dict | None = None):
        return code_complexity.check_code_complexity(
            md.splitlines(), check_notes.markdown_lines, cfg or {}
        )

    def test_clean_function_passes(self):
        md = "```python\ndef add(a: int, b: int) -> int:\n    \"\"\"Sum two numbers.\"\"\"\n    return a + b\n```\n"
        self.assertEqual(self.check_md(md), [])

    def test_cx101_warn_and_error(self):
        # 11 sequential ifs => cc = 12 (WARN); 17 sequential ifs => cc = 18 (ERROR)
        md_warn = f"```python\n{_make_branched_func('borderline', 11)}\n```\n"
        warn_hits = self.check_md(md_warn)
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in warn_hits], [("WARN", "CX101")])

        md_err = f"```python\n{_make_branched_func('overloaded', 17)}\n```\n"
        err_hits = self.check_md(md_err)
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in err_hits], [("ERROR", "CX101")])

    def test_nested_functions_not_double_counted(self):
        # Outer factory has cc=1; each inner function has cc=6 (< 12).
        # Naive ast.walk would double-count into outer => cc=16 (false positive).
        inner = (
            "    @decorator\n"
            "    def {name}(x):\n"
            '        """Inner tool."""\n'
            "        if x == 1:\n"
            "            return 1\n"
            "        if x == 2:\n"
            "            return 2\n"
            "        if x == 3:\n"
            "            return 3\n"
            "        if x == 4:\n"
            "            return 4\n"
            "        if x == 5:\n"
            "            return 5\n"
            "        return 0\n"
        )
        code = (
            "def build_tools(db, user):\n"
            '    """Closure factory."""\n'
            + inner.format(name="tool_a")
            + inner.format(name="tool_b")
            + inner.format(name="tool_c")
            + "    return [tool_a, tool_b, tool_c]\n"
        )
        md = f"```python\n{code}```\n"
        self.assertEqual(self.check_md(md), [])

    def test_elif_chain_and_with_stack_do_not_inflate_depth(self):
        code = (
            "def flat_dispatch(ctx, kind):\n"
            '    """Stacked with and elif chain should stay depth 1."""\n'
            "    with ctx() as a:\n"
            "        with ctx() as b:\n"
            "            with ctx() as c:\n"
            "                with ctx() as d:\n"
            "                    if kind == 1:\n"
            "                        return a\n"
            "                    elif kind == 2:\n"
            "                        return b\n"
            "                    elif kind == 3:\n"
            "                        return c\n"
            "                    elif kind == 4:\n"
            "                        return d\n"
            "                    elif kind == 5:\n"
            "                        return 0\n"
            "                    return -1\n"
        )
        md = f"```python\n{code}```\n"
        self.assertEqual(self.check_md(md), [])

    def test_cx103_deep_control_flow_warn_and_error(self):
        code_warn = (
            "def deep4(items):\n"
            '    """Depth 4 control flow."""\n'
            "    for item in items:\n"
            "        if item:\n"
            "            try:\n"
            "                if item > 0:\n"
            "                    return item\n"
            "            except ValueError:\n"
            "                pass\n"
            "    return 0\n"
        )
        hits4 = self.check_md(f"```python\n{code_warn}```\n")
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in hits4], [("WARN", "CX103")])

        code_err = (
            "def deep5(items):\n"
            '    """Depth 5 control flow."""\n'
            "    for item in items:\n"
            "        if item:\n"
            "            try:\n"
            "                for sub in item:\n"
            "                    if sub > 0:\n"
            "                        return sub\n"
            "            except ValueError:\n"
            "                pass\n"
            "    return 0\n"
        )
        hits5 = self.check_md(f"```python\n{code_err}```\n")
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in hits5], [("ERROR", "CX103")])

    def test_cx102_excludes_comments_and_docstring(self):
        # 47 body stmts + def + return = 49 effective lines (< 50), even with 30 teaching comments
        code_ok = _make_long_func("commented_ok", 47, comment_lines=30)
        self.assertEqual(self.check_md(f"```python\n{code_ok}\n```\n"), [])

        # 48 body stmts + def + return = 50 effective lines => WARN CX102
        code_warn = _make_long_func("long_warn", 48)
        hits_w = self.check_md(f"```python\n{code_warn}\n```\n")
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in hits_w], [("WARN", "CX102")])

        # 78 body stmts + def + return = 80 effective lines => ERROR CX102
        code_err = _make_long_func("long_err", 78)
        hits_e = self.check_md(f"```python\n{code_err}\n```\n")
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in hits_e], [("ERROR", "CX102")])

    def test_python_gate_ignore_downgrades_to_info_and_scopes_single_block(self):
        md = (
            '<!-- formal-docs: python-gate-ignore rules="CX101" reason="单事务状态分发需完整对照" -->\n'
            f"```python\n{_make_branched_func('ignored_fn', 17)}\n```\n\n"
            f"```python\n{_make_branched_func('next_fn', 17)}\n```\n"
        )
        hits = self.check_md(md)
        self.assertEqual(
            [(lvl, rule) for lvl, _, rule, _ in hits],
            [("INFO", "CX101"), ("ERROR", "CX101")],
        )
        self.assertIn("单事务状态分发需完整对照", hits[0][3])

    def test_config_validation_rejects_disable_and_inverted_thresholds(self):
        md = "```python\ndef ok():\n    \"\"\"Ok.\"\"\"\n    return 1\n```\n"
        hits_unknown = self.check_md(md, {"python_complexity": {"enabled": False}})
        self.assertTrue(any(lvl == "ERROR" and rule == "代码复杂度配置" for lvl, _, rule, _ in hits_unknown))

        hits_inv = self.check_md(md, {"python_complexity": {"cc_warn": 20, "cc_error": 10}})
        self.assertTrue(any(lvl == "ERROR" and rule == "代码复杂度配置" for lvl, _, rule, _ in hits_inv))

        hits_bool = self.check_md(md, {"python_complexity": {"cc_warn": True}})
        self.assertTrue(any(lvl == "ERROR" and rule == "代码复杂度配置" for lvl, _, rule, _ in hits_bool))

    def test_check_notes_integration(self):
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "demo.md"
            doc.write_text(
                "## 1. 示例\n\n"
                f"```python\n{_make_branched_func('too_complex', 17)}\n```\n",
                encoding="utf-8",
            )
            findings = check_notes.check_file(doc, {}, False)
            cx = [f for f in findings if f.kind == "CX101"]
            self.assertEqual(len(cx), 1)
            self.assertEqual(cx[0].level, "ERROR")

    def test_cli_cx104_and_skip_tests_default(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            app_dir = root / "app"
            tests_dir = root / "tests"
            app_dir.mkdir()
            tests_dir.mkdir()

            # 305 effective lines => WARN CX104 (exit 0)
            warn_py = app_dir / "service.py"
            warn_py.write_text("\n".join(f"X_{i} = {i}" for i in range(305)) + "\n", encoding="utf-8")

            # 510 effective lines in tests/ => skipped by default
            test_py = tests_dir / "test_big.py"
            test_py.write_text("\n".join(f"T_{i} = {i}" for i in range(510)) + "\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = code_complexity.main([str(root), "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["files"]), 1)
            self.assertEqual(payload["totals"]["WARN"], 1)
            self.assertEqual(payload["totals"]["ERROR"], 0)
            self.assertEqual(payload["files"][0]["findings"][0]["rule"], "CX104")

            # With --include-tests => test_big.py hits ERROR CX104 (exit 1)
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = code_complexity.main([str(root), "--include-tests", "--json"])
            self.assertEqual(rc2, 1)
            payload2 = json.loads(buf2.getvalue())
            self.assertEqual(len(payload2["files"]), 2)
            self.assertEqual(payload2["totals"]["ERROR"], 1)

    def test_cli_missing_path_returns_error(self):
        err = io.StringIO()
        with redirect_stderr(err):
            rc = code_complexity.main(["/nonexistent/path/does_not_exist.py"])
        self.assertEqual(rc, 1)
        self.assertIn("路径不存在", err.getvalue())

    def test_else_nested_if_increments_depth(self):
        code = (
            "def nested_else(a, b, c, d):\n"
            '    """Each indented if under else adds one depth level."""\n'
            "    if a:\n"
            "        return 1\n"
            "    else:\n"
            "        if b:\n"
            "            return 2\n"
            "        else:\n"
            "            if c:\n"
            "                return 3\n"
            "            else:\n"
            "                if d:\n"
            "                    return 4\n"
            "    return 0\n"
        )
        hits = self.check_md(f"```python\n{code}```\n")
        self.assertEqual([(lvl, rule) for lvl, _, rule, _ in hits], [("WARN", "CX103")])

    def test_decorators_defaults_and_unconditional_case_excluded_from_cc(self):
        import ast

        code = (
            "@dec(a and b or c)\n"
            "def f(x=1 if True else 2):\n"
            '    """Only body branches count."""\n'
            "    match x:\n"
            "        case value:\n"
            "            return value\n"
        )
        tree = ast.parse(code)
        fn = tree.body[0]
        self.assertEqual(code_complexity.own_cyclomatic_complexity(fn), 1)

    def test_multiline_string_hash_and_inline_docstring_statement_counted(self):
        import ast

        code_str = 'def f():\n    return """heading\n# content\nend"""\n'
        fn_str = ast.parse(code_str).body[0]
        self.assertEqual(code_complexity.own_effective_lines(fn_str, code_str), 4)
        self.assertEqual(code_complexity.file_effective_lines(code_str), 4)

        code_inline = 'def g():\n    """help"""; return 1\n'
        fn_inline = ast.parse(code_inline).body[0]
        self.assertEqual(code_complexity.own_effective_lines(fn_inline, code_inline), 2)

    def test_cli_invalid_config_not_masked_and_validated_on_empty_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / ".formal-docs.json"
            cfg_path.write_text('{"python_complexity": false}', encoding="utf-8")
            empty_dir = root / "empty"
            empty_dir.mkdir()
            (empty_dir / "archive.py").mkdir()  # directory ending with .py must be ignored

            err1 = io.StringIO()
            with redirect_stderr(err1):
                rc1 = code_complexity.main([str(empty_dir), "--config", str(cfg_path), "--cc-warn", "12"])
            self.assertEqual(rc1, 1)
            self.assertIn("必须是对象", err1.getvalue())

            err2 = io.StringIO()
            with redirect_stderr(err2):
                rc2 = code_complexity.main([str(empty_dir), "--cc-warn", "0", "--json"])
            self.assertEqual(rc2, 1)
            self.assertIn("正整数", err2.getvalue())

            out3 = io.StringIO()
            with redirect_stdout(out3):
                rc3 = code_complexity.main([str(empty_dir), "--json"])
            self.assertEqual(rc3, 0)
            self.assertEqual(json.loads(out3.getvalue())["files"], [])

    def test_cli_pep263_latin1_and_invalid_utf8_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            latin1_py = root / "latin1_ok.py"
            latin1_py.write_bytes(b"# coding: latin-1\ndef ok():\n    return 'caf\xe9'\n")
            findings_ok, summary_ok = code_complexity.check_python_file(latin1_py)
            self.assertEqual(findings_ok, [])
            self.assertEqual(summary_ok["functions"], 1)

            bad_utf8 = root / "bad_utf8.py"
            bad_utf8.write_bytes(b"def broken():\n    return '\xff'\n")
            findings_bad, _ = code_complexity.check_python_file(bad_utf8)
            self.assertEqual([(lvl, rule) for lvl, _, rule, _ in findings_bad], [("ERROR", "CX000")])

    def test_changed_lines_filters_to_touched_functions_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            py_file = root / "sample.py"
            branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(13))
            py_file.write_text(
                f"def untouched_complex(x):\n{branches}\n    return -1\n\n"
                "def touched_simple(y):\n    return y + 1\n",
                encoding="utf-8",
            )
            # Only line 30 (inside touched_simple) changed -> untouched_complex must not be reported.
            lines_count = len(py_file.read_text(encoding="utf-8").splitlines())
            findings, summary = code_complexity.check_python_file(py_file, changed_lines={lines_count})
            self.assertEqual(findings, [])
            self.assertEqual(summary["functions"], 1)

            # Parse git diff unified=0 hunk and verify changed line mapping.
            diff_text = f"+++ b/sample.py\n@@ -1,0 +1,3 @@\n"
            added, dels = code_complexity.parse_git_diff_changes(diff_text, root)[py_file.resolve()]
            parsed_lines = added | dels
            self.assertEqual(parsed_lines, {1, 2, 3})
            findings2, summary2 = code_complexity.check_python_file(py_file, changed_lines=parsed_lines)
            self.assertTrue(any(rule == "CX101" for _, _, rule, _ in findings2), findings2)
            self.assertEqual(summary2["functions"], 1)

            # Deletion-only hunk anchored at closing line of untouched_complex (deleted sibling after it) must NOT scan untouched_complex
            del_diff = "+++ b/sample.py\n@@ -29,2 +28,0 @@\n"
            added_lines, del_anchors = code_complexity.parse_git_diff_changes(del_diff, root)[py_file.resolve()]
            findings3, summary3 = code_complexity.check_python_file(
                py_file, changed_lines=added_lines, deletion_anchors=del_anchors
            )
            self.assertEqual(findings3, [])
            self.assertEqual(summary3["functions"], 0)


if __name__ == "__main__":
    unittest.main()
