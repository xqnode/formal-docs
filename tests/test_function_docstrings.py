import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.check_notes import check_file, markdown_lines
from scripts.function_docstrings import check_function_docstrings


class FunctionDocstringTests(unittest.TestCase):
    def check(self, code, prefix="", language="python"):
        text = prefix + f"```{language}\n{code}\n```\n"
        return check_function_docstrings(text.splitlines(), markdown_lines)

    def test_missing_sync_and_async_report_function_lines(self):
        result = self.check("def verify():\n    return True\n\nasync def login():\n    return None")
        self.assertEqual([(r[0], r[1], r[2]) for r in result],
                         [("ERROR", 2, "PY106"), ("ERROR", 5, "PY106")])

    def test_hash_comment_and_route_metadata_do_not_replace_docstring(self):
        code = '# 登录用途\n@router.post("/login", summary="登录", description="验证凭据")\nasync def login():\n    return None'
        self.assertEqual(self.check(code)[0][0], "ERROR")

    def test_valid_single_and_multiline_triple_double_quotes(self):
        for doc in ['"""验证密码。"""', '"""验证密码。\n\n    返回布尔值。\n    """', 'r"""验证密码。"""', '("""验证密码。""")']:
            with self.subTest(doc=doc):
                self.assertEqual(self.check('def verify():\n    ' + doc + '\n    return True'), [])

    def test_invalid_quote_styles_and_empty_docstrings(self):
        for doc in ['"用途"', "'用途'", "'''用途'''", '"""   """', '"""\n    \n    """', 'f"用途"', '"""第一段""" "第二段"']:
            with self.subTest(doc=doc):
                result = self.check('def verify():\n    ' + doc + '\n    return True')
                self.assertEqual([r[0] for r in result], ['ERROR'])

    def test_late_string_is_not_docstring(self):
        self.assertEqual(self.check('def f():\n    x = 1\n    """迟到说明。"""\n    return x')[0][0], 'ERROR')

    def test_methods_nested_functions_and_callbacks_are_checked(self):
        code = 'class Service:\n    def check(self):\n        """检查。"""\n        def callback():\n            return True\n        return callback()'
        result = self.check(code)
        self.assertEqual(len(result), 1)
        self.assertIn('callback()', result[0][3])

    def test_stub_signature_and_parameter_fragments_are_excluded(self):
        for code in ['def f(x: int):', 'def f(): pass', 'async def f(): ...', 'page: int = 1,', 'class API:\n    def f(self): ...']:
            with self.subTest(code=code):
                self.assertEqual(self.check(code), [])

    def test_pure_imports_other_languages_and_strings_are_excluded(self):
        self.assertEqual(self.check('from fastapi import FastAPI'), [])
        self.assertEqual(self.check('def f():\n    return True', language='text'), [])
        self.assertEqual(self.check('example = "def f(): return True"'), [])
        self.assertEqual(self.check('def f(:\n  broken'), [])

    def test_reasoned_exception_is_local_and_does_not_hide_other_blocks(self):
        marker = '<!-- formal-docs: python-gate-ignore rules="PY106" reason="原样引用外部错误示例" -->\n'
        text = marker + '```python\ndef first(): return True\n```\n\n```python\ndef second(): return True\n```'
        result = check_function_docstrings(text.splitlines(), markdown_lines)
        self.assertEqual([r[0] for r in result], ['INFO', 'ERROR'])
        self.assertIn('原样引用', result[0][3])

    def test_empty_exception_reason_is_not_accepted(self):
        result = self.check('def f(): return True', '<!-- formal-docs: python-gate-ignore rules="PY106" reason=" " -->\n')
        self.assertEqual(result[0][0], 'ERROR')

    def test_integration_scan_mode_still_fails_on_missing_docstring(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.md'
            path.write_text('```python\ndef login():\n    return True\n```\n', encoding='utf-8')
            findings = check_file(path, {}, None)
            self.assertTrue(any(f.kind == 'PY106' and f.level == 'ERROR' for f in findings))
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/check_notes.py'), str(path), '--scan-only'],
                                    capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 1)
            self.assertIn('PY106', result.stdout)


if __name__ == '__main__':
    unittest.main()
