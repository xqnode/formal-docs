import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import markdown_lines
from scripts.python_gates import check_python_practices


class APITransactionGateTests(unittest.TestCase):
    def check(self, code, prefix=''):
        return check_python_practices((prefix + '```python\n' + code + '\n```\n').splitlines(), markdown_lines, {})

    def rules(self, results):
        return [item[2].split(':')[0] for item in results if item[0] == 'ERROR']

    def session(self, body):
        return self.check('from sqlalchemy import select, update, text\nfrom sqlalchemy.orm import Session\nfrom sqlalchemy.exc import SQLAlchemyError, IntegrityError\n' + body)

    def test_metadata_missing_blank_and_docstring_only_are_errors(self):
        for kwargs in ['', ', summary="查询"', ', summary="查询", description="  "']:
            with self.subTest(kwargs=kwargs):
                result = self.check('from fastapi import FastAPI\napp = FastAPI()\n@app.get("/"' + kwargs + ')\ndef read():\n    """不替代显式 description"""\n    return []')
                self.assertEqual(self.rules(result), ['FA203'])

    def test_complete_metadata_and_hidden_route_pass(self):
        for kwargs in [', summary="查询", description="查询列表"', ', include_in_schema=False', ', **{"include_in_schema": False}']:
            self.assertEqual(self.check('from fastapi import FastAPI\napp = FastAPI()\n@app.get("/"' + kwargs + ')\ndef read(): return []'), [])

    def test_incremental_api_block_inherits_router(self):
        result = self.check('@router.get("/items")\ndef read(): return []', '### `app/api/products.py`（追加接口）\n\n')
        self.assertEqual(self.rules(result), ['FA203'])
        self.assertEqual(result[0][1], 4)

    def test_non_fastapi_object_and_websocket_not_required(self):
        self.assertEqual(self.check('from other import router\n@router.get("/")\ndef read(): return []'), [])
        self.assertEqual(self.check('from fastapi import FastAPI\napp = FastAPI()\n@app.websocket("/ws")\nasync def socket(): pass'), [])

    def test_add_api_route_and_static_expansion(self):
        base = 'from fastapi import FastAPI\napp = FastAPI()\n'
        self.assertEqual(self.rules(self.check(base + 'app.add_api_route("/", read)')), ['FA203'])
        self.assertEqual(self.check(base + 'app.add_api_route("/", read, **{"summary":"查询", "description":"查询商品"})'), [])

    def test_dynamic_metadata_requires_manual_review(self):
        result = self.check('from fastapi import FastAPI\napp = FastAPI()\n@app.get("/", summary=TITLE, description=DETAIL)\ndef read(): return []')
        self.assertEqual([item[0] for item in result], ['WARN'])

    def test_read_rollback_is_error_regardless_of_function_name(self):
        code = 'def create_report(db: Session):\n    try:\n        return db.get(Product, 1)\n    except SQLAlchemyError:\n        db.rollback()\n        raise'
        self.assertEqual(self.rules(self.session(code)), ['SA203'])
        self.assertEqual(self.session(code.replace('        db.rollback()\n', '')), [])

    def test_select_statement_and_inherited_session_imports(self):
        code = 'from sqlalchemy import select\ndef read(db: Session):\n    statement = select(Product)\n    try:\n        return db.scalars(statement).all()\n    except SQLAlchemyError:\n        db.rollback()\n        raise'
        result = self.check(code, '### `app/services/product_service.py`（追加函数）\n\n')
        self.assertEqual(self.rules(result), ['SA203'])

    def test_read_recovery_and_unknown_helper_not_misclassified(self):
        self.assertEqual(self.session('def recover(db: Session):\n    db.rollback()'), [])
        self.assertEqual(self.session('def read(db: Session):\n    prepare(db)\n    db.get(Product, 1)\n    db.rollback()'), [])

    def test_sql_text_select_and_update_are_distinguished(self):
        self.assertEqual(self.rules(self.session('def f(db: Session):\n    db.execute(text("SELECT 1"))\n    db.rollback()')), ['SA203'])
        self.assertEqual(self.session('def f(db: Session):\n    db.execute(text("UPDATE products SET stock=0"))\n    db.rollback()'), [])

    def test_dml_scalar_is_not_a_read(self):
        self.assertEqual(self.session('def f(db: Session):\n    db.scalar(update(Product).values(stock=0).returning(Product.id))\n    db.rollback()'), [])

    def test_unknown_execute_is_a_warning_not_guessed_read(self):
        result = self.session('def f(db: Session):\n    db.execute(statement)\n    db.rollback()')
        self.assertEqual([item[0] for item in result], ['WARN'])

    def test_write_that_first_queries_keeps_rollback(self):
        code = 'def get_and_update(db: Session):\n    try:\n        product = db.get(Product, 1)\n        product.stock = 0\n        db.commit()\n    except SQLAlchemyError:\n        db.rollback()\n        raise'
        self.assertEqual(self.rules(self.session(code)), [])
        self.assertEqual(self.rules(self.session(code.replace('        db.rollback()\n', ''))), ['SA204'])

    def test_unprotected_commit_and_wrong_session_fail(self):
        self.assertEqual(self.rules(self.session('def f(db: Session):\n    db.add(product)\n    db.commit()')), ['SA204'])
        code = 'def f(db: Session, other: Session):\n    try:\n        db.add(product)\n        db.commit()\n    except SQLAlchemyError:\n        other.rollback()\n        raise'
        self.assertEqual(self.rules(self.session(code)), ['SA204'])

    def test_sqlalchemy_alias_and_exception_tuple_are_supported(self):
        code = 'from sqlalchemy.orm import Session as S\nfrom sqlalchemy.exc import SQLAlchemyError as E\ndef f(db: S):\n    try:\n        db.add(product)\n        db.commit()\n    except (E, ValueError):\n        db.rollback()\n        raise'
        self.assertEqual(self.check(code), [])

    def test_conditional_and_unreachable_rollback_do_not_pass(self):
        for handler in ['        if flag:\n            db.rollback()\n        raise', '        return None\n        db.rollback()']:
            code = 'def f(db: Session):\n    try:\n        db.add(product)\n        db.commit()\n    except SQLAlchemyError:\n' + handler
            self.assertEqual(self.rules(self.session(code)), ['SA204'])

    def test_each_branch_or_finally_can_provide_rollback(self):
        code = 'def f(db: Session):\n    try:\n        db.add(product)\n        db.commit()\n    except SQLAlchemyError:\n        if flag:\n            db.rollback()\n        else:\n            db.rollback()\n        raise'
        self.assertEqual(self.session(code), [])
        self.assertEqual(self.session('def f(db: Session):\n    try:\n        db.commit()\n    finally:\n        db.rollback()'), [])

    def test_specific_handler_cannot_skip_rollback(self):
        code = 'def f(db: Session):\n    try:\n        db.commit()\n    except IntegrityError:\n        return None\n    except SQLAlchemyError:\n        db.rollback()\n        raise'
        self.assertEqual(self.rules(self.session(code)), ['SA204'])

    def test_begin_context_and_factory_begin_manage_rollback(self):
        self.assertEqual(self.session('def f(db: Session):\n    with db.begin():\n        db.add(product)\n        db.commit()'), [])
        code = 'from sqlalchemy.orm import sessionmaker\nFactory = sessionmaker(bind=engine)\ndef f():\n    with Factory.begin() as db:\n        db.add(product)\n        db.commit()'
        self.assertEqual(self.check(code), [])

    def test_commit_in_else_is_not_caught_by_same_try(self):
        code = 'def f(db: Session):\n    try:\n        db.add(product)\n    except SQLAlchemyError:\n        db.rollback()\n        raise\n    else:\n        db.commit()'
        self.assertEqual(self.rules(self.session(code)), ['SA204'])

    def test_async_rollback_is_recognized(self):
        code = 'from sqlalchemy.ext.asyncio import AsyncSession\nfrom sqlalchemy.exc import SQLAlchemyError\nasync def f(db: AsyncSession):\n    try:\n        await db.commit()\n    except SQLAlchemyError:\n        await db.rollback()\n        raise'
        self.assertEqual(self.check(code), [])

    def test_nested_helpers_do_not_provide_outer_rollback(self):
        code = 'def f(db: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        def cleanup():\n            db.rollback()\n        raise'
        self.assertEqual(self.rules(self.session(code)), ['SA204'])

    def test_commit_inside_finally_cannot_use_its_following_rollback(self):
        code = 'def f(db: Session):\n    try:\n        db.add(product)\n    finally:\n        db.commit()\n        db.rollback()'
        self.assertEqual(self.rules(self.session(code)), ['SA204'])
        protected = 'def f(db: Session):\n    try:\n        pass\n    finally:\n        try:\n            db.commit()\n        except SQLAlchemyError:\n            db.rollback()\n            raise'
        self.assertEqual(self.session(protected), [])

    def test_async_rollback_must_be_awaited_including_aliases(self):
        base = 'from typing import Annotated\nfrom sqlalchemy.ext.asyncio import AsyncSession as AS\nfrom sqlalchemy.exc import SQLAlchemyError\n'
        for declaration, receiver in [('db: AS', 'db'), ('db: Annotated[AS, dependency]', 'alias')]:
            for awaited, expected in [('', ['SA204']), ('await ', [])]:
                with self.subTest(declaration=declaration, receiver=receiver, awaited=awaited):
                    code = base + 'async def f(' + declaration + '):\n    alias = db\n    try:\n        await db.commit()\n    except SQLAlchemyError:\n        ' + awaited + receiver + '.rollback()\n        raise'
                    self.assertEqual(self.rules(self.check(code)), expected)
        for awaited, expected in [('', ['SA204']), ('await ', [])]:
            code = base + 'async def f():\n    db = AS()\n    try:\n        await db.commit()\n    except SQLAlchemyError:\n        ' + awaited + 'db.rollback()\n        raise'
            self.assertEqual(self.rules(self.check(code)), expected)

    def test_later_assignment_cannot_retroactively_alias_a_session(self):
        base = 'def f(db: Session, other: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        other.rollback()\n        raise'
        for suffix in ['', '\n    other = db', '\n    other: Session = db']:
            self.assertEqual(self.rules(self.session(base + suffix)), ['SA204'])
        self.assertEqual(self.rules(self.session(base + '\n    db = None\n    other = None')), ['SA204'])
        self.assertEqual(self.session(base.replace('    try:', '    other = db\n    try:', 1)), [])
        conditional = base.replace('    try:', '    if flag:\n        other = db\n    try:', 1)
        self.assertIn('SA204', self.rules(self.session(conditional)))

    def test_async_context_session_rollback_must_be_awaited(self):
        base = 'from sqlalchemy.ext.asyncio import AsyncSession\nfrom sqlalchemy.exc import SQLAlchemyError\nasync def f():\n    async with AsyncSession() as db:\n        try:\n            await db.commit()\n        except SQLAlchemyError:\n            {awaited}db.rollback()\n            raise'
        for awaited, expected in [('', ['SA204']), ('await ', [])]:
            self.assertEqual(self.rules(self.check(base.format(awaited=awaited))), expected)
            self.assertEqual(self.rules(self.check(base.format(awaited=awaited) + '\n    db = None')), expected)

    def test_sync_context_session_type_is_not_erased_by_later_assignment(self):
        code = 'def f():\n    with Session() as db:\n        db.commit()'
        self.assertEqual(self.rules(self.session(code)), ['SA204'])
        self.assertEqual(self.rules(self.session(code + '\n    db = None')), ['SA204'])

    def test_conditional_non_session_is_not_treated_as_session(self):
        code = 'class Counter:\n    def commit(self):\n        pass\ndef f(flag, counter: Counter):\n    if flag:\n        counter = Counter()\n    counter.commit()'
        self.assertEqual(self.check(code), [])
        self.assertEqual(self.session(code), [])
        later_alias = 'class Counter:\n    def commit(self):\n        pass\ndef f(counter: Counter, db: Session):\n    counter.commit()\n    counter = db'
        self.assertEqual(self.session(later_alias), [])
        conditional_later = later_alias.replace('    counter.commit()', '    if flag:\n        counter = Counter()\n    counter.commit()')
        self.assertEqual(self.session(conditional_later), [])

    def test_alias_roundtrip_is_resolved_by_position_not_just_name(self):
        code = 'def f(db: Session):\n    alias = db\n    db = alias\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        alias.rollback()\n        raise'
        self.assertEqual(self.session(code), [])

    def test_keyword_session_delegation_is_not_asserted_to_be_read_only(self):
        for call in ['prepare(db)', 'prepare(db=db)', 'prepare(session=db)', 'prepare(1, session=db)']:
            code = 'def f(db: Session):\n    try:\n        product = db.get(Product, 1)\n        ' + call + '\n        return product\n    except SQLAlchemyError:\n        db.rollback()\n        raise'
            self.assertNotIn('SA203', self.rules(self.session(code)))
        unrelated = 'def f(db: Session):\n    try:\n        product = db.get(Product, 1)\n        prepare(product=product)\n        return product\n    except SQLAlchemyError:\n        db.rollback()\n        raise'
        self.assertEqual(self.rules(self.session(unrelated)), ['SA203'])

    def test_nested_finally_cleanup_is_recognized_on_exception_paths(self):
        code = 'def f(db: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        try:\n            logger.exception("failed")\n        finally:\n            db.rollback()\n        raise'
        self.assertEqual(self.session(code), [])
        self.assertEqual(self.rules(self.session(code.replace('            db.rollback()', '            pass'))), ['SA204'])
        conditional = code.replace('            db.rollback()', '            if flag:\n                db.rollback()')
        self.assertEqual(self.rules(self.session(conditional)), ['SA204'])
        asynchronous = 'from sqlalchemy.ext.asyncio import AsyncSession\nfrom sqlalchemy.exc import SQLAlchemyError\n' + code.replace('def f(db: Session):', 'async def f(db: AsyncSession):').replace('db.commit()', 'await db.commit()').replace('db.rollback()', 'await db.rollback()')
        self.assertEqual(self.check(asynchronous), [])

    def test_nested_cleanup_attempt_is_not_erased_by_empty_finally(self):
        base = 'def f(db: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        try:\n            db.rollback()\n        finally:\n            pass\n        raise'
        self.assertEqual(self.session(base), [])
        unsafe = base.replace('            db.rollback()', '            logger.exception("failed")\n            db.rollback()')
        self.assertEqual(self.rules(self.session(unsafe)), ['SA204'])
        protected = base.replace('            db.rollback()\n        finally:\n            pass', '            logger.exception("failed")\n        except Exception:\n            logger.exception("logging failed")\n        finally:\n            db.rollback()')
        self.assertEqual(self.session(protected), [])

    def test_logging_failure_cannot_skip_the_required_rollback(self):
        base = 'def f(db: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n{cleanup}\n        raise'
        safe = '        db.rollback()\n        logger.exception("failed")'
        unsafe = '        logger.exception("failed")\n        db.rollback()'
        self.assertEqual(self.session(base.format(cleanup=safe)), [])
        self.assertEqual(self.rules(self.session(base.format(cleanup=unsafe))), ['SA204'])

    def test_cli_transaction_review_regressions(self):
        base = 'from sqlalchemy.orm import Session\nfrom sqlalchemy.exc import SQLAlchemyError\n'
        cases = [
            (base + 'def f(db: Session):\n    try:\n        pass\n    finally:\n        db.commit()\n        db.rollback()', 1),
            ('from sqlalchemy.ext.asyncio import AsyncSession\nfrom sqlalchemy.exc import SQLAlchemyError\nasync def f(db: AsyncSession):\n    try:\n        await db.commit()\n    except SQLAlchemyError:\n        db.rollback()\n        raise', 1),
            (base + 'def f(db: Session, other: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        other.rollback()\n        raise\n    other = db', 1),
            (base + 'def f(db: Session):\n    try:\n        db.get(Product, 1)\n        prepare(db=db)\n    except SQLAlchemyError:\n        db.rollback()\n        raise', 0),
            (base + 'def f(db: Session):\n    try:\n        db.commit()\n    except SQLAlchemyError:\n        try:\n            logger.exception("failed")\n        finally:\n            db.rollback()\n        raise', 0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'note.md'
            for code, expected in cases:
                with self.subTest(code=code):
                    # Keep these transaction fixtures valid under the independent docstring gate.
                    code = code.replace('):\n    try:', '):\n    """演示事务操作与异常清理。"""\n    try:')
                    p.write_text('```python\n' + code + '\n```\n', encoding='utf-8')
                    result = subprocess.run([sys.executable, str(SKILL_ROOT / 'scripts/check_notes.py'), str(p)], capture_output=True)
                    self.assertEqual(result.returncode, expected, result.stdout.decode('utf-8'))
                    self.assertEqual('SA204' in result.stdout.decode('utf-8'), expected == 1)

    def test_per_rule_exception_is_auditable_and_local(self):
        text = '<!-- formal-docs: python-gate-ignore rules="FA203" reason="已发布旧课对照，不作为新接口模板" -->\n'
        result = self.check('@router.get("/")\ndef read(): return []', 'FastAPI\n' + text)
        self.assertEqual([item[0] for item in result], ['INFO'])

    def test_cli_rejects_missing_metadata_and_accepts_complete_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'note.md'
            for metadata, expected in [('', 1), (', summary="查询", description="查询列表"', 0)]:
                p.write_text('```python\nfrom fastapi import FastAPI\napp = FastAPI()\n@app.get("/"' + metadata + ')\ndef read():\n    """查询列表。"""\n    return []\n```\n', encoding='utf-8')
                result = subprocess.run([sys.executable, str(SKILL_ROOT / 'scripts/check_notes.py'), str(p)], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout.decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
