import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import check_fastapi_annotations


class FastAPIAnnotationTests(unittest.TestCase):
    def check(self, code, prefix="from fastapi import Query, Path, Depends\n"):
        return check_fastapi_annotations(("```python\n" + prefix + code + "\n```\n").splitlines())

    def errors(self, findings):
        return [f for f in findings if f.level == "ERROR"]

    def test_old_defaults_report_exact_lines_and_all_helpers(self):
        results = self.check(
            "def read(\n"
            "    product_id: int = Path(gt=0),\n"
            "    keyword: str | None = Query(default=None, max_length=50),\n"
            "    db: Session = Depends(get_db),\n"
            "): return None"
        )
        self.assertEqual([(f.level, f.line, f.kind) for f in results],
                         [("ERROR", 4, "FastAPI参数声明"),
                          ("ERROR", 5, "FastAPI参数声明"),
                          ("ERROR", 6, "FastAPI参数声明")])

    def test_recommended_defaults_and_required_parameters_pass(self):
        results = self.check(
            "from typing import Annotated\n"
            "def read(product_id: Annotated[int, Path(gt=0)],\n"
            "         db: Annotated[Session, Depends(get_db)],\n"
            "         page: Annotated[int, Query(ge=1)] = 1,\n"
            "         keyword: Annotated[str | None, Query(max_length=50)] = None):\n"
            "    return None"
        )
        self.assertEqual(results, [])

    def test_alias_imports_in_another_block_and_async_keyword_only_args(self):
        note = ("```python\nfrom fastapi import Query as Q\nimport fastapi as fa\n```\n"
                "```python\nasync def read(*, page: int = Q(ge=1), db=fa.Depends(get_db)):\n"
                "    pass\n```\n")
        self.assertEqual(len(self.errors(check_fastapi_annotations(note.splitlines()))), 2)

    def test_multiline_call_reports_call_start(self):
        results = self.check("def read(\n    q: str = Query(\n        default='x',\n    ),\n):\n    pass")
        self.assertEqual([f.line for f in results], [4])

    def test_signature_without_body_is_checked(self):
        results = self.check("def read(page: int = Query(default=1, ge=1)):")
        self.assertEqual(len(self.errors(results)), 1)

    def test_parameter_fragments_are_checked(self):
        for code, count in [("page: int = Query(default=1)", 1),
                            ("page: int = Query(default=1),\nsize: int = Query(default=10),", 2)]:
            with self.subTest(code=code):
                results = self.check(code)
                self.assertEqual(len(self.errors(results)), count)
                self.assertEqual(results[0].line, 3)

    def test_comparison_marker_requires_reason_and_only_exempts_next_block(self):
        note = ('FastAPI\n<!-- formal-docs: fastapi-legacy-example reason="旧写法对照，不用于主线" -->\n\n'
                '```python\npage: int = Query(default=1)\n```\n'
                '```python\npage: int = Query(default=1)\n```\n')
        results = check_fastapi_annotations(note.splitlines())
        self.assertEqual([(f.level, f.line) for f in results], [("INFO", 4), ("ERROR", 8)])

    def test_empty_reason_or_intervening_prose_cannot_bypass(self):
        for marker in ['<!-- formal-docs: fastapi-legacy-example reason="" -->',
                       '<!-- formal-docs: fastapi-legacy-example reason="   " -->',
                       '<!-- formal-docs: fastapi-legacy-example reason="对照" -->\n正文']:
            note = 'FastAPI\n' + marker + '\n```python\npage: int = Query(default=1)\n```\n'
            self.assertEqual(len(self.errors(check_fastapi_annotations(note.splitlines()))), 1)

    def test_marker_inside_code_does_not_exempt_next_block(self):
        note = ('FastAPI\n```text\n<!-- formal-docs: fastapi-legacy-example reason="对照" -->\n```\n'
                '```python\npage: int = Query(default=1)\n```\n')
        self.assertEqual(len(self.errors(check_fastapi_annotations(note.splitlines()))), 1)

    def test_non_fastapi_names_are_not_flagged(self):
        self.assertEqual(self.check("def read(q: str = Query()): pass", prefix="from search_lib import Query\n"), [])
        note = 'FastAPI 仅在说明中提及。\n```python\nfrom search_lib import Query\ndef f(q=Query()): pass\n```'
        self.assertEqual(check_fastapi_annotations(note.splitlines()), [])

    def test_strings_comments_and_ordinary_defaults_are_not_flagged(self):
        self.assertEqual(self.check(
            '# def read(q = Query()): pass\n'
            'example = "def read(q = Query()): pass"\n'
            'def read(page: int = 1, choices=None): pass'
        ), [])

    def test_text_output_and_hidden_comments_are_not_checked(self):
        note = ('FastAPI\n```text\ndef read(q=Query()): pass\n```\n'
                '<!--\n```python\ndef read(q=Query()): pass\n```\n-->\n')
        self.assertEqual(check_fastapi_annotations(note.splitlines()), [])

    def test_query_default_inside_annotated_is_rejected(self):
        self.assertEqual(len(self.errors(self.check(
            'def read(page: Annotated[int, Query(default=1, ge=1)] = 1): pass'
        ))), 1)

    def test_unparseable_fastapi_fragment_is_not_silently_passed(self):
        results = self.check('def read(page = Query(ge=1), BROKEN')
        self.assertEqual([f.kind for f in results], ['FastAPI检查覆盖'])
        self.assertEqual(results[0].level, 'ERROR')

    def test_list_and_quote_fences_preserve_line_numbers(self):
        for note in ['FastAPI\n- 示例：\n\n  ```python\n  def read(q=Query()): pass\n  ```\n',
                     'FastAPI\n> ```python\n> def read(q=Query()): pass\n> ```\n']:
            with self.subTest(note=note):
                results = check_fastapi_annotations(note.splitlines())
                expected = 5 if '- 示例' in note else 3
                self.assertEqual([f.line for f in self.errors(results)], [expected])

    def test_cli_rejects_old_style_and_accepts_annotated(self):
        script = SKILL_ROOT / 'scripts/check_notes.py'
        with tempfile.TemporaryDirectory() as tmp:
            note = Path(tmp) / 'note.md'
            for signature, expected in [
                ('page: int = Query(default=1)', 1),
                ('page: Annotated[int, Query(ge=1)] = 1', 0),
            ]:
                note.write_text('```python\nfrom fastapi import Query\nfrom typing import Annotated\n'
                                'def read(' + signature + '): pass\n```\n', encoding='utf-8')
                result = subprocess.run([sys.executable, str(script), str(note)], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout.decode('utf-8'))

    def test_container_exit_does_not_discard_code(self):
        note = 'FastAPI\n> ```python\n> def read(q=Query()): pass\n正文\n'
        self.assertEqual([f.line for f in self.errors(check_fastapi_annotations(note.splitlines()))], [3])

    def test_other_official_parameter_helpers_also_require_annotated(self):
        for name in ['Body', 'Header', 'Cookie', 'File', 'Form', 'Security']:
            with self.subTest(name=name):
                self.assertEqual(len(self.errors(self.check('def f(x = ' + name + '(None)): pass', 'from fastapi import ' + name + '\n'))), 1)

    def test_defaults_inside_other_annotated_metadata_are_rejected(self):
        self.assertEqual(len(self.errors(self.check('def f(x: Annotated[str, Header(default="x")] = "x"): pass', 'from fastapi import Header\n'))), 1)

    def test_annotated_import_alias_is_supported(self):
        self.assertEqual(len(self.errors(self.check('from typing import Annotated as A\ndef f(x: A[str, Query(default="x")] = "x"): pass'))), 1)


if __name__ == '__main__':
    unittest.main()
