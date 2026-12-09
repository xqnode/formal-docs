"""Unit tests for scripts/review_preflight.py and workflows/review_doc.py."""
from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
WORKFLOWS_DIR = SKILL_ROOT / "workflows"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import review_preflight as rp  # noqa: E402


class TestReviewPreflight(unittest.TestCase):
    def test_parse_check_notes_surfaces_high_risk_warnings(self):
        sample = """
>>> [check_notes (草稿级)]

=== D:/demo/lesson.md ===
  文档画像：80 行 | 正文 1200 字 | 代码 20 行 | 视觉压迫：胶囊墙 0 / 砖头段 0 / 长括号 0 / 长句 0 / 无呼吸带 0
  ERROR L10   [禁用词] 出现内部话术
  WARN  L22   [口播词] 出现「来看」
  WARN  L35   [DIAG101] 图解缺少 diagram-type 声明
  WARN  L40   [段落可读性] RD307 单段正文达 290 字
  WARN  L45   [证据边界] EVD103：出现无依据的群体泛化带入
  WARN  L50   [其他提示] 普通建议
  INFO  L60   [参考] 信息项

合计：ERROR 1 / WARN 5 / INFO 1
"""
        parsed = rp.parse_check_notes_output(sample)
        self.assertIn("正文 1200 字", parsed["profile"])
        self.assertEqual(parsed["summary"], {"ERROR": 1, "WARN": 5, "INFO": 1})
        self.assertEqual(len(parsed["errors"]), 1)
        self.assertEqual(parsed["errors"][0]["line"], 10)
        # 口播词, DIAG101, RD307, EVD103 must all be surfaced as high-risk warnings
        self.assertEqual(len(parsed["high_risk_warnings"]), 4)
        self.assertEqual(parsed["other_warnings_count"], 1)
        self.assertEqual(len(parsed["fluency_warnings"]), 3)
        self.assertEqual(parsed["fluency_warnings"][0]["kind"], "口播词")

    def test_extract_bare_images_strips_alt_and_skips_fences_and_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_dir = root / "images"
            img_dir.mkdir()
            (img_dir / "flow.svg").write_text("<svg></svg>", encoding="utf-8")

            doc = root / "note.md"
            doc.write_text(
                "\n".join(
                    [
                        "## 图解",
                        "![不要泄露给盲审的剧透描述](images/flow.svg)",
                        '<img alt="另一段剧透" src="images/missing.png" />',
                        "![外链跳过](https://example.com/a.png)",
                        "```markdown",
                        "![代码块内跳过](images/fake.png)",
                        "```",
                    ]
                ),
                encoding="utf-8",
            )

            imgs = rp.extract_bare_images(doc)
            self.assertEqual(len(imgs), 2)
            self.assertEqual(imgs[0]["raw_path"], "images/flow.svg")
            self.assertTrue(imgs[0]["exists"])
            self.assertEqual(imgs[1]["raw_path"], "images/missing.png")
            self.assertFalse(imgs[1]["exists"])

            serialized = json.dumps(imgs, ensure_ascii=False)
            self.assertNotIn("剧透", serialized)
            self.assertNotIn("alt", serialized)

    def test_scan_companion_source_detects_incremental_tag_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "src"
            src_dir.mkdir()
            (src_dir / "__pycache__").mkdir()
            (src_dir / "__pycache__" / "ignored.py").write_text("# 「新增」\n", encoding="utf-8")

            (src_dir / "app.py").write_text(
                '"""Demo module."""\n\n\ndef add(a: int, b: int) -> int:\n    """Add two numbers."""\n    return a + b  # 「新增」\n',
                encoding="utf-8",
            )
            (src_dir / "ui.vue").write_text(
                "<script setup>\n// 【修改】按钮逻辑\nconst x = 1;\n</script>\n",
                encoding="utf-8",
            )

            res = rp.scan_companion_source(src_dir, SKILL_ROOT)
            self.assertEqual(res["source_files_count"], 2)
            self.assertEqual(res["python_files_count"], 1)
            self.assertEqual(len(res["incremental_tag_leaks"]), 2)
            self.assertIsNotNone(res["code_comments"])
            self.assertIsNotNone(res["code_complexity"])

    def test_run_preflight_cli_json_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = root / "lesson.md"
            doc.write_text(
                "\n".join(
                    [
                        "## 实现订单校验",
                        "",
                        "这一节先看订单校验的输入与输出，再把逻辑写进独立函数。",
                        "",
                        "```python",
                        'def validate_amount(amount: int) -> bool:',
                        '    """校验订单金额必须大于 0。"""',
                        "    return amount > 0  # 「新增」",
                        "```",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            src = root / "src"
            src.mkdir()
            (src / "order.py").write_text(
                'def validate_amount(amount: int) -> bool:\n    """校验订单金额必须大于 0。"""\n    return amount > 0\n',
                encoding="utf-8",
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "review_preflight.py"),
                    str(doc),
                    "--code-dir",
                    str(src),
                    "--json",
                ],
                cwd=str(SKILL_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["code_summary"]["total_blocks"], 1)
            self.assertEqual(payload["code_summary"]["incremental_tag_blocks"], 1)
            self.assertEqual(payload["companion_source"]["incremental_tag_leaks"], [])

    def test_aggregate_review_report_dedup_sort_and_checklist(self):
        preflight = {
            "doc_path": "D:/demo/lesson.md",
            "verify_draft": {
                "exit_code": 0,
                "profile": "画像：正文 800 字",
                "summary": {"ERROR": 0, "WARN": 1, "INFO": 0},
                "errors": [],
                "high_risk_warnings": [
                    {"level": "WARN", "line": 12, "kind": "口播词", "detail": "出现「来看」"}
                ],
            },
            "images": [],
            "companion_source": {"source_files_count": 1, "incremental_tag_leaks": []},
        }
        reviews = {
            "技术与代码硬审": {
                "summary": "发现 1 处边界遗漏",
                "issues": [
                    {
                        "board": "代码相关",
                        "severity": "P0_必改",
                        "file": "D:/demo/lesson.md",
                        "line": 42,
                        "title": "缺少空列表防护",
                        "evidence": "L42 直接取 items[0]",
                        "impact": "空输入触发 IndexError",
                        "suggested_fix": "先判空再索引",
                    },
                    {
                        "board": "文本表达",
                        "severity": "P2_建议",
                        "file": "D:/demo/lesson.md",
                        "line": 15,
                        "title": "术语未就近解释",
                        "evidence": "L15 首次出现幂等",
                        "impact": "新手理解断层",
                        "suggested_fix": "补一句具体效果说明",
                    },
                ],
                "unverified": ["未在本地实跑数据库连接"],
            },
            "闭卷读者与中文顺句盲审": {
                "summary": "整体流畅，1 处重复发现",
                "qa_results": [
                    {
                        "question_id": "Q1",
                        "answer": "返回 400",
                        "evidence_quote": "L45 明确写出金额 <= 0 返回 400",
                        "sufficient_material": True,
                    }
                ],
                "issues": [
                    # Duplicate of P2 issue above (same file, line, title) -> should dedup
                    {
                        "board": "文本表达",
                        "severity": "P2_建议",
                        "file": "D:/demo/lesson.md",
                        "line": 15,
                        "title": "术语未就近解释",
                        "evidence": "重复项",
                        "impact": "重复",
                        "suggested_fix": "重复",
                    }
                ],
                "unverified": [],
            },
        }

        agg = rp.aggregate_review_report(preflight, reviews)
        self.assertEqual(agg["counts"]["blind_review_issues"], 2)
        self.assertEqual(agg["counts"]["p0_issues"], 1)
        self.assertEqual(agg["issues"][0]["severity"], "P0_必改")
        self.assertIn("四大板块独立审查汇总", agg["markdown"])
        self.assertIn("2 分钟主编扫读清单", agg["markdown"])
        self.assertIn("高危 WARN", agg["markdown"])
        self.assertIn("闭卷读者答题核对", agg["markdown"])

    def test_workflow_review_doc_syntax_valid(self):
        wf_path = WORKFLOWS_DIR / "review_doc.py"
        self.assertTrue(wf_path.is_file())
        source = wf_path.read_text(encoding="utf-8")
        # Wrap top-level await script in an async def to verify Python AST syntax
        indented = "\n".join(f"    {line}" for line in source.splitlines())
        wrapped = f"async def _workflow():\n{indented}\n"
        ast.parse(wrapped)
        # Technical & diagram semantic reviews must require source-truth grounding
        self.assertIn("严禁脱源盲审", source)
        self.assertIn("严禁脱源猜图", source)
        self.assertGreaterEqual(source.count("配套源码：{code_dir"), 2)


if __name__ == "__main__":
    unittest.main()
