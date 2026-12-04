"""Tests for lesson_gate.py: fingerprint, assets-manifest mapping, typo tolerance,
causal diff guard, identifier coverage, and strict question allowlist isolation."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_notes  # noqa: E402
import lesson_gate  # noqa: E402


class LessonGateTest(unittest.TestCase):
    def test_fingerprint_normalizes_transcoded_png_via_assets_manifest_and_backtick_alt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            notes_dir = root / "docs" / "notes"
            img_dir = notes_dir / "images"
            pub_dir = root / "docs" / "publishing"
            img_dir.mkdir(parents=True)
            pub_dir.mkdir(parents=True)

            png_bytes = b"\x89PNG\r\n\x1a\nfake-source-png"
            png_sha = hashlib.sha256(png_bytes).hexdigest()
            webp_sha = hashlib.sha256(b"RIFFwebp-transcoded").hexdigest()
            (img_dir / "07-shot.png").write_bytes(png_bytes)
            (pub_dir / "07.assets.json").write_text(
                json.dumps({
                    "schemaVersion": 1,
                    "courseSlug": "supply-chain-agent",
                    "lessonNumber": 7,
                    "assets": [{"source": "images/07-shot.png", "sourceSha256": png_sha, "sha256": webp_sha}],
                }),
                encoding="utf-8",
            )

            course_md = (
                "## 1. 架构\n\n"
                "发送节点 `send_to_suppliers` 会把状态写成 `waiting_replies`，重试间隔 1.5 秒。\n\n"
                "![图含 `items[0]` 标记](images/07-shot.png)\n\n"
                "| 图 | 说明 |\n| --- | --- |\n"
                "| ![表内图](images/07-shot.png) | [下载](https://example.com/a.zip \"标题\") |\n"
            )
            site_md = course_md.replace(
                "images/07-shot.png",
                f"/api/images/notes/supply-chain-agent/7/{webp_sha}.webp",
            )
            doc_path = notes_dir / "07. 测试.md"
            doc_path.write_text(course_md, encoding="utf-8")

            fp_course = lesson_gate.compute_fingerprint(course_md, doc_path)
            fp_site = lesson_gate.compute_fingerprint(site_md, None)
            self.assertEqual(fp_course["structureSha256"], fp_site["structureSha256"])
            self.assertEqual(fp_course["images"], [f"sha256:{webp_sha}", f"sha256:{webp_sha}"])
            self.assertEqual(lesson_gate.verify_fingerprint(fp_course, fp_site)["mode"], "exact")

    def test_verify_fingerprint_blocks_number_change_link_change_short_rewrite_and_added_ident(self):
        base_md = (
            "## 1. 架构\n\n"
            "因为外部模拟服务写入无法随本地事务回滚，所以必须逐家提交 `send_to_suppliers` 的发送回执，"
            "重试间隔为 1.5 秒，避免前两家成功而第三家断网回滚后丢失已发记录，导致后续重发立刻重复建单。\n\n"
            "[文档](https://example.com/v1)\n"
        )
        fp_base = lesson_gate.compute_fingerprint(base_md)

        # Single 2-char typo fix passes within 5%
        typo_md = base_md.replace("立刻", "马上")
        res_typo = lesson_gate.verify_fingerprint(fp_base, lesson_gate.compute_fingerprint(typo_md))
        self.assertTrue(res_typo["ok"], res_typo)
        self.assertEqual(res_typo["mode"], "typo_tolerance")

        # 1.5 -> 15 must fail FGP002
        res_num = lesson_gate.verify_fingerprint(fp_base, lesson_gate.compute_fingerprint(base_md.replace("1.5", "15")))
        self.assertFalse(res_num["ok"])
        self.assertTrue(any("FGP002" in e for e in res_num["errors"]))

        # Link URL swap must fail FGP002
        res_url = lesson_gate.verify_fingerprint(fp_base, lesson_gate.compute_fingerprint(base_md.replace("/v1", "/v2")))
        self.assertFalse(res_url["ok"])
        self.assertTrue(any("FGP002" in e for e in res_url["errors"]))

        # Adding an unreviewed identifier must fail FGP003
        res_id = lesson_gate.verify_fingerprint(
            fp_base, lesson_gate.compute_fingerprint(base_md.replace("立刻重复建单", "调用 extra_fn 重复建单"))
        )
        self.assertFalse(res_id["ok"])
        self.assertTrue(any("FGP003" in e for e in res_id["errors"]))

        # Short section full rewrite must fail FGP004
        s1 = "## 1. 局限\n\n本节暂不支持多商品并发询价与后台轮询。\n"
        s2 = "## 1. 局限\n\n下个版本将会彻底重构整个供应商调度模块。\n"
        res_short = lesson_gate.verify_fingerprint(lesson_gate.compute_fingerprint(s1), lesson_gate.compute_fingerprint(s2))
        self.assertFalse(res_short["ok"])
        self.assertTrue(any("FGP004" in e for e in res_short["errors"]))

    def test_causal_diff_allows_renamed_heading_but_blocks_truncated_causal_sentence(self):
        before = (
            "## 3. 原理\n\n"
            "因为外部写入无法随本地事务回滚，所以每发完一家就必须立刻提交本地状态。\n"
            "否则第三家断网触发回滚时，前两家记录会丢失并导致重跑重复建单。\n"
        )
        # Renaming heading only must NOT false-trigger DIFF101
        renamed = before.replace("## 3. 原理", "## 3. 运行原理")
        self.assertEqual(lesson_gate.check_causal_diff(before, renamed), [])

        # Truncating causal sentences to short non-causal prefixes must fail DIFF101
        truncated = "## 3. 原理\n\n每发完一家提交本地状态。\n第三家断网时处理记录。\n"
        hits = lesson_gate.check_causal_diff(before, truncated)
        self.assertTrue(any(r == "DIFF101" for _, r, _ in hits), hits)

    def test_identifier_coverage_ignores_urls_and_checks_annassign_constants(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = (
                "## 1. 配置\n\n"
                "详见 [源码](https://github.com/example/repo/blob/main/MAX_RETRY_COUNT.py)。\n\n"
                "```python\n"
                "MAX_RETRY_COUNT: int = 3\n"
                "```\n"
            )
            doc = root / "10. 覆盖测试.md"
            doc.write_text(md, encoding="utf-8")
            hits = lesson_gate.check_identifier_coverage(md, doc, scanner=check_notes.markdown_lines)
            self.assertTrue(any(r == "COV101" and "MAX_RETRY_COUNT" in d for _, r, d in hits), hits)

    def test_questions_enforce_strict_allowlist_and_visible_word_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            q_bad = root / "q-bad.json"
            q_bad.write_text(
                json.dumps({
                    "questions": [
                        {"id": "q1", "prompt": "核对 `waiting_replies` 状态", "correct_answer": "泄露"},
                        {"id": "q2", "prompt": None, "must_keep": ["hidden_in_comment"]},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            md = "## 1. 架构\n\n<!-- hidden_in_comment -->\n\n只写了 `waiting_replies_count` 字段。\n"
            hits = lesson_gate.check_questions(md, q_bad)
            rules = [r for _, r, _ in hits]
            self.assertIn("QST101", rules)
            self.assertIn("QST100", rules)
            self.assertIn("QST102", rules)


if __name__ == "__main__":
    unittest.main()
