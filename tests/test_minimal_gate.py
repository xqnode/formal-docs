from pathlib import Path
import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check_minimal.py'
spec = importlib.util.spec_from_file_location('minimal_gate_test', SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class MinimalGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def source(self, text, name='Service.java'):
        p = self.root / name
        p.write_text(text, encoding='utf-8')
        return p

    def reviewed(self, current):
        report = gate.template(current)
        for value in report['review'].values():
            value.update(decision='retain', purpose='Service同时被HTTP和工具调用，限制提交数量',
                         simpler_option='只在Controller校验会漏掉工具调用', reason='两条调用路径共享同一套DTO约束定义')
        return report

    def test_programmatic_validation_requires_review(self):
        current = gate.analyze([self.source('validator.validate(request);')])
        self.assertEqual(current['candidates'][0]['rule'], 'MIN101')
        self.assertIn('MIG001', gate.review_errors(current, None)[0])
        self.assertEqual(gate.review_errors(current, self.reviewed(current)), [])

    def test_required_security_and_constraints_are_not_auto_rejected(self):
        p = self.source('@NotBlank String username;\nif (!isOwner(user, row)) throw forbidden();\nif (size > 100) throw badRequest();\n', 'Controller.java')
        current = gate.analyze([p])
        self.assertEqual(current['candidates'], [])
        self.assertEqual(gate.review_errors(current, None), [])

    def test_request_ordering_is_only_a_candidate(self):
        p = self.source('let latestRequest = 0\nconst requestId = ++latestRequest\nif (requestId !== latestRequest) return\n', 'User.vue')
        current = gate.analyze([p])
        self.assertEqual([x['rule'] for x in current['candidates']], ['MIN102'])
        report = self.reviewed(current)
        value = next(iter(report['review'].values()))
        value.update(purpose='编辑对象会切换，旧响应不能覆盖当前对象', simpler_option='禁止切换会阻断已确认交互', reason='保留请求序号，只接收当前对象对应的最新结果')
        self.assertEqual(gate.review_errors(current, report), [])

    def test_swallowed_exceptions_are_candidates(self):
        for text, name in [('try:\n    query()\nexcept Exception:\n    return []\n', 'service.py'), ('catch (Exception error) { return null; }', 'Service.java')]:
            with self.subTest(name=name):
                current = gate.analyze([self.source(text, name)])
                self.assertEqual(current['candidates'][0]['rule'], 'MIN103')

    def test_return_outside_exception_is_not_swallowing(self):
        for text, name in [('except Exception:\n    raise\nreturn None\n', 'service.py'), ('catch (Exception error) { throw error; }\nreturn null;', 'Service.java')]:
            with self.subTest(name=name):
                current = gate.analyze([self.source(text, name)])
                self.assertEqual(current['candidates'], [])

    def test_specific_exception_and_http_error_are_not_swallowing(self):
        self.assertEqual(gate.analyze([self.source('except ValueError:\n    return None\n', 'parse.py')])['candidates'], [])
        self.assertEqual(gate.analyze([self.source('catch (Exception error) { return ResponseEntity.internalServerError(); }')])['candidates'], [])

    def test_future_design_and_negative_instruction(self):
        current = gate.analyze([self.source('// 为后续查询模块提前预留工厂\n')])
        self.assertEqual(current['candidates'][0]['rule'], 'MIN104')
        self.assertEqual(gate.analyze([self.source('// 不要为后续功能提前预留工厂\n')])['candidates'], [])

    def test_commented_validator_is_not_a_call(self):
        self.assertEqual(gate.analyze([self.source('// validator.validate(request);\n')])['candidates'], [])

    def test_output_and_config_fences_are_not_code(self):
        p = self.source('```text\nvalidator.validate(request);\n```\n```java\nvalidator.validate(request);\n```\n', 'note.md')
        current = gate.analyze([p])
        self.assertEqual(len(current['candidates']), 1)
        self.assertEqual(current['candidates'][0]['line'], 5)

    def test_stale_source_or_candidate_record_rejected(self):
        p = self.source('validator.validate(request);')
        current = gate.analyze([p]);report = self.reviewed(current)
        p.write_text('validator.validate(other);', encoding='utf-8')
        self.assertIn('MIG002', gate.review_errors(gate.analyze([p]), report)[0])
        modified = copy.deepcopy(report);modified['candidates'] = []
        self.assertIn('MIG002', gate.review_errors(current, modified)[0])

    def test_missing_extra_and_removed_decisions_are_rejected(self):
        current = gate.analyze([self.source('validator.validate(request);')])
        report = self.reviewed(current)
        key = next(iter(report['review']))
        report['review'][key]['decision'] = 'removed'
        self.assertIn('MIG004', gate.review_errors(current, report)[0])
        report['review'] = {}
        self.assertIn('MIG003', gate.review_errors(current, report)[0])

    def test_generic_or_pending_reasons_are_rejected(self):
        current = gate.analyze([self.source('validator.validate(request);')])
        for reason in ['', '企业级', '企业级，并且更安全', '待确认是否需要保留', '计划删除该检查']:
            with self.subTest(reason=reason):
                report = self.reviewed(current);next(iter(report['review'].values()))['reason'] = reason
                self.assertTrue(gate.review_errors(current, report))

    def test_source_set_changes_are_rejected(self):
        p = self.source('validator.validate(request);');current = gate.analyze([p])
        q = self.source('return true;', 'Helper.java')
        self.assertIn('MIG002', gate.review_errors(gate.analyze([p, q]), self.reviewed(current))[0])

    def test_empty_missing_and_directory_inputs_are_rejected(self):
        for paths in [[], [self.root], [self.root / 'missing.java']]:
            with self.subTest(paths=paths):
                with self.assertRaises(ValueError):gate.analyze(paths)

    def test_bom_crlf_and_duplicate_paths_are_stable(self):
        p = self.source('validator.validate(request);\n')
        current = gate.analyze([p, p])
        p.write_bytes(b'\xef\xbb\xbfvalidator.validate(request);\r\n')
        self.assertEqual(current, gate.analyze([p]))

    def test_cli_scan_is_not_gate_and_report_is_not_overwritten(self):
        p = self.source('validator.validate(request);');report = self.root / 'review.json'
        scan = subprocess.run([sys.executable, str(SCRIPT), str(p), '--scan-only', '--report', str(report)], capture_output=True)
        self.assertEqual(scan.returncode, 0)
        self.assertNotEqual(subprocess.run([sys.executable, str(SCRIPT), str(p)], capture_output=True).returncode, 0)
        self.assertNotEqual(subprocess.run([sys.executable, str(SCRIPT), str(p), '--scan-only', '--report', str(report)], capture_output=True).returncode, 0)
        report.write_text(json.dumps(self.reviewed(gate.analyze([p]))), encoding='utf-8')
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), str(p), '--review', str(report)], capture_output=True).returncode, 0)
        self.assertNotEqual(subprocess.run([sys.executable, str(SCRIPT), str(p), '--review', str(report), '--scan-only'], capture_output=True).returncode, 0)


if __name__ == '__main__':
    unittest.main()
