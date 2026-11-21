import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import check_file, markdown_lines
from scripts.python_gates import check_python_practices


class PythonGateTests(unittest.TestCase):
    def check(self, code, config=None):
        return check_python_practices(('```python\n' + code + '\n```\n').splitlines(), markdown_lines, config or {})

    def rules(self, results):
        return [r[2].split(':')[0] for r in results if r[0] == 'ERROR']

    def test_function_import_is_error_with_exact_line(self):
        results = self.check('def f():\n    import os\n    return os.name')
        self.assertEqual(self.rules(results), ['PY101'])
        self.assertEqual(results[0][1], 3)

    def test_import_forms_and_module_order(self):
        self.assertEqual(self.rules(self.check('import os, sys')), ['PY102'])
        self.assertEqual(self.rules(self.check('from os import *')), ['PY103'])
        self.assertEqual(self.rules(self.check('x = 1\nimport os')), ['PY104'])
        self.assertEqual(self.check('"""module"""\n__all__ = ["f"]\nfrom os import path, name\nx = 1'), [])
        self.assertEqual(self.check('__version__: str = "1"\nimport os'), [])

    def test_module_conditional_import_is_not_function_import(self):
        self.assertEqual(self.check('from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import os'), [])

    def test_constant_path_in_mcp_lesson_warns_without_flagging_the_server(self):
        code = (
            'from pathlib import Path\nfrom mcp.server import MCPServer\n'
            'materials_dir = Path(__file__).resolve().parent / "materials"\n'
            'mcp = MCPServer("学习资料")\n'
            'paths = materials_dir.rglob("*.md")'
        )
        warnings = self.check(code)
        self.assertEqual([(level, line, rule.split(":")[0]) for level, line, rule, _ in warnings],
                         [('WARN', 4, 'PY107')])
        self.assertIn('`MATERIALS_DIR`', warnings[0][3])
        self.assertEqual(self.check(code.replace('materials_dir', 'MATERIALS_DIR')), [])

    def test_explicit_final_literals_and_path_import_aliases_warn(self):
        code = (
            'import pathlib as paths\nimport typing as types\n'
            'from typing_extensions import Final as Fixed\n'
            'rootDir = paths.Path(__file__).parent / "data" / "samples"\n'
            'retry_limit: Fixed = 3\n'
            'allowed_types: types.Final[tuple[str, ...]] = (".md", ".txt")'
        )
        hits = self.check(code)
        self.assertEqual([line for level, line, rule, _ in hits if level == 'WARN' and rule.startswith('PY107:')],
                         [5, 6, 7])
        self.assertIn('`ROOT_DIR`', hits[0][3])

    def test_ambiguous_bindings_are_not_constant_candidates(self):
        cases = {
            'settings and instances': (
                'from pathlib import Path\nfrom typing import Final\n'
                'mcp = MCPServer("example")\nserver: Final = MCPServer("example")\n'
                'port = 8080\nlabels: Final = ["sample"]\n'
                'path = Path(home_dir)\noutput = Path(__file__).parent / configured_name'
            ),
            'rebinding': (
                'from pathlib import Path\n'
                'materials_dir = Path(__file__).parent / "materials"\n'
                'if alternate:\n    materials_dir = Path(alternate)'
            ),
            'shadowed import': (
                'from pathlib import Path\nPath = CustomPath\n'
                'materials_dir = Path(__file__).parent / "materials"'
            ),
            'local paths': (
                'from pathlib import Path\n'
                'def list_notes():\n    materials_dir = Path(__file__).parent / "materials"\n'
                '    return list(materials_dir.iterdir())'
            ),
            'unconfirmed imports': 'materials_dir = Path(__file__).resolve().parent / "materials"\nlimit: Final = 3',
        }
        for name, code in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.check(code), [])

    def test_except_exception_and_finally_are_not_bare_except(self):
        self.assertEqual(self.rules(self.check('try:\n    f()\nexcept:\n    pass')), ['PY105'])
        self.assertEqual(self.check('try:\n    f()\nexcept Exception:\n    raise\nfinally:\n    close()'), [])

    def test_strings_do_not_trigger_rules(self):
        self.assertEqual(self.check('example = "import os, sys\\ndef f(): import os"'), [])

    def test_alias_base_model_and_payload_old_methods_under_v2(self):
        code = ('from pydantic import BaseModel as BM, ConfigDict\nclass User(BM):\n'
                '    model_config = ConfigDict(from_attributes=True)\n'
                'def f(payload: User):\n    return payload.dict()\n'
                'result = User.parse_obj({})')
        self.assertEqual(self.rules(self.check(code)), ['PD201', 'PD201'])

    def test_modern_pydantic_and_python_dict_are_allowed(self):
        code = ('from pydantic import BaseModel, ConfigDict\nclass User(BaseModel):\n'
                '    model_config = ConfigDict(from_attributes=True)\n'
                'def f(payload: User):\n    return payload.model_dump()\n'
                'result = dict(name="x")\nother.json()')
        self.assertEqual(self.check(code), [])

    def test_class_config_and_validator_are_v2_errors(self):
        code = ('from pydantic import BaseModel, validator\nclass User(BaseModel):\n'
                '    class Config:\n        orm_mode = True')
        cfg = {'python_api_versions': {'pydantic': 2}}
        self.assertEqual(set(self.rules(self.check(code, cfg))), {'PD201', 'PD202'})
        self.assertEqual(self.check(code, {'python_api_versions': {'pydantic': 1}}), [])

    def test_explicit_pydantic_v1_import_is_not_rejected(self):
        self.assertEqual(self.check('from pydantic.v1 import BaseModel, validator\nclass User(BaseModel):\n    class Config:\n        orm_mode = True', {'python_api_versions': {'pydantic': 2}}), [])

    def test_old_orm_mode_key_in_new_config_is_rejected(self):
        for config in ['ConfigDict(orm_mode=True)', '{"orm_mode": True}']:
            code = 'from pydantic import BaseModel, ConfigDict\nclass User(BaseModel):\n    model_config = ' + config
            self.assertEqual(self.rules(self.check(code)), ['PD202'])

    def test_legacy_session_query_requires_a_session_and_v2(self):
        code = 'from sqlalchemy.orm import Session, Mapped\ndef f(db: Session):\n    return db.query(User).all()\ndef g(search):\n    return search.query("x")'
        self.assertEqual(self.rules(self.check(code)), ['SA201'])
        self.assertEqual(self.check(code, {'python_api_versions': {'sqlalchemy': 1}}), [])

    def test_session_factory_context_manager_and_annotated_parameter(self):
        code = ('from typing import Annotated\nfrom sqlalchemy.orm import Session, sessionmaker, Mapped\n'
                'Factory = sessionmaker(bind=engine)\n'
                'def f(db: Annotated[Session, "metadata"]):\n    return db.query(User)\n'
                'def g():\n    with Factory() as other:\n        return other.query(User)')
        self.assertEqual(self.rules(self.check(code)), ['SA201', 'SA201'])

    def test_engine_execute_requires_known_engine(self):
        code = 'from sqlalchemy import create_engine\nengine = create_engine("sqlite://")\nengine.execute("select 1")\nother.execute("select 1")'
        self.assertEqual(self.rules(self.check(code, {'python_api_versions': {'sqlalchemy': 2}})), ['SA202'])

    def test_modern_sqlalchemy_query_passes(self):
        code = 'from sqlalchemy import select\nfrom sqlalchemy.orm import Session, Mapped\ndef f(db: Session):\n    return db.scalars(select(User)).all()'
        self.assertEqual(self.check(code), [])

    def test_explicit_receiver_reassignment_does_not_keep_old_type(self):
        code = 'from sqlalchemy.orm import Session, Mapped\ndef f(db: Session):\n    db = Other()\n    return db.query("x")'
        self.assertEqual(self.check(code), [])

    def test_lifespan_does_not_needlessly_apply_to_unrelated_object(self):
        code = 'from fastapi import FastAPI as App\napp = App()\n@app.on_event("startup")\ndef start():\n    pass\nother.on_event("x")'
        self.assertEqual(self.rules(self.check(code)), ['FA201'])
        self.assertEqual(self.check('from fastapi import FastAPI\napp = FastAPI(lifespan=lifespan)'), [])

    def test_callback_exception_logging_requires_exception_instance(self):
        for arg, expected in [('', ['LOG201']), (', exc_info=True', ['LOG201']), (', exc_info=exc', [])]:
            code = ('import logging\nfrom fastapi import FastAPI\nlogger = logging.getLogger(__name__)\n'
                    'app = FastAPI()\n@app.exception_handler(Exception)\n'
                    'def handle(request, exc):\n    logger.exception("failed"' + arg + ')')
            self.assertEqual(self.rules(self.check(code)), expected)

    def test_logging_in_except_uses_active_context(self):
        code = 'import logging\nlogger = logging.getLogger(__name__)\ndef handle():\n    try:\n        f()\n    except Exception:\n        logger.exception("failed")'
        self.assertEqual(self.check(code), [])

    def test_async_handler_is_not_assumed_to_lose_exception_context(self):
        code = 'import logging\nlogger = logging.getLogger(__name__)\nasync def handler(request, exc):\n    logger.exception("failed")\napp.add_exception_handler(Exception, handler)'
        self.assertEqual(self.check(code), [])

    def test_registered_callback_and_regular_exception_method(self):
        code = ('import logging\nlogger = logging.getLogger(__name__)\n'
                'def handle(request, exc):\n    logger.exception("failed")\n'
                'app.add_exception_handler(Exception, handle)\nother.exception("x")')
        self.assertEqual(self.rules(self.check(code)), ['LOG201'])

    def test_optional_model_annotation_still_identifies_payload(self):
        code = 'from pydantic import BaseModel, ConfigDict\nclass User(BaseModel): pass\ndef f(payload: User | None):\n    return payload.dict()'
        self.assertEqual(self.rules(self.check(code)), ['PD201'])

    def test_http_exception_should_be_raised_only_in_known_routes(self):
        code = ('from fastapi import FastAPI, HTTPException\napp = FastAPI()\n'
                '@app.get("/", summary="查询", description="查询资源")\ndef read():\n    return HTTPException(status_code=404)\n'
                'def exception_factory():\n    return HTTPException(status_code=404)')
        self.assertEqual(self.rules(self.check(code)), ['FA202'])
        self.assertEqual(self.check(code.replace('return HTTPException', 'raise HTTPException')), [])

    def test_generic_exception_response_cannot_expose_raw_error(self):
        code = ('from fastapi import FastAPI\nfrom fastapi.responses import JSONResponse\n'
                'app = FastAPI()\n@app.exception_handler(Exception)\n'
                'def handle(request, exc):\n    return JSONResponse(content={"message": str(exc)}, status_code=500)')
        self.assertEqual(self.rules(self.check(code)), ['ERR201'])
        self.assertEqual(self.check(code.replace('str(exc)', '"服务器内部错误"')), [])
        self.assertEqual(self.check(code.replace('exception_handler(Exception)', 'exception_handler(BusinessError)')), [])

    def test_rule_specific_exception_does_not_disable_other_rules_or_next_block(self):
        text = ('<!-- formal-docs: python-gate-ignore rules="PY101" reason="已确认的循环依赖：a 调用 b，b 需要 a 类型" -->\n'
                '```python\ndef f():\n    import os, sys\n```\n'
                '```python\ndef g():\n    import os\n```\n')
        results = check_python_practices(text.splitlines(), markdown_lines, {})
        self.assertEqual(self.rules(results), ['PY102', 'PY101'])
        self.assertEqual(sum(r[0] == 'INFO' for r in results), 1)

    def test_blank_reason_and_unknown_rule_do_not_bypass(self):
        for rule, reason in [('PY101', '  '), ('ALL', '对照')]:
            text = '<!-- formal-docs: python-gate-ignore rules="' + rule + '" reason="' + reason + '" -->\n```python\ndef f():\n    import os\n```'
            self.assertEqual(self.rules(check_python_practices(text.splitlines(), markdown_lines, {})), ['PY101'])

    def test_syntax_coverage_and_output_exclusion(self):
        self.assertEqual(self.rules(self.check('def f(BROKEN')), ['PY000'])
        self.assertEqual(self.check('def f(page: int = 1):'), [])
        self.assertEqual(check_python_practices('```text\nimport os, sys\n```'.splitlines(), markdown_lines, {}), [])

    def test_invalid_version_config_is_error(self):
        for config in [{'python_api_versions': []}, {'python_api_versions': {'pydantic': True}}, {'python_api_versions': {'sqlalchemy': 'latest'}}]:
            self.assertTrue(any(r[0] == 'ERROR' and r[2] == 'Python版本配置' for r in self.check('pass', config)))

    def test_unknown_library_version_does_not_assume_v2(self):
        self.assertEqual(self.check('from sqlalchemy.orm import Session\ndef f(db: Session):\n    return db.query(User)'), [])
        self.assertEqual(self.check('from pydantic import BaseModel\nclass User(BaseModel): pass\nUser.parse_obj({})'), [])

    def test_cli_gate_returns_nonzero_and_does_not_execute(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'note.md'
            sentinel = Path(tmp) / 'MUST_NOT_EXIST'
            path.write_text('```python\nfrom pathlib import Path\n'
                            f'Path({str(sentinel)!r}).touch()\n'
                            'def f():\n    import os\n```\n', encoding='utf-8')
            result = subprocess.run([sys.executable, str(SKILL_ROOT / 'scripts/check_notes.py'), str(path)], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b'PY101', result.stdout)
            self.assertFalse(sentinel.exists())


if __name__ == '__main__':
    unittest.main()
