"""Tests for the path-agnostic Antigravity/CLI burden_hook gate."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.burden_hook import classify_markdown, handle_hook_payload, inspect_markdown_file

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "burden_hook.py"


class BurdenHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state_dir = self.root / "hook-state"

    def tearDown(self):
        self.tmp.cleanup()

    def _giant_json_md(self, heading: str = "## 核对输出") -> str:
        giant = "```json\n{\n" + ",\n".join(f'  "k{i}": {i}' for i in range(48)) + "\n}\n```"
        return f"{heading}\n\n本节核对以下完整输出：\n\n{giant}\n"

    def _clean_md(self, heading: str = "## 核对输出") -> str:
        return (
            f"{heading}\n\n关键字段节选如下（完整输出对照 `data/expected.json`）：\n\n"
            '```json\n{"k0": 0, "k1": 1}\n```\n'
        )

    def test_classify_skips_meta_and_internal_paths_regardless_of_workspace(self):
        for rel in (
            "README.md",
            "AGENTS.md",
            "GEMINI.md",
            "SKILL.md",
            "docs/lessons/03-记录.md",
            "docs/milestones/M2.md",
            ".planning/draft.md",
            "skills/formal-docs/references/reading-burden.md",
        ):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(self._giant_json_md(), encoding="utf-8")
            self.assertEqual(classify_markdown(p, p.read_text(encoding="utf-8")), "skip", rel)

        art_dir = self.root / "artifacts"
        art_file = art_dir / "03-report.md"
        art_file.parent.mkdir(parents=True, exist_ok=True)
        art_file.write_text(self._giant_json_md(), encoding="utf-8")
        self.assertEqual(
            classify_markdown(art_file, art_file.read_text(encoding="utf-8"), artifact_dir=art_dir),
            "skip",
        )

    def test_classify_distinguishes_tutorials_and_arbitrary_technical_docs(self):
        # Arbitrary path with numbered lesson name or tutorial prose -> tutorial
        for rel, body in (
            ("custom/03. 视觉读图.md", "## 目标\n\n简短说明。\n"),
            ("anywhere/chapter-02.md", "## 目标\n\n简短说明。\n"),
            ("random_folder/guide.md", "## 目标\n\n本节介绍核心流程。\n"),
            ("tutorials/quickstart.md", "## 快速开始\n\n直接运行命令。\n"),
        ):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
            self.assertEqual(classify_markdown(p, body), "tutorial", rel)

        # Arbitrary technical spec with H1 and no tutorial signals -> burden_only
        arch = self.root / "specs" / "architecture.md"
        arch.parent.mkdir(parents=True, exist_ok=True)
        arch_text = "# 系统架构\n\n## 模块边界\n\n这里是一段普通架构说明。\n"
        arch.write_text(arch_text, encoding="utf-8")
        self.assertEqual(classify_markdown(arch, arch_text), "burden_only")
        mode, errors = inspect_markdown_file(arch)
        self.assertEqual(mode, "burden_only")
        self.assertEqual(errors, [])

    def test_arbitrary_path_giant_json_blocked_even_without_tutorial_directory(self):
        doc = self.root / "any_dir" / "api_dump.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        giant = "```json\n{\n" + ",\n".join(f'  "k{i}": {i}' for i in range(48)) + "\n}\n```"
        doc.write_text(f"# 接口样例\n\n{giant}\n", encoding="utf-8")
        mode, errors = inspect_markdown_file(doc)
        self.assertEqual(mode, "burden_only")
        self.assertTrue(any("RD202" in msg for _, _, _, msg in errors))
        # H1 should NOT fire in burden_only mode
        self.assertFalse(any("H1" in msg or kind == "H1" for _, _, kind, msg in errors))

    def test_arbitrary_path_details_tag_blocked_by_rd205(self):
        doc = self.root / "any_dir" / "draft.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text("# 草稿\n\n<details>\n<summary>展开</summary>\n\n内容\n\n</details>\n", encoding="utf-8")
        mode, errors = inspect_markdown_file(doc)
        self.assertEqual(mode, "burden_only")
        self.assertTrue(any("RD205" in msg for _, _, _, msg in errors))

    def test_post_tool_use_and_stop_lifecycle_blocks_then_allows_after_fix(self):
        note = self.root / "my_course" / "03-demo.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(self._giant_json_md(), encoding="utf-8")

        conv = "conv-test-001"
        r_post = handle_hook_payload(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv,
                "toolCall": {"name": "write_file", "args": {"Path": str(note)}},
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(r_post, {})

        # Stop #1: must block with decision=continue and mention RD202
        r_stop1 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第03节",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(r_stop1.get("decision"), "continue")
        self.assertIn("RD202", r_stop1.get("reason", ""))

        # Fix the note by keeping only concise JSON excerpt (no <details>)
        note.write_text(self._clean_md(), encoding="utf-8")
        handle_hook_payload(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv,
                "toolCall": {"name": "edit_file", "args": {"Path": str(note)}},
            },
            state_dir=self.state_dir,
        )

        # Stop #2 after fix: passes cleanly
        r_stop2 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第03节",
                "continuationActive": True,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(r_stop2, {})

    def test_stop_respects_max_blocks_and_non_normal_termination(self):
        note = self.root / "03-stuck.md"
        note.write_text(self._giant_json_md(), encoding="utf-8")
        conv = "conv-loop-guard"

        handle_hook_payload(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv,
                "toolCall": {"name": "write_file", "args": {"Path": str(note)}},
            },
            state_dir=self.state_dir,
        )
        # USER_CANCELED should never block
        self.assertEqual(
            handle_hook_payload(
                {
                    "hookEventName": "Stop",
                    "conversationId": conv,
                    "terminationReason": "USER_CANCELED",
                    "lastUserInput": "写第03节",
                },
                state_dir=self.state_dir,
            ),
            {},
        )
        # Normal Stop blocks twice, then releases on the 3rd attempt to prevent infinite loops
        s1 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第03节",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        s2 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第03节",
                "continuationActive": True,
            },
            state_dir=self.state_dir,
        )
        s3 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第03节",
                "continuationActive": True,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(s1.get("decision"), "continue")
        self.assertEqual(s2.get("decision"), "continue")
        self.assertEqual(s3, {})

    def test_cli_check_files_and_stdin_hook_subprocess(self):
        bad = self.root / "任意目录" / "03-笔记.md"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text(self._giant_json_md(), encoding="utf-8")

        cli_bad = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--check-files", str(bad)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(cli_bad.returncode, 1, cli_bad.stdout)
        self.assertIn("RD202", cli_bad.stdout)

        # Subprocess stdin/stdout hook protocol check
        env = {"FORMAL_DOCS_HOOK_STATE_DIR": str(self.state_dir)}
        p1 = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            input=json.dumps({
                "hookEventName": "PostToolUse",
                "conversationId": "subproc-1",
                "toolCall": {"name": "write_file", "args": {"Path": str(bad)}},
            }),
            capture_output=True, text=True, encoding="utf-8", env={**dict(__import__("os").environ), **env},
        )
        self.assertEqual(p1.returncode, 0, p1.stderr)
        self.assertEqual(json.loads(p1.stdout), {})

        p2 = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            input=json.dumps({
                "hookEventName": "Stop",
                "conversationId": "subproc-1",
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "测试",
                "continuationActive": False,
            }),
            capture_output=True, text=True, encoding="utf-8", env={**dict(__import__("os").environ), **env},
        )
        self.assertEqual(p2.returncode, 0, p2.stderr)
        verdict = json.loads(p2.stdout)
        self.assertEqual(verdict.get("decision"), "continue")
        self.assertIn("RD202", verdict.get("reason", ""))


if __name__ == "__main__":
    unittest.main()
