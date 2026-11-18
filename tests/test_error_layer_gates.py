import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import markdown_lines
from scripts.python_gates import check_python_practices


class ErrorLayerGateTests(unittest.TestCase):
    def check(self, code, path='app/services/product_service.py'):
        lines = ('### `' + path + '`\n\n```python\n' + code + '\n```\n').splitlines()
        return check_python_practices(lines, markdown_lines, {})

    def errors(self, result):
        return [item[2].split(':')[0] for item in result if item[0] == 'ERROR']

    def route(self, statement):
        return ('from fastapi import APIRouter, HTTPException\n'
                'from app.common.exceptions import BusinessError\n'
                'from app.common.response import Response\nrouter = APIRouter()\n'
                '@router.get("/", summary="查询商品", description="按ID查询商品")\n'
                'def read():\n    """查询商品，失败时抛出相应异常。"""\n    ' + statement)

    def test_service_and_other_business_layer_must_not_raise_http_exception(self):
        code = ('from fastapi import HTTPException\nfrom app.common.exceptions import BusinessError\n'
                'def read():\n    raise HTTPException(status_code=404, detail="商品不存在")')
        for path in ['app/services/product_service.py', 'app/repositories/product.py', 'app/domain/product.py']:
            with self.subTest(path=path):
                self.assertEqual(self.errors(self.check(code, path)), ['ERR202'])
                self.assertEqual(self.check(code.replace('HTTPException(status_code=404, detail=', 'BusinessError(code=404, message='), path), [])

    def test_api_http_exception_is_correct_and_business_error_is_rejected(self):
        self.assertEqual(self.check(self.route('raise HTTPException(status_code=404, detail="商品不存在")'), 'app/api/products.py'), [])
        code = self.route('raise BusinessError("商品不存在", code=404)')
        self.assertEqual(self.errors(self.check(code, 'app/api/products.py')), ['ERR202'])

    def test_route_without_file_heading_is_recognized(self):
        code = self.route('raise BusinessError("商品不存在", code=404)')
        lines = ('```python\n' + code + '\n```').splitlines()
        self.assertEqual(self.errors(check_python_practices(lines, markdown_lines, {})), ['ERR202'])

    def test_error_response_is_not_a_substitute_for_api_http_exception(self):
        for expression in ['Response(code=404, message="商品不存在")', 'Response(code="404", message="商品不存在")', 'Response.error(code=404, message="商品不存在")']:
            self.assertEqual(self.errors(self.check(self.route('return ' + expression), 'app/api/products.py')), ['ERR202'])

    def test_success_response_is_allowed(self):
        for expression in ['Response(code=200, message="请求成功", data=[])', 'Response.success(data=[])']:
            self.assertEqual(self.check(self.route('return ' + expression), 'app/api/products.py'), [])

    def test_service_error_response_is_rejected(self):
        code = 'from app.common.response import Response\ndef read():\n    return Response.error(code=404, message="商品不存在")'
        self.assertEqual(self.errors(self.check(code)), ['ERR202'])

    def test_alias_imports_are_supported(self):
        code = 'from fastapi import HTTPException as HE\nfrom app.common.exceptions import BusinessError as BE\ndef read():\n    raise HE(status_code=404, detail="商品不存在")'
        self.assertEqual(self.errors(self.check(code)), ['ERR202'])
        self.assertEqual(self.check(code.replace('HE(status_code=404, detail=', 'BE(code=404, message=')), [])
        response = 'from app.common.response import Response as Result\ndef read():\n    return Result(code=404, message="商品不存在")'
        self.assertEqual(self.errors(self.check(response, 'app/api/products.py')), ['ERR202'])

    def test_incremental_api_inherits_business_error_context(self):
        code = 'def read():\n    raise BusinessError("商品不存在", code=404)'
        self.assertEqual(self.errors(self.check(code, 'app/api/products.py')), ['ERR202'])

    def test_async_service_is_checked(self):
        code = 'from starlette.exceptions import HTTPException\nfrom app.common.exceptions import BusinessError\nasync def read():\n    raise HTTPException(status_code=404, detail="商品不存在")'
        self.assertEqual(self.errors(self.check(code)), ['ERR202'])

    def test_framework_response_is_not_confused_with_project_schema(self):
        code = 'from fastapi import Response\nfrom app.common.exceptions import BusinessError\ndef read():\n    return Response(status_code=404, content="商品不存在")'
        self.assertEqual(self.check(code, 'app/api/products.py'), [])

    def test_registered_error_handler_can_construct_error_response(self):
        code = ('from fastapi import FastAPI\nfrom app.common.exceptions import BusinessError\n'
                'from app.common.response import Response\napp = FastAPI()\n'
                '@app.exception_handler(BusinessError)\ndef handle(request, exc):\n'
                '    return Response.error(code=exc.code, message=str(exc))')
        self.assertEqual(self.check(code, 'app/common/exceptions.py'), [])
        registration = code.replace('@app.exception_handler(BusinessError)\n', '') + '\napp.add_exception_handler(BusinessError, handle)'
        self.assertEqual(self.check(registration, 'app/common/exceptions.py'), [])

    def test_exception_factory_and_database_reraise_are_not_business_layer_violations(self):
        code = 'from app.common.exceptions import BusinessError\ndef make_error():\n    return BusinessError("商品不存在", code=404)\ndef work():\n    try:\n        operation()\n    except DatabaseError:\n        raise'
        self.assertEqual(self.check(code, 'app/common/exceptions.py'), [])

    def test_plain_fastapi_without_unified_error_contract_is_unchanged(self):
        code = 'from fastapi import HTTPException\ndef helper():\n    raise HTTPException(status_code=404, detail="商品不存在")'
        self.assertEqual(self.check(code), [])

    def test_unknown_layer_is_not_guessed_from_function_name(self):
        code = 'from fastapi import HTTPException\nfrom app.common.exceptions import BusinessError\ndef product_service():\n    raise HTTPException(status_code=404, detail="商品不存在")'
        self.assertEqual(self.check(code, 'example.py'), [])

    def test_dynamic_response_code_requires_manual_review(self):
        result = self.check(self.route('return Response(code=result_code, message="结果")'), 'app/api/products.py')
        self.assertEqual([item[0] for item in result], ['WARN'])

    def test_inherited_api_route_return_http_exception_is_still_rejected(self):
        code = 'from fastapi import HTTPException\n@router.get("/", summary="查询", description="查询商品")\ndef read():\n    return HTTPException(status_code=404, detail="商品不存在")'
        self.assertEqual(self.errors(self.check(code, 'app/api/products.py')), ['FA202'])

    def test_rule_specific_exception_is_auditable(self):
        code = self.route('raise BusinessError("商品不存在", code=404)')
        lines = ('<!-- formal-docs: python-gate-ignore rules="ERR202" reason="已发布旧课的分层对照" -->\n```python\n' + code + '\n```').splitlines()
        findings = check_python_practices(lines, markdown_lines, {})
        self.assertEqual([item[0] for item in findings], ['INFO'])

    def test_cli_rejects_wrong_layer_and_accepts_correct_http_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'note.md'
            for statement, expected in [('raise BusinessError("商品不存在", code=404)', 1), ('return Response(code=404, message="商品不存在")', 1), ('raise HTTPException(status_code=404, detail="商品不存在")', 0)]:
                p.write_text('### `app/api/products.py`\n\n```python\n' + self.route(statement) + '\n```', encoding='utf-8')
                result = subprocess.run([sys.executable, str(SKILL_ROOT / 'scripts/check_notes.py'), str(p)], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout.decode('utf-8'))
                self.assertEqual('ERR202' in result.stdout.decode('utf-8'), expected == 1)


if __name__ == '__main__':
    unittest.main()
