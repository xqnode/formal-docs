import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import markdown_lines
from scripts.python_gates import check_python_practices


class ConcurrencySecurityGateTests(unittest.TestCase):
    def check(self, code, prefix=''):
        lines = (prefix + '```python\n' + code + '\n```\n').splitlines()
        return check_python_practices(lines, markdown_lines, {})

    def warnings(self, results):
        return [item[2].split(':')[0] for item in results if item[0] == 'WARN']

    def session(self, code):
        return self.check('from sqlalchemy import select, func, update\nfrom sqlalchemy.orm import Session\n' + code)

    def test_read_modify_write_is_a_review_candidate(self):
        code = 'def change(db: Session):\n    with db.begin():\n        item = db.get(Product, 1)\n        item.name = "new"'
        result = self.session(code)
        self.assertEqual(self.warnings(result), ['CON201'])
        self.assertFalse(any(item[0] == 'ERROR' for item in result))

    def test_count_then_delete_is_a_review_candidate(self):
        code = 'def remove(db: Session):\n    with db.begin():\n        count = db.scalar(select(func.count(Product.id)))\n        if not count:\n            db.delete(category)'
        self.assertEqual(self.warnings(self.session(code)), ['CON201'])

    def test_precheck_then_insert_also_requires_review(self):
        code = 'def create(db: Session):\n    with db.begin():\n        existing = db.get(Category, 1)\n        db.add(Product())'
        self.assertEqual(self.warnings(self.session(code)), ['CON201'])

    def test_read_only_and_insert_only_are_not_candidates(self):
        for code in ['def read(db: Session):\n    return db.get(Product, 1)',
                     'def create(db: Session):\n    with db.begin():\n        db.add(Product())',
                     'def read(db: Session):\n    with db.begin():\n        db.get(Product, 1)\n        db.commit()']:
            self.assertEqual(self.warnings(self.session(code)), [])

    def test_read_after_write_is_not_a_precheck(self):
        code = 'def create(db: Session):\n    with db.begin():\n        db.add(Product())\n        db.get(Category, 1)'
        self.assertEqual(self.warnings(self.session(code)), [])

    def test_nested_argument_calls_follow_evaluation_order(self):
        for expression in ['db.delete(db.get(Product, 1))', 'db.add(Product(category=db.get(Category, 1)))']:
            code = 'def change(db: Session):\n    with db.begin():\n        ' + expression
            self.assertEqual(self.warnings(self.session(code)), ['CON201'])
        reversed_order = 'def change(db: Session):\n    with db.begin():\n        db.get(Product, db.delete(item))'
        self.assertEqual(self.warnings(self.session(reversed_order)), [])

    def test_rebinding_loaded_result_to_plain_object_is_not_an_orm_write(self):
        code = 'from types import SimpleNamespace\nfrom sqlalchemy.orm import Session\ndef preview(db: Session):\n    item = db.get(Product, 1)\n    item = SimpleNamespace()\n    item.name = "preview"'
        self.assertEqual(self.warnings(self.check(code)), [])

    def test_sessions_are_not_combined(self):
        code = 'def change(left: Session, right: Session):\n    item = left.get(Product, 1)\n    with right.begin():\n        right.add(Product())'
        self.assertEqual(self.warnings(self.session(code)), [])

    def test_same_session_alias_and_setattr_are_supported(self):
        code = 'def change(db: Session):\n    alias = db\n    with db.begin():\n        item = alias.get(Product, 1)\n        setattr(item, "name", "new")'
        self.assertEqual(self.warnings(self.session(code)), ['CON201'])

    def test_non_sqlalchemy_objects_are_not_guessed(self):
        code = 'def change(cache):\n    item = cache.get("item")\n    cache.add(item)'
        self.assertEqual(self.check(code), [])

    def test_locks_and_prose_do_not_silence_the_warning(self):
        code = 'def change(db: Session):\n    with db.begin():\n        item = db.scalar(select(Product).with_for_update())\n        item.name = "new"'
        result = self.session(code)
        self.assertEqual(self.warnings(result), ['CON201'])
        prefix = '已使用事务、锁和版本号，解释了并发。\n\n'
        self.assertEqual(self.warnings(self.check('from sqlalchemy import select\nfrom sqlalchemy.orm import Session\n' + code, prefix)), ['CON201'])

    def test_dml_after_select_is_a_candidate(self):
        code = 'def change(db: Session):\n    with db.begin():\n        db.execute(select(Product))\n        db.execute(update(Product).values(stock=0))'
        self.assertEqual(self.warnings(self.session(code)), ['CON201'])

    def test_statement_rebinding_is_resolved_at_each_query(self):
        code = 'def change(db: Session):\n    with db.begin():\n        statement = select(Product)\n        db.execute(statement=statement)\n        statement = update(Product).values(stock=0)\n        db.execute(statement=statement)'
        self.assertEqual(self.warnings(self.session(code)), ['CON201'])

    def test_async_read_modify_write_is_supported(self):
        code = 'from sqlalchemy.ext.asyncio import AsyncSession\nasync def change(db: AsyncSession):\n    async with db.begin():\n        item = await db.get(Product, 1)\n        item.stock += 1'
        self.assertEqual(self.warnings(self.check(code)), ['CON201'])

    def test_dynamic_sql_construction_patterns_are_warnings(self):
        for expression in ['f"SELECT * FROM products WHERE name = {name}"',
                           '"SELECT * FROM products WHERE name = " + name',
                           '"SELECT * FROM products WHERE name = %s" % name',
                           '"SELECT * FROM products WHERE name = {}".format(name)']:
            with self.subTest(expression=expression):
                result = self.check('from sqlalchemy import text\ndef query(name):\n    return text(' + expression + ')')
                self.assertEqual(self.warnings(result), ['SEC201'])
                self.assertFalse(any(item[0] == 'ERROR' for item in result))

    def test_bound_sql_and_static_constants_pass(self):
        for expression in ['"SELECT * FROM products WHERE name = :name"',
                           '"SELECT " + "1"', 'f"SELECT 1"']:
            self.assertEqual(self.check('from sqlalchemy import text\nstatement = text(' + expression + ')'), [])
        code = 'from sqlalchemy import text\nSQL = "SELECT * FROM products WHERE name = :name"\ndef query(db, name):\n    return db.execute(text(SQL), {"name": name})'
        self.assertEqual(self.check(code), [])

    def test_sql_variables_and_later_assignments_are_not_certified_safe(self):
        for code in ['def query(name):\n    sql = f"SELECT {name}"\n    return text(sql)',
                     'def query(sql):\n    result = text(sql)\n    sql = "SELECT 1"\n    return result',
                     'def query(name, flag):\n    sql = f"SELECT {name}"\n    if flag:\n        sql = "SELECT 1"\n    return text(sql)']:
            self.assertEqual(self.warnings(self.check('from sqlalchemy import text\n' + code)), ['SEC201'])

    def test_module_conditional_sql_assignments_remain_uncertain(self):
        for code in ['sql = "SELECT 1"\nif value:\n    sql = f"SELECT {value}"\nstatement = text(sql)',
                     'sql = f"SELECT {value}"\nif flag:\n    sql = "SELECT 1"\nstatement = text(sql)']:
            self.assertEqual(self.warnings(self.check('from sqlalchemy import text\n' + code)), ['SEC201'])

    def test_module_helper_assignment_does_not_hide_earlier_or_rhs_call(self):
        for code in ['statement = text(f"SELECT {value}")\ntext = formatter',
                     'text = text(f"SELECT {value}")']:
            self.assertEqual(self.warnings(self.check('from sqlalchemy import text\n' + code)), ['SEC201'])
        self.assertEqual(self.check('from sqlalchemy import text\ntext = formatter\nstatement = text(value)'), [])

    def test_closure_parameter_shadowing_and_explicit_global_binding(self):
        code = 'from sqlalchemy import text\ndef render(text, value):\n    def helper():\n        return text(value)\n    return helper()'
        self.assertEqual(self.check(code), [])
        explicit_global = code.replace('        return text(value)', '        global text\n        return text(value)')
        self.assertEqual(self.warnings(self.check(explicit_global)), ['SEC201'])

    def test_sqlalchemy_aliases_are_supported(self):
        for code in ['from sqlalchemy import text as sql_text\nstatement = sql_text(f"SELECT {value}")',
                     'import sqlalchemy as sa\nstatement = sa.text(f"SELECT {value}")']:
            self.assertEqual(self.warnings(self.check(code)), ['SEC201'])

    def test_quoted_identifier_or_bindparams_does_not_prove_dynamic_sql_safe(self):
        for expression in ['text(f"SELECT * FROM {table}")',
                           'text(f"SELECT * FROM products WHERE name = {name}").bindparams(name=name)']:
            self.assertEqual(self.warnings(self.check('from sqlalchemy import text\nstatement = ' + expression)), ['SEC201'])

    def test_non_sqlalchemy_and_shadowed_helpers_are_ignored(self):
        for code in ['from other import text\nresult = text(value)',
                     'from sqlalchemy import text\ndef render(text, value):\n    return text(value)',
                     'from sqlalchemy import text\ndef render(value):\n    text = formatter\n    return text(value)']:
            self.assertEqual(self.check(code), [])

    def test_local_rule_exception_is_explicit_and_auditable(self):
        prefix = '<!-- formal-docs: python-gate-ignore rules="SEC201" reason="已人工核对只允许固定表名，说明对应代码范围" -->\n'
        result = self.check('from sqlalchemy import text\nstatement = text(f"SELECT * FROM {table}")', prefix)
        self.assertEqual([item[0] for item in result], ['INFO'])

    def test_cli_warns_without_failing_and_existing_errors_still_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'note.md'
            for code, expected in [('from sqlalchemy import text\nstatement = text(f"SELECT {value}")', 0),
                                   ('from sqlalchemy import text\nstatement = text(f"SELECT {value}")\nimport os', 1)]:
                path.write_text('```python\n' + code + '\n```', encoding='utf-8')
                result = subprocess.run([sys.executable, str(SKILL_ROOT / 'scripts/check_notes.py'), str(path)], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout.decode('utf-8'))
                self.assertIn('SEC201', result.stdout.decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
