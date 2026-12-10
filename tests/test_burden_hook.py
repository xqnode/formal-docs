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
            "skills/formal-docs/references/gates-reference.md",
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

    def test_stop_releases_at_max_blocks_when_host_reinjects_last_user_input(self):
        for cont_flag in (True, False):
            with self.subTest(continuationActive=cont_flag):
                note1 = self.root / f"03-a-{cont_flag}.md"
                note2 = self.root / f"04-b-{cont_flag}.md"
                note1.write_text(self._giant_json_md(), encoding="utf-8")
                note2.write_text(self._giant_json_md(), encoding="utf-8")
                conv = f"conv-reinject-{cont_flag}"
                for p in (note1, note2):
                    handle_hook_payload(
                        {
                            "hookEventName": "PostToolUse",
                            "conversationId": conv,
                            "toolCall": {"name": "write_file", "args": {"Path": str(p)}},
                        },
                        state_dir=self.state_dir,
                    )

                s1 = handle_hook_payload(
                    {
                        "hookEventName": "Stop",
                        "conversationId": conv,
                        "terminationReason": "NO_TOOL_CALL",
                        "lastUserInput": "写第03节和第04节",
                        "continuationActive": False,
                    },
                    state_dir=self.state_dir,
                )
                self.assertEqual(s1.get("decision"), "continue")
                self.assertIn("本轮第 1/2 次", s1.get("reason", ""))

                # Partial fix: note1 becomes clean, note2 shifts line numbers via extra blank line.
                note1.write_text(self._clean_md(), encoding="utf-8")
                note2.write_text("\n" + self._giant_json_md(), encoding="utf-8")
                for p in (note1, note2):
                    handle_hook_payload(
                        {
                            "hookEventName": "PostToolUse",
                            "conversationId": conv,
                            "toolCall": {"name": "edit_file", "args": {"Path": str(p)}},
                        },
                        state_dir=self.state_dir,
                    )

                s2 = handle_hook_payload(
                    {
                        "hookEventName": "Stop",
                        "conversationId": conv,
                        "terminationReason": "NO_TOOL_CALL",
                        "lastUserInput": f"Stop hook blocked termination: {s1['reason']}",
                        "continuationActive": cont_flag,
                    },
                    state_dir=self.state_dir,
                )
                self.assertEqual(s2.get("decision"), "continue")
                self.assertIn("本轮第 2/2 次", s2.get("reason", ""))

                s3 = handle_hook_payload(
                    {
                        "hookEventName": "Stop",
                        "conversationId": conv,
                        "terminationReason": "NO_TOOL_CALL",
                        "lastUserInput": f"Stop hook blocked termination: {s2['reason']}",
                        "continuationActive": cont_flag,
                    },
                    state_dir=self.state_dir,
                )
                self.assertEqual(s3, {})

    def test_stop_cross_turn_isolation_legacy_state_and_emergency_fuse(self):
        bad = self.root / "03-cross-turn.md"
        bad.write_text(self._giant_json_md(), encoding="utf-8")
        conv = "conv-cross-turn"

        handle_hook_payload(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv,
                "toolCall": {"name": "write_file", "args": {"Path": str(bad)}},
            },
            state_dir=self.state_dir,
        )
        # Turn 1 Stop #1 blocks, then user cancels during continuation.
        b1 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第03节",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(b1.get("decision"), "continue")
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

        # Turn 2: pure Q&A without touching files must NOT be blocked by canceled Turn 1's touched file.
        self.assertEqual(
            handle_hook_payload(
                {
                    "hookEventName": "Stop",
                    "conversationId": conv,
                    "terminationReason": "NO_TOOL_CALL",
                    "lastUserInput": "解释一下刚才报错",
                    "continuationActive": False,
                    "executionNum": 3,
                },
                state_dir=self.state_dir,
            ),
            {},
        )

        # Turn 3: touch failing file with executionNum > 0 must still block cleanly (not treat executionNum as continuation).
        handle_hook_payload(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv,
                "toolCall": {"name": "edit_file", "args": {"Path": str(bad)}},
            },
            state_dir=self.state_dir,
        )
        t3_s1 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "重改第03节",
                "continuationActive": False,
                "executionNum": 5,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(t3_s1.get("decision"), "continue")
        self.assertIn("本轮第 1/2 次", t3_s1.get("reason", ""))

        # Emergency fuse: even if host changes lastUserInput to unrecognized wrappers with continuationActive=False
        # and error line-counts fluctuate (48 vs 49 lines), consecutive failing rule sets still trip the fuse.
        bad.write_text(
            "## 核对输出\n\n本节核对：\n\n```json\n{\n" + ",\n".join(f'  "k{i}": {i}' for i in range(49)) + "\n}\n```\n",
            encoding="utf-8",
        )
        t3_s2 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "unrecognized wrapper #1",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(t3_s2.get("decision"), "continue")
        t3_s3 = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "unrecognized wrapper #2",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(t3_s3, {})

        # Legacy 3-field state file with empty last_reason:
        # (a) New user turn resets blocks to 1/2.
        from scripts.burden_hook import _state_file
        legacy_conv = "conv-legacy-format"
        sfile = _state_file(legacy_conv, self.state_dir)
        sfile.parent.mkdir(parents=True, exist_ok=True)
        sfile.write_text(
            json.dumps({"touched": [str(bad)], "turn_key": "oldkey", "blocks": 2}),
            encoding="utf-8",
        )
        legacy_stop = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": legacy_conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "全新问题",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(legacy_stop.get("decision"), "continue")
        self.assertIn("本轮第 1/2 次", legacy_stop.get("reason", ""))

        # (b) Legacy 3-field state already at blocks=2 receiving standard Stop hook reinjection releases immediately.
        legacy_reinject_conv = "conv-legacy-reinject"
        sfile2 = _state_file(legacy_reinject_conv, self.state_dir)
        sfile2.write_text(
            json.dumps({"touched": [str(bad)], "turn_key": "oldkey", "blocks": 2}),
            encoding="utf-8",
        )
        self.assertEqual(
            handle_hook_payload(
                {
                    "hookEventName": "Stop",
                    "conversationId": legacy_reinject_conv,
                    "terminationReason": "NO_TOOL_CALL",
                    "lastUserInput": "Stop hook blocked termination: formal-docs 全局防劝退与文档闸门拦截（本轮第 2/2 次）：",
                    "continuationActive": False,
                },
                state_dir=self.state_dir,
            ),
            {},
        )

    def test_classify_distinguishes_internal_specs_from_real_tutorials(self):
        internal_cases = (
            (
                "docs/基础教程写作规范.md",
                "# 基础教程写作规范\n\n> 文档版本：v1.1\n> 状态：定稿\n\n## 2.1 开头\n\n"
                "固定句式：「本节结束时，你能……」；上一节交代进度。\n\n## 2.5 常见错误\n\n## 2.6 小结\n",
            ),
            (
                "docs/站点功能/学习/学习体验改进.md",
                "# 学习体验改进\n\n适用范围：基础教程。\n\n提供下一节入口。\n\n## 数据与接口\n\n接口说明。\n",
            ),
            (
                "docs/站点功能/学习/学习成就体系.md",
                "# 学习成就体系\n\n## 多类型徽章\n\n本节覆盖前文同名规则。\n",
            ),
            (
                "docs/setext-design.md",
                "系统架构说明\n============\n\n## 模块\n\n本节列出参数。\n",
            ),
            (
                "docs/meta-quote-only.md",
                "标题正文\n\n> 状态：草案\n\n## 2.1 开头\n\n本节结束时，你能理解流程。\n\n## 小结\n\n要点。\n",
            ),
            (
                "notes/archive/old-plan.md",
                "# 旧方案归档\n\n## 记录\n\n本节保留旧记录。\n",
            ),
            (
                "plans/01-migration.md",
                "# 迁移计划\n\n## 步骤\n\n先备份。\n",
            ),
            (
                "docs/公众号/images/cover/prompts/01-cover.md",
                "# 封面提示词\n\n## 生成要求\n\n学习目标插画。\n",
            ),
            (
                "src/db/content/demo/images/tables/17-工程边界.md",
                "## 边界\n\n本节对比边界。\n",
            ),
        )
        for rel, body in internal_cases:
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
            self.assertEqual(classify_markdown(p, body), "burden_only", rel)
            mode, errors = inspect_markdown_file(p)
            self.assertEqual(mode, "burden_only", rel)
            self.assertEqual(errors, [], rel)

        # Real numbered lessons & tutorial directories keep full tutorial checks even with design/prompt names.
        for rel, body in (
            ("custom/03-数据库设计.md", "## 目标\n\n简短说明。\n"),
            ("tutorials/prompt-design.md", "## 写法\n\n简短说明。\n"),
            ("tutorials/intro.md", "## 学习目标\n\n本节要做什么。\n\n## 小结\n\n要点。\n"),
            ("drafts/new-lesson.md", "# 第一课\n\n## 学习目标\n\n本节要做什么。\n\n## 小结\n\n要点。\n"),
        ):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
            self.assertEqual(classify_markdown(p, body), "tutorial", rel)
            if rel == "tutorials/intro.md":
                self.assertEqual(classify_markdown(p, body, {"document_kind": "reference"}), "tutorial", rel)

        # document_kind="reference" inside specs/ still skips cleanly.
        spec_ref = self.root / "specs" / "api-ref.md"
        spec_ref.parent.mkdir(parents=True, exist_ok=True)
        spec_ref_text = "# API 参考\n\n## 端点\n\n本节列出参数。\n"
        spec_ref.write_text(spec_ref_text, encoding="utf-8")
        self.assertEqual(classify_markdown(spec_ref, spec_ref_text, {"document_kind": "reference"}), "skip")

    def test_hook_invalid_allow_details_blocks_tutorial_instead_of_crashing(self):
        bad_cfg = self.root / "bad_cfg" / ".formal-docs.json"
        bad_cfg.parent.mkdir(parents=True, exist_ok=True)
        bad_cfg.write_text(json.dumps({"allow_details": {}}), encoding="utf-8")
        tut = bad_cfg.parent / "01.md"
        tut.write_text("## 目标\n\n简短说明。\n", encoding="utf-8")
        conv = "conv-invalid-cfg"
        handle_hook_payload(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv,
                "toolCall": {"name": "write_file", "args": {"Path": str(tut)}},
            },
            state_dir=self.state_dir,
        )
        res = handle_hook_payload(
            {
                "hookEventName": "Stop",
                "conversationId": conv,
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "写第01节",
                "continuationActive": False,
            },
            state_dir=self.state_dir,
        )
        self.assertEqual(res.get("decision"), "continue")
        self.assertIn("allow_details", res.get("reason", ""))

    def test_hook_allows_os_tabs_and_scoped_allow_details_while_blocking_code_walls(self):
        cfg_file = self.root / ".formal-docs.json"
        cfg_file.write_text(
            json.dumps({
                "allow_details": [
                    {
                        "paths": ["data/foundations/python/lessons/*.md"],
                        "sections": ["^常见错误$"],
                        "max_code_lines": 1,
                    },
                ],
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        lesson = self.root / "data" / "foundations" / "python" / "lessons" / "02.md"
        lesson.parent.mkdir(parents=True, exist_ok=True)
        lesson.write_text(
            "## 创建学习目录\n\n"
            "<details>\n<summary>Windows（PowerShell）</summary>\n\n```powershell\ncd ~\n```\n\n</details>\n\n"
            "<details>\n<summary>macOS / Linux</summary>\n\n```bash\ncd ~\n```\n\n</details>\n\n"
            "## 常见错误\n\n"
            "<details>\n<summary>提示找不到文件</summary>\n\n先保存再运行。\n\n</details>\n",
            encoding="utf-8",
        )
        mode, errors = inspect_markdown_file(lesson)
        self.assertEqual(mode, "tutorial")
        self.assertEqual(errors, [])

        # Another lesson directory without allow_details still blocks code walls inside <details>.
        react_note = self.root / "src" / "db" / "content" / "react-intro" / "09.md"
        react_note.parent.mkdir(parents=True, exist_ok=True)
        react_note.write_text(
            "## 常见错误\n\n"
            "<details>\n<summary>展开核对完整 src/App.jsx</summary>\n\n"
            "```jsx\n" + "\n".join(f"const line{i} = {i}" for i in range(20)) + "\n```\n\n</details>\n",
            encoding="utf-8",
        )
        _, react_errors = inspect_markdown_file(react_note)
        self.assertTrue(any("RD205" in msg for _, _, _, msg in react_errors))


if __name__ == "__main__":
    unittest.main()
