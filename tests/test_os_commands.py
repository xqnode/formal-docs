import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from scripts.check_notes import check_file, load_rules


class OsCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.note = Path(self.temp.name) / "note.md"

    def check(self, text):
        self.note.write_text(text, encoding="utf-8")
        return [item for item in check_file(self.note, {}, None, load_rules()) if item.kind == "跨平台命令"]

    def test_cross_platform_commands_pass(self):
        doc = (
            "## 1. 启动与生成请求体\n"
            "```bash\n"
            "uv run --locked python -c \"import pathlib, tempfile; print(tempfile.gettempdir())\"\n"
            "```\n"
        )
        self.assertEqual(self.check(doc), [])

    def test_os_specific_commands_warn_at_exact_lines(self):
        doc = (
            "## 1. 发布规则\n"
            "```powershell\n"
            "python -c \"print(1)\" | Set-Clipboard\n"
            "Invoke-RestMethod http://127.0.0.1:8010/api/health\n"
            "```\n"
            "```bash\n"
            "cat payload.json | pbcopy\n"
            "```\n"
        )
        hits = self.check(doc)
        self.assertEqual([(item.level, item.line) for item in hits], [("WARN", 3), ("WARN", 4), ("WARN", 7)])
        self.assertTrue(all("CMD202" in item.detail for item in hits))

    def test_prose_non_shell_comments_and_troubleshooting_exempt(self):
        doc = (
            "## 1. 说明\n"
            "正文中提及 `Set-Clipboard`、`pbcopy`、`xclip` 不应误报。\n"
            "```python\n"
            "# Python 代码里讨论 Set-Clipboard 或 Get-Content\n"
            "name = 'Invoke-RestMethod'\n"
            "```\n"
            "```bash\n"
            "# 注释中提到 Set-Clipboard 不报警\n"
            "uv run --locked python -m unittest -v\n"
            "```\n"
            "```cmd\n"
            "REM 注释里的 Set-Clipboard 不报警\n"
            ":: 双冒号注释里的 Get-Content 不报警\n"
            "```\n"
            "## 常见问题排错\n"
            "```powershell\n"
            "Get-Content .env | Set-Clipboard\n"
            "```\n"
            "## 2. 回到主线\n"
            "```powershell\n"
            "Get-Content .env\n"
            "```\n"
        )
        hits = self.check(doc)
        self.assertEqual([item.line for item in hits], [21])

    def test_word_boundaries_avoid_partial_identifiers(self):
        doc = (
            "```bash\n"
            "my-pbcopy-tool --flag\n"
            "echo xclipper\n"
            "```\n"
        )
        self.assertEqual(self.check(doc), [])

    def test_cli_draft_mode_does_not_fail_on_warn(self):
        self.note.write_text("## 1. 测试\n```powershell\npython -c \"print(1)\" | Set-Clipboard\n```\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts/check_notes.py"), str(self.note), "--draft"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("CMD202", result.stdout)


if __name__ == "__main__":
    unittest.main()
