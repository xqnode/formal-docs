"""Adversarial review fixtures, not recommended application naming or code style."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.check_notes import markdown_lines
from scripts.code_comments import mask_javascript
from scripts.course_balance import analyze
from scripts.frontend_gates import check_frontend_practices
from scripts.python_gates import check_python_practices
from scripts.sql_gates import check_sql_practices


class ReviewRegressions(unittest.TestCase):
    def sql(self, code):
        return check_sql_practices(('```sql\n' + code + '\n```').splitlines(), markdown_lines)

    def vue(self, script):
        return check_frontend_practices(('```vue\n<template/>\n<script setup>\n' + script + '\n</script>\n```').splitlines(), markdown_lines)

    def python(self, text):
        return check_python_practices(text.splitlines(), markdown_lines, {'python_api_versions': {'pydantic': 2}})

    def test_alter_options_are_one_statement_even_with_commas(self):
        for clause in ['DEFAULT CHARACTER SET utf8mb4, COLLATE utf8mb4_unicode_ci', 'COLLATE utf8mb4_unicode_ci, DEFAULT CHARSET=utf8mb4', "COMMENT='活动表', CHARSET=utf8mb4, COLLATE=utf8mb4_unicode_ci"]:
            self.assertEqual(self.sql('ALTER TABLE t ' + clause + ';'), [])

    def test_separate_alters_do_not_supply_each_others_missing_options(self):
        hits = self.sql('ALTER TABLE t CHARSET=utf8mb4; ALTER TABLE t COLLATE=utf8mb4_unicode_ci;')
        self.assertEqual([h[2] for h in hits], ['SQL203', 'SQL203'])

    def test_alter_does_not_merge_column_options_with_table_options(self):
        hits = self.sql("ALTER TABLE t ADD name VARCHAR(20) COLLATE utf8mb4_unicode_ci COMMENT '名称', CHARSET=utf8mb4;")
        self.assertEqual([h[2] for h in hits], ['SQL203'])

    def test_text_shorthands_cannot_hide_conflicting_effective_encoding(self):
        for definition in ['NCHAR(20)', 'NVARCHAR(20)', 'NATIONAL CHAR(20)', 'VARCHAR(20) ASCII', 'VARCHAR(20) UNICODE', 'VARCHAR(20) BINARY', 'TEXT BINARY']:
            hits = self.sql("CREATE TABLE t(name " + definition + " COMMENT '名称') CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动表';")
            self.assertTrue(any(h[2] == 'SQL203' for h in hits), definition)

    def test_real_binary_columns_and_comment_words_are_not_text_overrides(self):
        for definition in ['BINARY(20)', 'VARBINARY(20)', 'BLOB', 'VARCHAR(20)']:
            self.assertEqual(self.sql("CREATE TABLE t(payload " + definition + " COMMENT 'BINARY数据说明') CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='数据表';"), [])

    def test_explicit_unicode_collation_is_not_ignored_for_binary_attribute(self):
        self.assertEqual(self.sql("CREATE TABLE t(name VARCHAR(20) BINARY COLLATE utf8mb4_unicode_ci COMMENT '名称') CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动表';"), [])

    def test_business_api_alias_is_not_mistaken_for_global_fetch(self):
        # Deliberately adversarial alias; course examples keep getActivity unchanged.
        for declaration in ["import { getActivity as fetch } from './api/activity.js'", "import fetch from './api/activity.js'"]:
            self.assertEqual(self.vue(declaration + '\nconst activity = await fetch(1)'), [])

    def test_http_client_named_fetch_still_fails(self):
        hits = self.vue("import fetch from 'axios'\nawait fetch('/api/activities/1')")
        self.assertTrue(any(h[0] == 'ERROR' and h[2] == 'FE202' for h in hits))

    def test_import_example_string_cannot_shadow_a_real_fetch_call(self):
        script = '''import { getActivity } from './api/activity.js'; const example = "import { other as fetch } from './api/other.js'"
await fetch('/api/activities/1')'''
        self.assertEqual([(h[0], h[2]) for h in self.vue(script)], [('WARN', 'FE202')])

    def test_fetch_resource_urls_are_not_hard_classified_as_business(self):
        for target in ['/help.json', './help.md', '/assets/icon.svg', 'https://cdn.example.com/logo.png', 'data:text/plain,help', 'blob:example']:
            self.assertFalse(any(h[0] == 'ERROR' for h in self.vue(f"const resource = await fetch('{target}')")))

    def test_json_business_endpoints_are_not_exempted_as_static_files(self):
        self.assertEqual([(h[0], h[2]) for h in self.vue("await fetch('/api/activities.json')")], [('WARN', 'FE202')])

    def test_ambiguous_local_fetch_binding_requests_review_instead_of_hard_error(self):
        hits = self.vue('function load(fetch) { return fetch(1) }')
        self.assertEqual([(h[0], h[2]) for h in hits], [('WARN', 'FE202')])

    def test_invalid_url_literal_does_not_crash_checker(self):
        self.assertTrue(self.vue("await fetch('http://[')"))

    def test_real_calls_inside_template_expressions_are_checked(self):
        for expression in ["`${await request.get('/api/activities/1')}`", "`text ${`nested ${await request.get('/api/activities/1')}`}`", "`${({name: await request.get('/api/activities/1')}).name}`"]:
            hits = self.vue("import request from './api/request.js'\nconst result = " + expression)
            self.assertTrue(any(h[0] == 'ERROR' and h[2] == 'FE202' for h in hits), expression)

    def test_literal_template_text_and_escaped_interpolation_are_not_calls(self):
        for literal in ["`request.get('/api')`", r"`\${request.get('/api')}`", '`fetch("/api")`']:
            self.assertEqual(self.vue("import request from './api/request.js'\nconst example = " + literal), [])

    def test_comments_strings_and_regex_inside_interpolation_are_not_calls(self):
        script = r'''import request from './api/request.js'
const example = `${ /request.get\('x'\)/.test(text) ? "request.get('/x')" : 1 /* request.get('/x') */ }`'''
        self.assertEqual(self.vue(script), [])

    def test_multiline_call_has_real_line_number(self):
        hits = self.vue("import request from './api/request.js'\nconst message = `text\n${await request\n .get('/api/activities/1')}`")
        self.assertEqual([(h[1], h[2]) for h in hits], [(6, 'FE202')])

    def test_javascript_mask_keeps_offsets_and_executable_expression(self):
        code = 'const text = `中文\n${ await request.get("/api") }`; // request.get("/fake")'
        masked = mask_javascript(code)
        self.assertEqual(len(code), len(masked))
        self.assertEqual([i for i, c in enumerate(code) if c == '\n'], [i for i, c in enumerate(masked) if c == '\n'])
        self.assertEqual(masked.index('request.get'), code.index('request.get'))
        self.assertEqual(masked.count('request.get'), 1)

    def test_dict_and_untyped_parameters_shadow_global_pydantic_instance(self):
        for parameter in ['item: dict', 'item', '*item', '**item']:
            text = "```python\nfrom pydantic import BaseModel\nclass Item(BaseModel):\n    name: str\nitem=Item(name='x')\ndef copy_options(" + parameter + "):\n    return item.copy()\n```"
            self.assertFalse(any(h[2].startswith('PD201') for h in self.python(text)), parameter)

    def test_actual_typed_model_parameters_still_fail_on_old_api(self):
        hits = self.python('```python\nfrom pydantic import BaseModel\nclass Item(BaseModel): pass\ndef copy_item(item: Item):\n    return item.copy()\n```')
        self.assertTrue(any(h[2].startswith('PD201') for h in hits))

    def test_future_import_cannot_erase_an_earlier_violation(self):
        text = "```python\nfrom pydantic import BaseModel\nclass Item(BaseModel): pass\nitem=Item()\nitem.dict()\n```\n```python\nfrom other_module import BaseModel\n```"
        self.assertTrue(any(h[1] == 5 and h[2].startswith('PD201') for h in self.python(text)))

    def test_previous_class_base_keeps_its_declaration_import(self):
        text = "```python\nfrom pydantic import BaseModel\nclass Item(BaseModel): pass\n```\n```python\nfrom other_module import BaseModel\nitem=Item()\nitem.dict()\n```"
        self.assertTrue(any(h[2].startswith('PD201') for h in self.python(text)))

    def test_explicit_files_do_not_share_conflicting_import_aliases(self):
        text = "## `app/schema.py`\n```python\nfrom pydantic import BaseModel\nclass Item(BaseModel): pass\n```\n## `app/helpers.py`\n```python\nfrom external import BaseModel\nclass Item(BaseModel): pass\nitem=Item()\nitem.dict()\n```"
        self.assertFalse(any(h[2].startswith('PD201') for h in self.python(text)))

    def test_same_file_incremental_imports_are_still_available(self):
        text = "## `app/schema.py`\n```python\nfrom pydantic import BaseModel\n```\n```python\nclass Item(BaseModel): pass\nItem.parse_obj({})\n```"
        self.assertTrue(any(h[2].startswith('PD201') for h in self.python(text)))

    def test_standalone_single_digit_filename_is_not_forced_into_series(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / '1. 安装说明.md'
            path.write_text('独立的软件安装说明，运行后核对版本信息。', encoding='utf-8')
            self.assertEqual(analyze(path, markdown_lines)['scope'], 'standalone')
            path.write_text('下一节将编写接口。', encoding='utf-8')
            self.assertEqual(analyze(path, markdown_lines)['scope'], 'series')


if __name__ == '__main__':
    unittest.main()
