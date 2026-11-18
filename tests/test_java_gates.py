import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_notes import markdown_lines
from scripts.java_gates import check_java_practices, mask_java


class JavaGateTests(unittest.TestCase):
    def check(self, code, prefix='', language='java'):
        return check_java_practices((prefix + '```' + language + '\n' + code + '\n```').splitlines(), markdown_lines)

    def test_constructor_and_explicit_status_pass(self):
        code = '''public class ActivityController {
    private final ActivityMapper mapper;
    public ActivityController(ActivityMapper mapper) { this.mapper = mapper; }
    public ResponseEntity<Response<Activity>> get(Long id) {
        Activity activity = mapper.selectById(id);
        if (activity == null) {
            return ResponseEntity.status(404).body(Response.error(404, "活动不存在"));
        }
        return ResponseEntity.ok(Response.success(activity));
    }
}'''
        self.assertEqual(self.check(code), [])

    def test_single_annotated_constructor_and_setter_are_not_fields(self):
        for code in ['@Autowired public ActivityController(ActivityMapper mapper) {}', '@Autowired public void setMapper(ActivityMapper mapper) {}']:
            self.assertEqual(self.check(code), [])

    def test_lombok_final_constructor_style_is_not_rejected(self):
        self.assertEqual(self.check('@RequiredArgsConstructor\npublic class C { private final ActivityMapper mapper; }'), [])

    def test_fields_are_warnings_not_errors(self):
        for annotation in ['@Autowired', '@Autowired(required=false)', '@Resource(name="activityMapper")', '@jakarta.annotation.Resource']:
            with self.subTest(annotation=annotation):
                hits = self.check(annotation + '\nprivate ActivityMapper mapper;')
                self.assertEqual([(r[0], r[2]) for r in hits], [('WARN', 'JAVA201')])

    def test_qualifier_generic_and_package_visible_fields(self):
        code = '@Autowired\n@Qualifier("mappers")\nMap<String, ActivityMapper> mappers;'
        self.assertEqual([r[2] for r in self.check(code)], ['JAVA201'])

    def test_ok_with_literal_error_fails(self):
        for expression in ['ResponseEntity.ok(Response.error(404, "不存在"))', 'ResponseEntity.ok().body(Response.error(500, "内部错误"))', 'ResponseEntity\n .ok(\n Response.error(409, "冲突"))']:
            with self.subTest(expression=expression):
                hits = self.check('return ' + expression + ';')
                self.assertEqual([(r[0], r[2]) for r in hits], [('ERROR', 'JAVA202')])

    def test_success_and_nonliteral_codes_not_guessed(self):
        for code in ['return ResponseEntity.ok(Response.success(activity));', 'return ResponseEntity.ok(Response.error(businessCode, "提示"));', 'return ResponseEntity.ok(Response.error(10001, "业务码"));']:
            self.assertEqual(self.check(code), [])

    def test_bare_error_requires_status_review_not_automatic_failure(self):
        hits = self.check('return Response.error(404, "不存在");')
        self.assertEqual([(r[0], r[1], r[2]) for r in hits], [('WARN', 2, 'JAVA203')])

    def test_response_status_is_not_mistaken_for_an_error(self):
        hits = self.check('@ResponseStatus(HttpStatus.NOT_FOUND)\npublic Response<Void> missing() { return Response.error(404, "不存在"); }')
        self.assertFalse(any(r[0] == 'ERROR' for r in hits))
        self.assertTrue(any(r[2] == 'JAVA203' for r in hits))

    def test_normal_record_factory_and_plain_java_are_unaffected(self):
        self.assertEqual(self.check('public record Response<T>(int code, String msg, T data) {\n public static <T> Response<T> error(int code, String msg) { return new Response<>(code, msg, null); }\n}'), [])
        self.assertEqual(self.check('public class Main { public static void main(String[] args) { System.out.println("hi"); } }'), [])

    def test_strings_comments_chars_and_text_blocks_are_not_code(self):
        code = '''// @Autowired private Mapper mapper;
/* return ResponseEntity.ok(Response.error(404, "不存在")); */
String s = "return Response.error(404, \\"text\\");";
char slash = '/';
String example = """
@Autowired private Mapper mapper;
return ResponseEntity.ok(Response.error(404, "不存在"));
""";'''
        self.assertEqual(self.check(code), [])

    def test_mask_preserves_positions_and_newlines(self):
        code = 'String s = "注释//不是注释";\n/* one\ntwo */\nreturn Response.error(404,"x");'
        masked = mask_java(code)
        self.assertEqual(len(masked), len(code))
        self.assertEqual([i for i, c in enumerate(masked) if c == '\n'], [i for i, c in enumerate(code) if c == '\n'])
        self.assertEqual(masked.index('return'), code.index('return'))

    def test_unterminated_literal_is_not_executed_or_scanned_as_code(self):
        for code in ['/* @Autowired private Mapper mapper;', 'String s = "return Response.error(404,', 'String s = """\nreturn ResponseEntity.ok(Response.error(404, "x"));']:
            self.assertEqual(self.check(code), [])

    def test_text_and_other_languages_are_ignored(self):
        for language in ['text', 'javascript', 'kotlin', 'xml']:
            self.assertEqual(self.check('return ResponseEntity.ok(Response.error(404,"x"));', language=language), [])

    def test_marker_is_local_and_rule_specific(self):
        prefix = '<!-- formal-docs: java-gate-ignore rules="JAVA202" reason="此块展示旧协议反例，下一块改为真实错误状态" -->\n'
        code = '@Autowired private Mapper mapper;\nreturn ResponseEntity.ok(Response.error(404,"x"));'
        hits = self.check(code, prefix)
        self.assertEqual([(r[0], r[2]) for r in hits], [('WARN', 'JAVA201'), ('INFO', 'JAVA202')])

    def test_invalid_marker_and_intervening_prose_do_not_exempt(self):
        code = 'return ResponseEntity.ok(Response.error(404,"x"));'
        for rule, reason, between in [('JAVA202', '', ''), ('JAVA999', '此块展示旧协议反例，下一块改为真实错误状态', ''), ('JAVA202', '此块展示旧协议反例，下一块改为真实错误状态', '正文隔开\n')]:
            hits = self.check(code, f'<!-- formal-docs: java-gate-ignore rules="{rule}" reason="{reason}" -->\n' + between)
            self.assertEqual([r[0] for r in hits], ['ERROR'])

    def test_marker_does_not_leak_across_blocks(self):
        marker = '<!-- formal-docs: java-gate-ignore rules="JAVA202" reason="此块展示旧协议反例，下一块改为真实错误状态" -->\n'
        block = '```java\nreturn ResponseEntity.ok(Response.error(404,"x"));\n```\n'
        hits = check_java_practices((marker + block + block).splitlines(), markdown_lines)
        self.assertEqual([r[0] for r in hits], ['INFO', 'ERROR'])
        hits = check_java_practices((marker + '```text\noutput\n```\n' + block).splitlines(), markdown_lines)
        self.assertEqual([r[0] for r in hits], ['ERROR'])

    def test_containers_and_unclosed_fences_are_checked(self):
        for note in ['> ```java\n> return ResponseEntity.ok(Response.error(404,"x"));\n> ```', '- 示例\n\n  ~~~java\n  return ResponseEntity.ok(Response.error(404,"x"));\n  ~~~', '```java\nreturn ResponseEntity.ok(Response.error(404,"x"));']:
            hits = check_java_practices(note.splitlines(), markdown_lines)
            self.assertTrue(any(r[2] == 'JAVA202' for r in hits))

    def test_markdown_comments_are_not_scanned(self):
        note = '<!--\n```java\nreturn ResponseEntity.ok(Response.error(404,"x"));\n```\n-->'
        self.assertEqual(check_java_practices(note.splitlines(), markdown_lines), [])

    def test_cli_default_gate_returns_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            note = Path(directory) / 'note.md'
            note.write_text('```java\nreturn ResponseEntity.ok(Response.error(404,"x"));\n```', encoding='utf-8')
            (Path(directory) / '.formal-docs.json').write_text('{"disable_java_gates":true}', encoding='utf-8')
            run = subprocess.run([sys.executable, str(ROOT / 'scripts/check_notes.py'), str(note), '--scan-only'], capture_output=True, encoding='utf-8')
            self.assertEqual(run.returncode, 1)
            self.assertIn('JAVA202', run.stdout)


if __name__ == '__main__':
    unittest.main()
