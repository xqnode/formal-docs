import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import check_file, load_rules


MARKER = '<!-- formal-docs: npm-cmd-troubleshooting reason="执行 npm 时提示 npm.ps1 无法加载，仅在此错误发生时使用" -->'


class NpmCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.note = Path(self.temp.name) / 'note.md'

    def check(self, text, cfg=None):
        self.note.write_text(text, encoding='utf-8')
        return [item for item in check_file(self.note, cfg or {}, None, load_rules())
                if item.kind == 'npm命令闸门']

    def errors(self, text, cfg=None):
        return [item for item in self.check(text, cfg) if item.level == 'ERROR']

    def test_standard_npm_is_allowed(self):
        self.assertEqual(self.errors('执行 `npm install`。\n```powershell\nnpm run dev\n```\n'), [])

    def test_mainline_inline_and_fenced_commands_fail_at_exact_lines(self):
        hits = self.errors('执行 `npm.cmd install`。\n```powershell\nnpm.cmd run dev\n```\n')
        self.assertEqual([item.line for item in hits], [1, 3])
        self.assertTrue(all('CMD201' in item.detail for item in hits))

    def test_languages_indentation_containers_and_case_do_not_bypass(self):
        for text in ('```text\nnpm.cmd install\n```',
                     '```\nNPM.CMD install\n```',
                     '    npm.cmd install',
                     '> npm.cmd install',
                     '- `npm.cmd install`',
                     '~~~sh\n& "C:/Node/npm.cmd" install\n~~~'):
            with self.subTest(text=text):
                self.assertTrue(self.errors(text))

    def test_word_boundaries_avoid_other_filenames(self):
        self.assertEqual(self.errors('npm.cmd.bak、my-npm.cmd、npm.cmdlet 均为其他名称。'), [])

    def test_troubleshooting_heading_alone_does_not_exempt(self):
        self.assertTrue(self.errors('## 常见问题\n```powershell\nnpm.cmd install\n```'))

    def test_marker_alone_does_not_exempt_mainline(self):
        self.assertTrue(self.errors('## 安装依赖\n' + MARKER + '\n```powershell\nnpm.cmd install\n```'))

    def test_explicit_troubleshooting_exception_is_one_block_and_reports_reason(self):
        hits = self.check('## npm 执行失败时排错\n' + MARKER +
                          '\n\n```powershell\nnpm.cmd install\nnpm.cmd run dev\n```\n'
                          '\n```powershell\nnpm.cmd run build\n```')
        self.assertEqual([item.level for item in hits], ['INFO', 'ERROR'])
        self.assertIn('npm.ps1', hits[0].detail)
        self.assertEqual(hits[1].line, 10)

    def test_intervening_prose_or_comment_cancels_marker(self):
        for between in ('这是一段其他正文。', '<!-- 另一个注释 -->'):
            self.assertTrue(self.errors('## 排错\n' + MARKER + '\n' + between +
                                        '\n```powershell\nnpm.cmd install\n```'))

    def test_empty_reason_is_not_an_exception(self):
        for reason in ('', '   '):
            self.assertTrue(self.errors('## 排错\n<!-- formal-docs: npm-cmd-troubleshooting reason="' +
                                        reason + '" -->\n```powershell\nnpm.cmd install\n```'))

    def test_leaving_troubleshooting_section_ends_exception_eligibility(self):
        self.assertTrue(self.errors('## 排错\n### 脚本问题\n普通说明。\n## 创建工程\n' +
                                    MARKER + '\n```powershell\nnpm.cmd install\n```'))

    def test_nested_subsection_remains_in_troubleshooting(self):
        self.assertFalse(self.errors('## 排错\n### npm 执行失败\n' + MARKER +
                                     '\n```powershell\nnpm.cmd install\n```'))

    def test_marker_in_fenced_example_cannot_exempt(self):
        self.assertTrue(self.errors('## 排错\n```text\n' + MARKER + '\n```\n'
                                    '```powershell\nnpm.cmd install\n```'))

    def test_inline_troubleshooting_command_still_requires_a_fenced_exception(self):
        self.assertTrue(self.errors('## 排错\n' + MARKER + '\n使用 `npm.cmd install`。'))

    def test_html_comments_are_hidden_but_visible_suffix_is_checked(self):
        self.assertEqual(self.errors('<!-- npm.cmd install\n npm.cmd run dev -->\n'), [])
        self.assertEqual(len(self.errors('<!-- 说明 --> 使用 `npm.cmd install`。')), 1)

    def test_project_prose_allowlist_cannot_disable_gate(self):
        self.assertTrue(self.errors('执行 `npm.cmd install`。', {'allow_line_patterns': ['.*']}))

    def test_cli_scan_mode_still_returns_nonzero(self):
        self.note.write_text('```powershell\nnpm.cmd install\n```\n', encoding='utf-8')
        result = subprocess.run([sys.executable, str(SKILL_ROOT / 'scripts/check_notes.py'),
                                 str(self.note), '--scan-only'], capture_output=True, text=True,
                                encoding='utf-8', errors='replace')
        self.assertEqual(result.returncode, 1)
        self.assertIn('CMD201', result.stdout)


if __name__ == '__main__':
    unittest.main()
