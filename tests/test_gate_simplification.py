import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_notes import markdown_lines
from scripts.frontend_gates import check_frontend_practices
from scripts.java_gates import check_java_practices
from scripts.sql_gates import check_sql_practices
from scripts.reading_burden import document_report, review_errors


class SimplificationTests(unittest.TestCase):
    def test_specific_short_reasons_are_valid_in_all_new_gate_families(self):
        for family, rule, code, language, checker in [
            ('frontend', 'FE202', '<script setup>\nimport request from "./api/request.js"\nrequest.get("/x")\n</script>', 'vue', check_frontend_practices),
            ('java', 'JAVA202', 'return ResponseEntity.ok(Response.error(404,"missing"));', 'java', check_java_practices),
            ('sql', 'SQL201', 'CREATE TABLE a(id INT);', 'sql', check_sql_practices),
        ]:
            marker = f'<!-- formal-docs: {family}-gate-ignore rules="{rule}" reason="旧接口对照" -->\n'
            text = marker + '```' + language + '\n' + code + '\n```'
            hits = checker(text.splitlines(), markdown_lines)
            self.assertTrue(any(h[0] == 'INFO' and h[2] == rule for h in hits), family)

    def test_short_dialect_reason_is_valid_and_single_block_only(self):
        sqlite_marker = '<!-- formal-docs: sql-dialect="sqlite" reason="SQLite语法示例" -->\n'
        block = '```sql\nCREATE TABLE a(id INT);\n```\n'
        self.assertEqual(check_sql_practices((sqlite_marker + block).splitlines(), markdown_lines), [])
        self.assertTrue(any(h[0] == 'ERROR' for h in check_sql_practices((sqlite_marker + block + block).splitlines(), markdown_lines)))
        pg_marker = '<!-- formal-docs: sql-dialect="postgresql" reason="PG语法示例" -->\n'
        pg_hits = [h[2] for h in check_sql_practices((pg_marker + block).splitlines(), markdown_lines) if h[0] == 'ERROR']
        self.assertCountEqual(pg_hits, ['SQL201', 'SQL202'])
        next_hits = [h[2] for h in check_sql_practices((pg_marker + block + block).splitlines(), markdown_lines) if h[0] == 'ERROR']
        self.assertIn('SQL203', next_hits)

    def test_empty_and_whitespace_reasons_still_do_not_exempt(self):
        for reason in ['', '   ']:
            text = f'<!-- formal-docs: java-gate-ignore rules="JAVA202" reason="{reason}" -->\n```java\nreturn ResponseEntity.ok(Response.error(404,"missing"));\n```'
            self.assertTrue(any(h[0] == 'ERROR' for h in check_java_practices(text.splitlines(), markdown_lines)))

    def test_fetch_endpoints_and_assets_get_the_same_manual_hint(self):
        for route in ['/search.json', '/api/search.json', '/help.json', '/activities/1']:
            text = '```vue\n<script setup>await fetch(' + repr(route) + ')</script>\n```'
            self.assertEqual([(h[0], h[2]) for h in check_frontend_practices(text.splitlines(), markdown_lines)], [('WARN', 'FE202')])

    def test_reference_instructions_do_not_require_three_opening_judgments(self):
        text = '## 运行\n\n在项目根目录执行 `npm run dev`，打开终端给出的地址。\n'
        for name in ['README.md', 'index.md', '运行说明.md']:
            doc = document_report(Path(name), text, markdown_lines, {})
            self.assertFalse(doc['opening']['required'])
            self.assertEqual(review_errors(doc, None, text), [])

    def test_tutorials_and_numbered_lessons_keep_the_full_opening_gate(self):
        text = '## 操作\n\n运行后观察响应中的活动名称。\n'
        for name, config in [('02. 活动接口.md', {'document_kind': 'reference'}), ('article.md', {}), ('README.md', {'document_kind': 'tutorial'})]:
            doc = document_report(Path(name), text, markdown_lines, config)
            self.assertTrue(doc['opening']['required'])
            self.assertTrue(any('OPG001' in e for e in review_errors(doc, None, text)))

    def test_readme_with_explicit_teaching_goal_is_not_auto_exempt(self):
        text = '本节完成后能够调用活动接口。\n'
        self.assertTrue(document_report(Path('README.md'), text, markdown_lines, {})['opening']['required'])

    def test_reference_mode_does_not_hide_reading_candidates(self):
        text = '## 字段\n\n对照接口字段。\n\n```json\n' + '\n'.join(f'"field{i}": {i},' for i in range(35)) + '\n```'
        doc = document_report(Path('README.md'), text, markdown_lines, {'document_kind': 'reference'})
        self.assertTrue(doc['candidates'])
        self.assertTrue(review_errors(doc, None, text))

    def test_reference_mode_does_not_disable_sql_hard_gates(self):
        with tempfile.TemporaryDirectory() as directory:
            note = Path(directory) / 'README.md'
            note.write_text('## 初始化\n\n执行以下SQL。\n\n```sql\nCREATE TABLE a(id INT);\n```', encoding='utf-8')
            run = subprocess.run([sys.executable, str(ROOT / 'scripts/check_notes.py'), str(note)], capture_output=True, encoding='utf-8')
            self.assertEqual(run.returncode, 1)
            self.assertIn('SQL201', run.stdout)
            self.assertIn('SQL202', run.stdout)
            self.assertIn('SQL203', run.stdout)

    def test_reference_mode_configuration_is_validated(self):
        for kind in [[], {}, True, 'anything']:
            with self.assertRaises(ValueError):
                document_report(Path('README.md'), '启动服务。', markdown_lines, {'document_kind': kind})


if __name__ == '__main__':
    unittest.main()
