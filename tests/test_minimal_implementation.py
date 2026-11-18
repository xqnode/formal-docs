from pathlib import Path
import json
import tempfile
import unittest

from scripts.check_notes import minimal_implementation_findings, main
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch


class MinimalImplementationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'note.md'
        self.path.write_text('输入由Service接收。\n\n```java\nvalidator.validate(request);\n```\n', encoding='utf-8')

    def test_default_adapter_blocks_unreviewed_candidate(self):
        findings = minimal_implementation_findings([self.path])
        self.assertTrue(any(x.level == 'WARN' and x.kind == 'MIN101' for x in findings))
        self.assertTrue(any(x.level == 'ERROR' and 'MIG001' in x.detail for x in findings))

    def test_scan_creates_report_without_claiming_gate(self):
        report = self.root / 'minimal.json'
        findings = minimal_implementation_findings([self.path], report_path=report, scan_only=True)
        self.assertTrue(report.is_file())
        self.assertFalse(any(x.level == 'ERROR' for x in findings))
        saved = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(next(iter(saved['review'].values()))['decision'], 'pending')

    def test_concrete_retention_and_stale_source(self):
        report = self.root / 'minimal.json'
        minimal_implementation_findings([self.path], report_path=report, scan_only=True)
        saved = json.loads(report.read_text(encoding='utf-8'))
        for entry in saved['review'].values():
            entry.update(decision='retain', purpose='工具调用同一Service也需限制数量', simpler_option='仅HTTP注解不能覆盖工具', reason='两个入口复用同一DTO定义的约束')
        report.write_text(json.dumps(saved), encoding='utf-8')
        before = self.path.read_bytes()
        self.assertFalse(any(x.level == 'ERROR' for x in minimal_implementation_findings([self.path], review_path=report)))
        self.assertEqual(before, self.path.read_bytes())
        self.path.write_text('```java\nvalidator.validate(other);\n```', encoding='utf-8')
        self.assertTrue(any('MIG002' in x.detail for x in minimal_implementation_findings([self.path], review_path=report)))

    def test_plain_prose_does_not_add_paperwork(self):
        self.path.write_text('这里说明用户表字段。\n', encoding='utf-8')
        self.assertEqual(minimal_implementation_findings([self.path]), [])

    def test_default_cli_invokes_gate_without_opt_in(self):
        output = StringIO()
        with patch('sys.argv', ['check_notes.py', str(self.path)]), redirect_stdout(output):
            code = main()
        self.assertEqual(code, 1)
        self.assertIn('MIG001', output.getvalue())


if __name__ == '__main__':
    unittest.main()
