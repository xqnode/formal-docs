import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "scripts" / "verify_doc.py"


class VerifyDocTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(VERIFY), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_draft_passes_clean_doc_and_fails_mechanical_error(self):
        with tempfile.TemporaryDirectory() as directory:
            doc = Path(directory) / "note.md"
            doc.write_text("## 目标\n\n运行命令后观察结果。\n", encoding="utf-8")
            ok = self.run_cli(str(doc), "--draft")
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("PASS", ok.stdout)

            bad = Path(directory) / "bad.md"
            bad.write_text("# 一级标题\n\n正文。\n", encoding="utf-8")
            fail = self.run_cli(str(bad), "--draft")
            self.assertEqual(fail.returncode, 1, fail.stdout + fail.stderr)
            self.assertIn("FAIL", fail.stdout)

    def test_scan_generates_reports_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            doc = root / "note.md"
            doc.write_text("## 目标\n\n本节完成后可以运行接口并核对响应。\n", encoding="utf-8")
            report_dir = root / "reports-v1"

            scan = self.run_cli(str(doc), "--scan-only", "--report-dir", str(report_dir), "--teaching")
            self.assertEqual(scan.returncode, 0, scan.stdout + scan.stderr)
            self.assertTrue((report_dir / "reading-review.json").is_file())
            self.assertTrue((report_dir / "minimal-review.json").is_file())
            self.assertTrue((report_dir / "teaching-review.json").is_file())
            self.assertIn("--review-dir", scan.stdout)

            # Second scan to same directory must fail instead of overwriting.
            again = self.run_cli(str(doc), "--scan-only", "--report-dir", str(report_dir), "--teaching")
            self.assertEqual(again.returncode, 1)

    def test_review_dir_blocks_pending_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            doc = root / "note.md"
            doc.write_text("## 目标\n\n本节完成后可以运行接口并核对响应。\n", encoding="utf-8")
            report_dir = root / "reports-v1"

            scan = self.run_cli(str(doc), "--scan-only", "--report-dir", str(report_dir), "--teaching")
            self.assertEqual(scan.returncode, 0, scan.stdout + scan.stderr)

            review = self.run_cli(str(doc), "--review-dir", str(report_dir), "--teaching")
            self.assertEqual(review.returncode, 1, review.stdout + review.stderr)
            self.assertIn("FAIL", review.stdout)

    def test_carry_dir_migrates_and_errors_when_source_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            doc = root / "note.md"
            doc.write_text("## 目标\n\n本节完成后可以运行接口并核对响应。\n", encoding="utf-8")
            v1 = root / "v1"
            v2 = root / "v2"

            scan = self.run_cli(str(doc), "--scan-only", "--report-dir", str(v1), "--teaching")
            self.assertEqual(scan.returncode, 0, scan.stdout + scan.stderr)

            carry = self.run_cli(
                str(doc), "--scan-only", "--report-dir", str(v2), "--carry-dir", str(v1), "--teaching"
            )
            self.assertEqual(carry.returncode, 0, carry.stdout + carry.stderr)
            for name in ("reading-review.json", "minimal-review.json", "teaching-review.json"):
                self.assertTrue((v2 / name).is_file())
                data = json.loads((v2 / name).read_text(encoding="utf-8"))
                self.assertIsInstance(data, dict)

            missing = self.run_cli(
                str(doc), "--scan-only", "--report-dir", str(root / "v3"), "--carry-dir", str(root / "nope")
            )
            self.assertEqual(missing.returncode, 1)
            self.assertIn("迁移源报告不存在", missing.stderr)

    def test_teaching_only_flags_require_teaching(self):
        with tempfile.TemporaryDirectory() as directory:
            doc = Path(directory) / "note.md"
            doc.write_text("## 目标\n\n说明。\n", encoding="utf-8")
            res = self.run_cli(str(doc), "--draft", "--standalone")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("--teaching", res.stderr)


if __name__ == "__main__":
    unittest.main()
