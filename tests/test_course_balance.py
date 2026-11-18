"""Cross-lesson claims need real context, current versions and resolved allocation."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.check_notes import markdown_lines
from scripts.check_teaching import analyze as analyze_teaching, review_errors as teaching_errors
from scripts.course_balance import DIMENSIONS, analyze, review_errors


class CourseBalanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.previous = self.write('01. Java起步.md', '前节使用JDK运行main方法，修改打印文字后检查控制台输出。')
        self.path = self.write('02. 活动接口.md', '本节使用JDK和Maven创建GET接口，编写Controller和活动对象，浏览器收到JSON。')
        self.following = self.write('03. 页面联调.md', '后节安装Node创建Vue卡片，经Axios读取活动接口并对照页面字段。')

    def write(self, name, paragraph):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('## 目标与操作\n\n' + paragraph + '\n', encoding='utf-8')
        return path

    def current(self, **kwargs):
        return analyze(self.path, markdown_lines, **kwargs)

    def refs(self, current, roles=None):
        refs = []
        for doc in current['documents']:
            if roles is None or doc['role'] in roles:
                line = doc['evidence_lines'][0]
                quote = Path(doc['path']).read_text(encoding='utf-8-sig').splitlines()[line - 1]
                refs.append({'document': doc['role'], 'line': line, 'quote': quote})
        return refs

    def accepted(self, current=None):
        current = current or self.current()
        saved = copy.deepcopy(current)
        refs = self.refs(current)
        if current['scope'] == 'standalone':
            saved['review'] = {'status': 'not_applicable', 'applicability': {
                'rationale': '本文是独立的命令查阅说明，没有系列课程的前后学习阶段',
                'evidence': self.refs(current, {'current'}),
            }}
            return saved
        reasons = {
            'learning_goals': '前节在控制台观察Java输出，本节取得HTTP活动JSON，后节再用卡片消费结果。',
            'new_concepts': '本节新增GET映射和JSON对象；前节main已学，Vue及Axios在后节首次使用。',
            'coding_work': '本节编写Controller和活动对象，前节仅改打印语句，后节编写模板和请求逻辑。',
            'environment_steps': '前节使用JDK，本节增加Maven启动服务，后节才安装Node运行前端。',
            'result_checks': '前节看控制台，本节在浏览器核对JSON，后节对照页面字段与真实响应。',
        }
        saved['review'] = {
            'status': 'reviewed',
            'dimensions': {key: {'rationale': reasons[key], 'evidence': copy.deepcopy(refs)} for key in DIMENSIONS},
            'boundaries': {role: {'rationale': '该方向原稿尚未编写，依据现有大纲记录学习边界，不虚构已完成内容。',
                                  'evidence': self.refs(current, {'outline'} if any(d['role'] == 'outline' for d in current['documents']) else {'current'})}
                           for role in current['missing_neighbors']},
            'lesson_design': {
                'independent_outcome': {'decision': 'keep', 'rationale': '浏览器取得活动JSON是本节独立可见成果，区别前节控制台和后节页面消费。', 'evidence': copy.deepcopy(refs)},
                'overlap': {'decision': 'keep', 'rationale': '沿用前节JDK但不重复安装，HTTP映射首次讲解；后节直接消费接口不再重写后端。', 'evidence': copy.deepcopy(refs)},
                'merge_tradeoff': {'decision': 'keep', 'rationale': '若合并Vue联调会同时新增Node环境、模板和HTTP，保留接口这一终点避免跨越两个运行环境。', 'evidence': copy.deepcopy(refs)},
            },
            'independent_topics': [{'topic': '活动JSON' , 'decision': 'retain',
                                    'rationale': '活动对象使浏览器能够分字段核对结果，是当前接口学习目标所需的增量。',
                                    'evidence': self.refs(current, {'current'})}],
            'allocation': {'decision': 'balanced', 'rationale': '当前节围绕HTTP结构化输出，前节完成Java运行，后节消费接口，三个学习终点相互承接。',
                           'evidence': copy.deepcopy(refs)},
        }
        return saved


    def test_lesson_design_missing_or_pending_blocks_balanced_allocation(self):
        for key, rule in [('independent_outcome', 'CBG009'), ('overlap', 'CBG010'), ('merge_tradeoff', 'CBG011')]:
            for mode in ['missing', 'pending', 'awaiting_author', 'defer', 'planned_merge', 'invalid_type']:
                with self.subTest(key=key, mode=mode):
                    current = self.current(); saved = self.accepted(current)
                    if mode == 'missing': del saved['review']['lesson_design'][key]
                    else: saved['review']['lesson_design'][key]['decision'] = [] if mode == 'invalid_type' else mode
                    self.assertTrue(any(rule in error for error in review_errors(current, saved)))

    def test_lesson_design_requires_specific_contextual_evidence(self):
        for key, rule in [('independent_outcome', 'CBG009'), ('overlap', 'CBG010'), ('merge_tradeoff', 'CBG011')]:
            for mode in ['generic', 'current_only', 'bad_quote']:
                with self.subTest(key=key, mode=mode):
                    current = self.current(); saved = self.accepted(current)
                    item = saved['review']['lesson_design'][key]
                    if mode == 'generic': item['rationale'] = '已检查，无需修改'
                    elif mode == 'current_only': item['evidence'] = self.refs(current, {'current'})
                    else: item['evidence'][0]['quote'] = '伪造证据'
                    self.assertTrue(any(rule in error for error in review_errors(current, saved)))

    def test_lesson_design_adjusted_and_evidence_index_supported(self):
        current = self.current(); saved = self.accepted(current)
        refs = self.refs(current)
        saved['review']['evidence_index'] = {f'ref{i}': ref for i, ref in enumerate(refs)}
        for item in saved['review']['lesson_design'].values():
            item['decision'] = 'adjusted'
            item['evidence'] = list(saved['review']['evidence_index'])
        self.assertEqual(review_errors(current, saved), [])

    def test_lesson_design_duplicate_judgments_and_missing_container_rejected(self):
        current = self.current(); saved = self.accepted(current)
        saved['review']['lesson_design']['overlap']['rationale'] = saved['review']['lesson_design']['independent_outcome']['rationale']
        self.assertTrue(any('CBG011' in e for e in review_errors(current, saved)))
        del saved['review']['lesson_design']
        errors = review_errors(current, saved)
        self.assertTrue(all(any(rule in e for e in errors) for rule in ['CBG009', 'CBG010', 'CBG011']))

    def test_previous_course_balance_version_requires_rescan(self):
        current = self.current(); saved = self.accepted(current)
        saved['detector'] = 'course-balance/1'
        self.assertTrue(any('CBG001' in e for e in review_errors(current, saved)))


    def test_numbered_reference_explicit_override_requires_review_and_binds_scope(self):
        path = self.write('reference/01. Spring AI API速查.md', '本页独立查阅ChatClient方法签名，不存在前后教学依赖。')
        automatic = analyze(path, markdown_lines)
        self.assertEqual(automatic['scope'], 'series')
        current = analyze(path, markdown_lines, standalone=True)
        self.assertEqual(current['scope'], 'standalone')
        self.assertTrue(review_errors(current, current))
        saved = self.accepted(current)
        self.assertEqual(review_errors(current, saved), [])
        self.assertTrue(any('CBG002' in e for e in review_errors(automatic, saved)))

    def test_reference_override_rejects_known_course_context(self):
        with self.assertRaises(ValueError): self.current(standalone=True)
        path = self.write('reference/01. 独立速查.md', '下一节使用本页的接口完成页面调用。')
        with self.assertRaises(ValueError): analyze(path, markdown_lines, standalone=True)
        path.write_text('## API查阅\n\n独立API方法表。\n', encoding='utf-8')
        for kwargs in [{'previous':self.previous}, {'following':self.following}, {'outline':self.path}]:
            with self.assertRaises(ValueError): analyze(path, markdown_lines, standalone=True, **kwargs)
        self.write('reference/课程大纲.md', '明确课程计划。')
        with self.assertRaises(ValueError): analyze(path, markdown_lines, standalone=True)

    def test_none_added_allows_grounded_integration_lesson_but_not_bypass(self):
        current = self.current(); saved = self.accepted(current)
        topic = {'topic':'组合已学接口调用能力', 'decision':'none_added',
                 'rationale':'当前任务仅将前节已学的接口和JSON组合完成结果核对，不引入新的独立机制。',
                 'evidence':self.refs(current)}
        saved['review']['independent_topics'] = [topic]
        self.assertEqual(review_errors(current, saved), [])
        for mode in ['empty', 'mixed', 'current_only', 'generic', 'bad_quote']:
            invalid = copy.deepcopy(saved)
            if mode == 'empty': invalid['review']['independent_topics'] = []
            elif mode == 'mixed': invalid['review']['independent_topics'].append(copy.deepcopy(topic))
            elif mode == 'current_only': invalid['review']['independent_topics'][0]['evidence'] = self.refs(current, {'current'})
            elif mode == 'generic': invalid['review']['independent_topics'][0]['rationale'] = '已检查，无需修改'
            else: invalid['review']['independent_topics'][0]['evidence'][0]['quote'] = '伪造证据'
            self.assertTrue(any('CBG007' in e for e in review_errors(current, invalid)), mode)
        del saved['review']['lesson_design']['merge_tradeoff']
        self.assertTrue(any('CBG011' in e for e in review_errors(current, saved)))

    def test_cli_exposes_standalone_override_without_auto_approval(self):
        path = self.write('reference/01. 查阅.md', '独立HTTP返回类型与方法表。')
        script = Path(__file__).resolve().parents[1] / 'scripts/check_teaching.py'
        report = self.root/'standalone.json'
        result = subprocess.run([sys.executable, str(script), str(path), '--standalone', '--scan-only', '--report', str(report)], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout)
        saved = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(saved['course_balance']['scope'], 'standalone')
        result = subprocess.run([sys.executable, str(script), str(path), '--standalone', '--review', str(report)], capture_output=True, text=True, encoding='utf-8')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CBG003', result.stdout)

    def test_discovers_both_adjacent_lessons_and_separate_metrics(self):
        self.path.write_text(self.path.read_text(encoding='utf-8') + '\n```java\nreturn value;\n```\n\n```text\n结果\n```\n', encoding='utf-8')
        current = self.current()
        self.assertEqual([d['role'] for d in current['documents']], ['current', 'previous', 'next'])
        self.assertEqual(current['documents'][0]['metrics']['code_lines'], 1)
        self.assertEqual(current['documents'][0]['metrics']['output_lines'], 1)

    def test_missing_pending_and_single_article_waiver_do_not_pass_series(self):
        current = self.current()
        self.assertTrue(review_errors(current, None))
        self.assertTrue(review_errors(current, current))
        saved = self.accepted(current)
        saved['review']['status'] = 'not_applicable'
        self.assertTrue(any('CBG004' in e for e in review_errors(current, saved)))

    def test_five_dimension_context_review_passes(self):
        self.assertEqual(review_errors(self.current(), self.accepted()), [])

    def test_every_dimension_is_required(self):
        for key in DIMENSIONS:
            with self.subTest(key=key):
                saved = self.accepted()
                del saved['review']['dimensions'][key]
                self.assertTrue(any('CBG005' in e and key in e for e in review_errors(self.current(), saved)))

    def test_dimensions_can_cite_only_relevant_material(self):
        for role in ['current', 'previous', 'next']:
            saved = self.accepted()
            saved['review']['dimensions']['new_concepts']['evidence'] = [r for r in saved['review']['dimensions']['new_concepts']['evidence'] if r['document'] != role]
            self.assertEqual(review_errors(self.current(), saved), [])

    def test_all_bound_material_still_requires_actual_citation_somewhere(self):
        saved = self.accepted()
        for value in saved['review']['dimensions'].values():
            value['evidence'] = self.refs(self.current(), {'current'})
        saved['review']['allocation']['evidence'] = self.refs(self.current(), {'current'})
        for value in saved['review']['lesson_design'].values():
            value['evidence'] = self.refs(self.current(), {'current', 'next'})
        self.assertTrue(any('CBG005' in e for e in review_errors(self.current(), saved)))

    def test_evidence_index_can_be_shared_without_repeating_full_quotes(self):
        current, saved = self.current(), self.accepted()
        refs = self.refs(current)
        saved['review']['evidence_index'] = {r['document']: r for r in refs}
        for item in saved['review']['dimensions'].values():
            item['evidence'] = ['current']
        saved['review']['dimensions']['learning_goals']['evidence'] = ['previous']
        saved['review']['dimensions']['result_checks']['evidence'] = ['next']
        saved['review']['allocation']['evidence'] = ['current']
        saved['review']['independent_topics'][0]['evidence'] = ['current']
        for item in saved['review']['lesson_design'].values():
            item['evidence'] = ['current', 'next']
        self.assertEqual(review_errors(current, saved), [])
        saved['review']['dimensions']['learning_goals']['evidence'] = ['current']
        self.assertTrue(any('CBG005' in e for e in review_errors(current, saved)))

    def test_indexed_evidence_rejects_missing_stale_or_duplicate_refs(self):
        for change in ['missing', 'quote', 'duplicate']:
            saved = self.accepted()
            saved['review']['evidence_index'] = {'goal': self.refs(self.current(), {'current'})[0]}
            item = saved['review']['dimensions']['learning_goals']
            item['evidence'] = ['goal']
            if change == 'missing':
                item['evidence'] = ['unknown']
            elif change == 'quote':
                saved['review']['evidence_index']['goal']['quote'] = '伪造证据'
            else:
                item['evidence'] = ['goal', 'goal']
            self.assertTrue(any('CBG005' in e for e in review_errors(self.current(), saved)))

    def test_generic_and_copied_judgments_are_rejected(self):
        saved = self.accepted()
        saved['review']['dimensions']['new_concepts']['rationale'] = '已检查，无需修改'
        self.assertTrue(review_errors(self.current(), saved))
        saved = self.accepted()
        for value in saved['review']['dimensions'].values():
            value['rationale'] = '前节已有main，本节得到JSON，后节显示卡片。'
        self.assertTrue(any('复制' in e for e in review_errors(self.current(), saved)))

    def test_wrong_quote_heading_boolean_line_unknown_role_and_duplicate_evidence_fail(self):
        for change in [lambda ref: ref.update(quote='伪造证据。'), lambda ref: ref.update(line=1, quote='## 目标与操作'),
                       lambda ref: ref.update(line=True), lambda ref: ref.update(document='invented')]:
            saved = self.accepted()
            change(saved['review']['dimensions']['learning_goals']['evidence'][0])
            self.assertTrue(review_errors(self.current(), saved))
        saved = self.accepted()
        refs = saved['review']['dimensions']['learning_goals']['evidence']
        refs.append(copy.deepcopy(refs[0]))
        self.assertTrue(review_errors(self.current(), saved))

    def test_expanding_current_lesson_invalidates_old_allocation(self):
        saved = self.accepted()
        self.path.write_text(self.path.read_text(encoding='utf-8') + '\n新增统一响应和全局异常处理。\n', encoding='utf-8')
        self.assertIn('CBG002', review_errors(self.current(), saved)[0])

    def test_changing_either_neighbor_invalidates_allocation(self):
        for neighbor in [self.previous, self.following]:
            saved = self.accepted()
            neighbor.write_text(neighbor.read_text(encoding='utf-8') + '\n追加新的环境操作。\n', encoding='utf-8')
            self.assertIn('CBG002', review_errors(self.current(), saved)[0])

    def test_fresh_read_detects_change_after_analysis(self):
        current = self.current()
        saved = self.accepted(current)
        self.previous.write_text(self.previous.read_text(encoding='utf-8') + '\n补充内容。', encoding='utf-8')
        self.assertIn('CBG002', review_errors(current, saved)[0])

    def test_bom_and_newline_normalization_preserve_same_context(self):
        saved = self.accepted()
        for path in [self.previous, self.path, self.following]:
            text = path.read_text(encoding='utf-8')
            path.write_bytes(('\ufeff' + text.replace('\n', '\r\n')).encode('utf-8'))
        self.assertEqual(review_errors(self.current(), saved), [])

    def test_missing_context_is_not_a_successful_comparison(self):
        self.previous.unlink()
        self.following.unlink()
        current = self.current()
        self.assertTrue(any('CBG006' in e for e in review_errors(current, self.accepted(current))))

    def test_removed_file_after_analysis_is_a_stale_context_error(self):
        current = self.current()
        saved = self.accepted(current)
        self.previous.unlink()
        self.assertIn('CBG002', review_errors(current, saved)[0])

    def test_new_neighbor_appearing_invalidates_boundary_review(self):
        self.following.unlink()
        saved = self.accepted()
        self.write(self.following.name, '新完成的页面原稿含Vue及Axios操作。')
        self.assertIn('CBG002', review_errors(self.current(), saved)[0])

    def test_number_gap_is_not_silently_replaced_by_another_lesson(self):
        self.previous.rename(self.root / '00. 介绍.md')
        self.assertIn('previous', self.current()['missing_neighbors'])

    def test_missing_neighbor_uses_outline_and_requires_boundary_explanation(self):
        self.following.unlink()
        self.write('课程大纲.md', '第03节计划用Vue卡片显示接口，尚未编写正文。')
        current = self.current()
        self.assertEqual(current['documents'][-1]['role'], 'outline')
        self.assertEqual(review_errors(current, self.accepted(current)), [])
        saved = self.accepted(current)
        del saved['review']['boundaries']['next']
        self.assertTrue(any('CBG006' in e for e in review_errors(current, saved)))

    def test_outline_changes_invalidate_review(self):
        self.following.unlink()
        outline = self.write('课程大纲.md', '第03节计划展示活动卡片。')
        saved = self.accepted()
        outline.write_text('## 大纲\n\n第03节新增路由与登录。\n', encoding='utf-8')
        self.assertIn('CBG002', review_errors(self.current(), saved)[0])

    def test_explicit_materials_support_unnumbered_and_external_lessons(self):
        self.path = self.write('lesson.md', '创建活动接口并核对JSON。')
        current = self.current(previous=self.previous, following=self.following)
        self.assertEqual(current['scope'], 'series')
        self.assertEqual(review_errors(current, self.accepted(current)), [])

    def test_standalone_article_needs_specific_nonapplicability_reason(self):
        self.path = self.write('article.md', '此命令用于查看单个文件的编码，不属于系列课程。')
        current = self.current()
        self.assertEqual(current['scope'], 'standalone')
        self.assertTrue(review_errors(current, current))
        self.assertEqual(review_errors(current, self.accepted(current)), [])
        saved = self.accepted(current)
        saved['review']['applicability']['rationale'] = '不适用'
        self.assertTrue(review_errors(current, saved))

    def test_series_reference_triggers_review_but_code_example_does_not(self):
        self.path = self.write('lesson.md', '上一节已取得JSON，本节将其显示到卡片。')
        self.assertEqual(self.current()['scope'], 'series')
        self.path.write_text('## 独立示例\n\n展示一段原始文字。\n\n```text\n上一节\n```\n', encoding='utf-8')
        self.assertEqual(self.current()['scope'], 'standalone')

    def test_independent_topics_cannot_be_empty_unresolved_or_pending_author(self):
        for topics in [[], [{'topic': '统一响应', 'decision': 'awaiting_author'}]]:
            saved = self.accepted()
            saved['review']['independent_topics'] = topics
            self.assertTrue(any('CBG007' in e for e in review_errors(self.current(), saved)))

    def test_redistributed_topic_needs_actual_destination_evidence(self):
        saved = self.accepted()
        saved['review']['independent_topics'][0]['decision'] = 'redistributed'
        self.assertTrue(any('CBG007' in e for e in review_errors(self.current(), saved)))
        saved['review']['independent_topics'][0]['evidence'] = self.refs(self.current())
        saved['review']['allocation']['decision'] = 'resolved'
        self.assertEqual(review_errors(self.current(), saved), [])

    def test_unresolved_allocation_cannot_pass_with_completed_other_records(self):
        for decision in ['pending', 'needs_redistribution', 'awaiting_author', 'defer']:
            saved = self.accepted()
            saved['review']['allocation']['decision'] = decision
            self.assertTrue(any('CBG008' in e for e in review_errors(self.current(), saved)))

    def test_length_signal_never_automatically_fails_a_reasoned_review(self):
        self.path.write_text(self.path.read_text(encoding='utf-8') + '\n' + '核对活动名称与响应字段。' * 50 + '\n', encoding='utf-8')
        current = self.current()
        self.assertTrue(current['signals'])
        self.assertEqual(review_errors(current, self.accepted(current)), [])

    def test_snapshot_or_candidate_cannot_be_deleted(self):
        for key in ['documents', 'signals', 'missing_neighbors']:
            saved = self.accepted()
            del saved[key]
            self.assertIn('CBG002', review_errors(self.current(), saved)[0])

    def test_malformed_decisions_do_not_crash_or_pass(self):
        for value in [[], {}, True, 1]:
            saved = self.accepted()
            saved['review']['allocation']['decision'] = value
            saved['review']['independent_topics'][0]['decision'] = value
            self.assertTrue(review_errors(self.current(), saved))

    def test_ambiguous_neighbors_and_outline_require_explicit_paths(self):
        duplicate = self.write('01. 另一稿.md', '另一个前节版本。')
        with self.assertRaises(ValueError):
            self.current()
        self.current(previous=duplicate)
        duplicate.unlink()
        self.following.unlink()
        self.write('课程大纲.md', '计划的下一节。')
        outline = self.write('outline.md', '另一份计划。')
        with self.assertRaises(ValueError):
            self.current()
        self.current(outline=outline)

    def test_missing_explicit_file_and_same_file_context_fail_loudly(self):
        with self.assertRaises(OSError):
            self.current(previous=self.root / 'missing.md')
        with self.assertRaises(ValueError):
            self.current(previous=self.path)

    def complete_teaching(self):
        current, text = analyze_teaching(self.path)
        saved = copy.deepcopy(current)
        for item in saved['items']:
            item['review']['status'] = 'reviewed'
            for key, value in item['review'].items():
                if key != 'status':
                    value.update(rationale=f'当前活动接口的具体操作与返回数据说明{key}的用途。',
                                 evidence={'line': 3, 'quote': text.splitlines()[2]})
        saved['course_balance'] = self.accepted(current['course_balance'])
        return current, saved, text

    def test_teaching_gate_cannot_omit_cross_lesson_record(self):
        current, saved, text = self.complete_teaching()
        self.assertEqual(teaching_errors(current, saved, text), [])
        del saved['course_balance']
        self.assertTrue(any('CBG001' in e for e in teaching_errors(current, saved, text)))

    def test_cli_blocks_unresolved_allocation_then_accepts_completed_review(self):
        _, saved, _ = self.complete_teaching()
        report = self.root / 'review.json'
        script = Path(__file__).resolve().parents[1] / 'scripts/check_teaching.py'
        args = [sys.executable, str(script), str(self.path), '--review', str(report)]
        saved['course_balance']['review']['allocation']['decision'] = 'needs_redistribution'
        report.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        blocked = subprocess.run(args, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
        self.assertIn('CBG008', blocked.stdout)
        saved['course_balance']['review']['allocation']['decision'] = 'balanced'
        report.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        accepted = subprocess.run(args, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)


if __name__ == '__main__':
    unittest.main()
