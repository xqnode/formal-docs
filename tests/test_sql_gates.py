import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_notes import markdown_lines
from scripts.sql_gates import check_sql_practices


OPTIONS = " DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='活动信息表';"
GOOD = "CREATE TABLE activity (id BIGINT PRIMARY KEY COMMENT '活动编号', name VARCHAR(100) COMMENT '活动名称')" + OPTIONS


class SqlGateTests(unittest.TestCase):
    def check(self, code, prefix='', language='sql'):
        return check_sql_practices((prefix + '```' + language + '\n' + code + '\n```').splitlines(), markdown_lines)

    def rules(self, code, **kwargs):
        return [r[2] for r in self.check(code, **kwargs) if r[0] == 'ERROR']

    def test_complete_metadata_passes(self):
        self.assertEqual(self.check(GOOD), [])

    def test_database_needs_both_options_but_no_table_comment(self):
        self.assertEqual(self.check('CREATE DATABASE activity_agent CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;'), [])
        self.assertEqual(self.rules('CREATE DATABASE activity_agent CHARACTER SET utf8mb4;'), ['SQL203'])
        self.assertEqual(self.rules('CREATE SCHEMA activity_agent;'), ['SQL203'])

    def test_missing_table_comment(self):
        self.assertEqual(self.rules(GOOD.replace(" COMMENT='活动信息表'", '')), ['SQL201'])

    def test_each_column_including_numeric_and_time_requires_comment(self):
        code = 'CREATE TABLE a (id BIGINT, name VARCHAR(100), start_time DATETIME)' + OPTIONS
        self.assertEqual(self.rules(code), ['SQL202', 'SQL202', 'SQL202'])

    def test_empty_and_english_comments_fail(self):
        for value in ['', 'activity', '1234']:
            self.assertIn('SQL201', self.rules(GOOD.replace('活动信息表', value)))
            self.assertIn('SQL202', self.rules(GOOD.replace('活动编号', value)))

    def test_source_comments_do_not_count(self):
        code = "-- 活动表\nCREATE TABLE a (id BIGINT /* 活动编号 */) CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;"
        self.assertCountEqual(self.rules(code), ['SQL201', 'SQL202'])

    def test_defaults_and_index_comments_do_not_substitute_for_column_or_table(self):
        code = "CREATE TABLE a (name VARCHAR(100) DEFAULT 'COMMENT 中文字段', INDEX idx (name) COMMENT '索引说明') CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;"
        self.assertCountEqual(self.rules(code), ['SQL201', 'SQL202'])

    def test_constraints_indexes_and_nested_commas_are_not_columns(self):
        code = "CREATE TABLE a (id BIGINT COMMENT '编号', amount DECIMAL(10,2) COMMENT '金额', state ENUM('a,b','c') COMMENT '状态', PRIMARY KEY(id), UNIQUE KEY idx (amount,state), CONSTRAINT ck CHECK(amount > 0))" + OPTIONS
        self.assertEqual(self.check(code), [])

    def test_quoted_reserved_column_still_needs_comment(self):
        self.assertEqual(self.rules('CREATE TABLE a (`key` INT)' + OPTIONS), ['SQL202'])

    def test_missing_charset_collation_and_conflicting_column_setting_fail(self):
        for source in [GOOD.replace('DEFAULT CHARSET=utf8mb4 ', ''), GOOD.replace('COLLATE=utf8mb4_unicode_ci ', ''), GOOD.replace('utf8mb4_unicode_ci', 'utf8mb4_general_ci'), GOOD.replace('CHARSET=utf8mb4', 'CHARSET=utf8'), GOOD.replace('utf8mb4_unicode_ci', 'unicode_ci'), GOOD.replace("VARCHAR(100) COMMENT", "VARCHAR(100) CHARACTER SET latin1 COMMENT")]:
            with self.subTest(source=source):
                self.assertIn('SQL203', self.rules(source))

    def test_case_spacing_equals_and_quoted_values(self):
        code = "create temporary table if not exists `db`.`a` (`id` bigint comment '活动编号') character set = 'UTF8MB4' collate = 'UTF8MB4_UNICODE_CI' comment = '活动表';"
        self.assertEqual(self.check(code), [])

    def test_column_charset_alone_cannot_fall_back_to_another_default_collation(self):
        code = GOOD.replace("VARCHAR(100) COMMENT", "VARCHAR(100) CHARACTER SET utf8mb4 COMMENT")
        self.assertEqual(self.rules(code), ['SQL203'])
        self.assertEqual(self.check(code.replace('CHARACTER SET utf8mb4 COMMENT', 'CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci COMMENT')), [])

    def test_column_unicode_collation_alone_is_valid(self):
        self.assertEqual(self.check(GOOD.replace('VARCHAR(100) COMMENT', 'VARCHAR(100) COLLATE utf8mb4_unicode_ci COMMENT')), [])

    def test_dml_does_not_require_ddl_metadata(self):
        self.assertEqual(self.check("INSERT INTO activity(id) VALUES(1); SELECT * FROM activity; UPDATE activity SET name='中文'; DELETE FROM activity WHERE id=1;"), [])

    def test_multiple_statements_checked_individually(self):
        hits = self.rules(GOOD + '\nCREATE TABLE missing(id BIGINT);')
        self.assertCountEqual(hits, ['SQL201', 'SQL202', 'SQL203'])

    def test_string_punctuation_and_escaped_quotes_do_not_split_statements(self):
        code = "CREATE TABLE a (name VARCHAR(100) DEFAULT 'a,b;--x' COMMENT '用户''名称', note TEXT COMMENT '说明，含\\\'引号')" + OPTIONS
        self.assertEqual(self.check(code), [])

    def test_commented_out_ddl_is_not_checked(self):
        self.assertEqual(self.check('-- CREATE TABLE a(id INT);\n# CREATE TABLE b(id INT);\n/* CREATE TABLE c(id INT); */\n' + GOOD), [])

    def test_alter_new_or_redefined_column_requires_chinese_comment(self):
        for clause in ['ADD COLUMN capacity INT', 'MODIFY name VARCHAR(100)', 'CHANGE old_name new_name VARCHAR(100)']:
            with self.subTest(clause=clause):
                self.assertEqual(self.rules('ALTER TABLE activity ' + clause + ';'), ['SQL202'])
                self.assertEqual(self.check('ALTER TABLE activity ' + clause + " COMMENT '业务字段说明';"), [])

    def test_alter_multiple_columns_and_add_group(self):
        self.assertEqual(self.rules("ALTER TABLE a ADD (x INT COMMENT '横坐标', y INT), MODIFY z INT COMMENT '纵向值';"), ['SQL202'])

    def test_alter_indexes_drop_and_rename_need_no_repeated_table_options(self):
        self.assertEqual(self.check('ALTER TABLE a ADD INDEX idx(id), ADD CONSTRAINT uk UNIQUE(name), DROP COLUMN unused, RENAME COLUMN old_name TO new_name;'), [])

    def test_alter_table_comment_and_character_conversion(self):
        self.assertEqual(self.check("ALTER TABLE a COMMENT='活动表'; ALTER TABLE a CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"), [])
        self.assertEqual(self.rules("ALTER TABLE a COMMENT='activity';"), ['SQL201'])
        self.assertEqual(self.rules('ALTER TABLE a DEFAULT CHARSET=latin1;'), ['SQL203'])

    def test_indirect_and_unclosed_definitions_require_manual_review(self):
        for sql in ['CREATE TABLE a LIKE b;', 'CREATE TABLE a AS SELECT * FROM b;', 'CREATE TABLE a(id INT']:
            self.assertEqual([(r[0], r[2]) for r in self.check(sql)], [('WARN', 'SQL204')])

    def test_line_numbers_point_to_bad_column(self):
        hits = self.check("CREATE TABLE a (\n id BIGINT COMMENT '编号',\n name VARCHAR(10)\n)" + OPTIONS)
        self.assertEqual([(r[1], r[2]) for r in hits], [(4, 'SQL202')])

    def test_other_fences_and_explicit_other_dialect(self):
        bad = 'CREATE TABLE a(id INT);'
        for language in ['text', 'sqlite']:
            self.assertEqual(self.check(bad, language=language), [])
        marker = '<!-- formal-docs: sql-dialect="sqlite" reason="本例使用既定SQLite数据库，另外核对中文注释" -->\n'
        self.assertEqual(self.check(bad, marker), [])
        self.assertTrue(self.rules(bad, prefix=marker, language='mysql'))

    def test_dialect_marker_does_not_leak(self):
        marker = '<!-- formal-docs: sql-dialect="sqlite" reason="本例使用既定SQLite数据库，另外核对中文注释" -->\n'
        block = '```sql\nCREATE TABLE a(id INT);\n```\n'
        self.assertEqual(len(check_sql_practices((marker + block + block).splitlines(), markdown_lines)), 3)

    def test_postgresql_complete_comments_pass_without_mysql_charset(self):
        pg = """
        CREATE TABLE IF NOT EXISTS public.inquiries (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            "order" INTEGER NOT NULL,
            status VARCHAR(32) NOT NULL,
            CONSTRAINT uq_inquiries_order UNIQUE ("order")
        );
        COMMENT ON TABLE inquiries IS '询价主表';
        COMMENT ON COLUMN inquiries.id IS '主键';
        COMMENT ON COLUMN public.inquiries."order" IS '排序号';
        COMMENT ON COLUMN inquiries.status IS '当前状态';
        """
        for language in ['postgresql', 'postgres', 'pgsql']:
            with self.subTest(language=language):
                self.assertEqual(self.check(pg, language=language), [])
        marker = '<!-- formal-docs: sql-dialect="postgresql" reason="PG语法示例" -->\n'
        self.assertEqual(self.check(pg, prefix=marker, language='sql'), [])

    def test_postgresql_missing_or_non_chinese_comments_emit_sql201_sql202_only(self):
        bad = """
        CREATE TABLE inquiries (
            id BIGINT PRIMARY KEY,
            status VARCHAR(32) NOT NULL
        );
        COMMENT ON TABLE inquiries IS '询价主表';
        """
        self.assertEqual(self.rules(bad, language='postgresql'), ['SQL202', 'SQL202'])
        no_comments = 'CREATE TABLE a (id INT);'
        self.assertCountEqual(self.rules(no_comments, language='postgresql'), ['SQL201', 'SQL202'])
        self.assertNotIn('SQL203', self.rules(no_comments, language='postgresql'))
        marker = '<!-- formal-docs: sql-dialect="postgresql" reason="PG语法示例" -->\n'
        self.assertCountEqual(self.rules(no_comments, prefix=marker, language='sql'), ['SQL201', 'SQL202'])
        english = "CREATE TABLE a (id INT); COMMENT ON TABLE a IS 'table'; COMMENT ON COLUMN a.id IS 'id';"
        self.assertCountEqual(self.rules(english, language='postgresql'), ['SQL201', 'SQL202'])
        standalone_bad = "COMMENT ON TABLE a IS NULL; COMMENT ON COLUMN a.id IS 'english';"
        self.assertCountEqual(self.rules(standalone_bad, language='postgresql'), ['SQL201', 'SQL202'])

    def test_postgresql_alter_add_column_and_indirect_ddl(self):
        self.assertEqual(
            self.rules('ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(255);', language='postgresql'),
            ['SQL202'],
        )
        ok_alter = (
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(255), ADD CONSTRAINT uq UNIQUE (avatar_url);\n"
            "COMMENT ON COLUMN users.avatar_url IS '头像地址';"
        )
        self.assertEqual(self.check(ok_alter, language='postgresql'), [])
        self.assertEqual(
            self.check('ALTER TABLE users DROP COLUMN old_col, RENAME COLUMN a TO b;', language='postgresql'),
            [],
        )
        for sql in ['CREATE TABLE a AS SELECT 1;', 'CREATE TABLE a (LIKE b);', 'CREATE TABLE a (id INT']:
            with self.subTest(sql=sql):
                hits = self.check(sql, language='postgresql')
                self.assertTrue(any(h[0] == 'WARN' and h[2] == 'SQL204' for h in hits))

    def test_postgresql_exemption_and_dml(self):
        marker = '<!-- formal-docs: sql-gate-ignore rules="SQL201,SQL202" reason="展示历史无注释表结构" -->\n'
        hits = self.check('CREATE TABLE a (id INT);', prefix=marker, language='postgresql')
        self.assertCountEqual([(h[0], h[2]) for h in hits], [('INFO', 'SQL201'), ('INFO', 'SQL202')])
        self.assertEqual(
            self.check('CREATE INDEX ix_a ON a(id); SELECT * FROM a; DROP INDEX IF EXISTS ix_a;', language='postgresql'),
            [],
        )

    def test_exemption_is_specific_and_does_not_leak(self):
        marker = '<!-- formal-docs: sql-gate-ignore rules="SQL201" reason="此块演示旧表缺少注释，下一块会补齐完整定义" -->\n'
        hits = self.check('CREATE TABLE a(id INT);', marker)
        self.assertEqual([r[2] for r in hits if r[0] == 'INFO'], ['SQL201'])
        self.assertCountEqual([r[2] for r in hits if r[0] == 'ERROR'], ['SQL202', 'SQL203'])

    def test_invalid_or_separated_marker_does_not_exempt(self):
        for rule, reason, between in [('SQL201', '', ''), ('SQL999', '此块展示原始缺失中文注释的旧表结构', ''), ('SQL201', '此块展示原始缺失中文注释的旧表结构', '正文\n')]:
            prefix = f'<!-- formal-docs: sql-gate-ignore rules="{rule}" reason="{reason}" -->\n' + between
            self.assertIn('SQL201', self.rules('CREATE TABLE a(id INT);', prefix=prefix))

    def test_nested_markdown_and_unclosed_fences_still_checked(self):
        for note in ['> ```sql\n> CREATE TABLE a(id INT);\n> ```', '- SQL\n\n  ~~~sql\n  CREATE TABLE a(id INT);\n  ~~~', '```sql\nCREATE TABLE a(id INT);']:
            self.assertTrue(any(r[2] == 'SQL201' for r in check_sql_practices(note.splitlines(), markdown_lines)))

    def test_cli_gate_is_enabled_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            note = Path(directory) / 'note.md'
            note.write_text('```sql\nCREATE TABLE a(id INT);\n```', encoding='utf-8')
            (Path(directory) / '.formal-docs.json').write_text('{"disable_sql_gates":true}', encoding='utf-8')
            run = subprocess.run([sys.executable, str(ROOT / 'scripts/check_notes.py'), str(note), '--scan-only'], capture_output=True, encoding='utf-8')
            self.assertEqual(run.returncode, 1)
            self.assertIn('SQL201', run.stdout)
            self.assertIn('SQL202', run.stdout)
            self.assertIn('SQL203', run.stdout)


if __name__ == '__main__':
    unittest.main()
