import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_notes import markdown_lines
from scripts.frontend_gates import check_frontend_practices


class FrontendGateTests(unittest.TestCase):
    def check(self, code, prefix='', language='vue'):
        text = prefix + '```' + language + '\n' + code + '\n```\n'
        return check_frontend_practices(text.splitlines(), markdown_lines)

    def rules(self, code, **kwargs):
        return [r[2] for r in self.check(code, **kwargs) if r[0] == 'ERROR']

    def test_final_api_component_passes(self):
        code = '''<template><p>{{ activity?.name }}</p></template>
<script setup>
import { getActivity } from './api/activity.js'
const activity = await getActivity(1)
</script>
<style>p { color: blue; }</style>'''
        self.assertEqual(self.check(code), [])

    def test_script_before_template_fails(self):
        hits = self.check('<script setup>const n = 1</script>\n<template>{{ n }}</template>')
        self.assertEqual([(r[0], r[1], r[2]) for r in hits], [('ERROR', 3, 'FE201')])

    def test_style_before_script_fails(self):
        self.assertEqual(self.rules('<template/>\n<style/>\n<script setup/>'), ['FE201'])

    def test_partial_blocks_need_not_add_empty_blocks(self):
        for code in ['<template><p>hello</p></template>', '<script setup>const n=1</script>', '<template/>\n<script setup/>']:
            self.assertEqual(self.rules(code), [])

    def test_nested_templates_void_and_self_closing_tags_do_not_confuse_order(self):
        code = '<template><div><input><img/><template v-if="yes"><span/></template></div></template>\n<script setup/>\n<style/>'
        self.assertEqual(self.rules(code), [])

    def test_tags_in_comments_and_script_strings_are_data(self):
        code = '<!-- <style/> --><template/>\n<script setup>const example = "<style><template>"</script>\n<style/>'
        self.assertEqual(self.rules(code), [])

    def test_two_scripts_and_typescript_are_supported(self):
        self.assertEqual(self.rules('<template/>\n<script/>\n<script setup lang="ts"/>\n<style scoped/>'), [])

    def test_old_page_request_is_rejected(self):
        code = "<script setup>\nimport request from './api/request.js'\nconst result = await request.get('/activities/1')\n</script>"
        self.assertEqual(self.rules(code), ['FE202'])

    def test_axios_aliases_and_common_paths_cannot_bypass(self):
        for binding, source, call in [('client', 'axios', 'client.get("/a")'), ('* as client', 'axios', 'client.post("/a")'), ('{ default as http }', 'axios', 'http("/a")'), ('api', '@/utils/http', 'api.delete("/a")'), ('req', '@/api/request.ts', 'req?.get("/a")')]:
            with self.subTest(binding=binding, source=source):
                self.assertEqual(self.rules(f'<script setup>\nimport {binding} from "{source}"\n{call}\n</script>'), ['FE202'])

    def test_unused_client_import_is_not_a_direct_call(self):
        self.assertEqual(self.rules('<script setup>import request from "./api/request.js"</script>'), [])

    def test_resource_api_not_treated_as_common_client(self):
        self.assertEqual(self.rules('<script setup>import activity from "./api/activity.js"\nactivity.get(1)</script>'), [])

    def test_fetch_page_call_requests_manual_review(self):
        self.assertEqual([(h[0], h[2]) for h in self.check('<script setup>\nawait fetch("/api/activities/1")\n</script>')], [('WARN', 'FE202')])

    def test_non_vue_examples_and_output_are_not_pages(self):
        code = "import axios from 'axios'\naxios.get('/api')"
        for language in ['javascript', 'typescript', 'text', 'html']:
            self.assertEqual(self.check(code, language=language), [])

    def test_comments_and_literal_fake_calls_are_ignored(self):
        code = r'''<script setup>
// import axios from 'axios'
// axios.get('/api')
const text = `import axios from 'axios'
axios.get('/api')`
const text2 = 'fetch("/api")'
const sample = /fetch\(/
</script>'''
        self.assertEqual(self.check(code), [])

    def test_real_import_with_commented_call_is_ignored(self):
        self.assertEqual(self.rules('<script setup>\nimport axios from "axios"\n/* axios.get("/a") */\n</script>'), [])

    def test_page_response_peeling_warns_not_errors(self):
        code = '<script setup>\na.value = response.data.data\nmsg.value = error.response?.data?.msg\n</script>'
        hits = self.check(code)
        self.assertEqual([(r[0], r[2]) for r in hits], [('WARN', 'FE203'), ('WARN', 'FE203')])

    def test_exemption_is_rule_specific(self):
        code = '<script setup>await fetch("/api")</script>\n<template/>'
        marker = '<!-- formal-docs: frontend-gate-ignore rules="FE202" reason="此块演示原始HTTP请求，随后替换业务API" -->\n'
        hits = self.check(code, marker)
        self.assertEqual([r[2] for r in hits if r[0] == 'ERROR'], ['FE201'])
        self.assertTrue(any(r[0] == 'INFO' and r[2] == 'FE202' for r in hits))

    def test_empty_unknown_and_intervening_prose_do_not_exempt(self):
        code = '<script setup>\nimport request from "./api/request.js"\nawait request.get("/api")\n</script>'
        for rule, reason, between in [('FE202', '', ''), ('FE999', '此块演示原始HTTP请求，随后替换业务API', ''), ('FE202', '此块演示原始HTTP请求，随后替换业务API', '正文隔开\n')]:
            marker = f'<!-- formal-docs: frontend-gate-ignore rules="{rule}" reason="{reason}" -->\n' + between
            self.assertEqual(self.rules(code, prefix=marker), ['FE202'])

    def test_exception_does_not_leak_to_next_block_or_other_fence(self):
        marker = '<!-- formal-docs: frontend-gate-ignore rules="FE202" reason="此块演示原始HTTP请求，随后替换业务API" -->\n'
        vue = '```vue\n<script setup>await fetch("/api")</script>\n```\n'
        hits = check_frontend_practices((marker + vue + vue).splitlines(), markdown_lines)
        self.assertEqual([r[0] for r in hits], ['INFO', 'WARN'])
        hits = check_frontend_practices((marker + '```text\noutput\n```\n' + vue).splitlines(), markdown_lines)
        self.assertEqual([r[0] for r in hits], ['WARN'])

    def test_quoted_and_list_fences_and_unclosed_blocks_are_checked(self):
        for note in ['> ```vue\n> <script setup>await fetch("/api")</script>\n> ```', '- 示例\n\n  ~~~vue\n  <script setup>await fetch("/api")</script>\n  ~~~', '```vue\n<script setup>await fetch("/api")</script>']:
            self.assertTrue(any(r[2] == 'FE202' for r in check_frontend_practices(note.splitlines(), markdown_lines)))

    def test_markdown_comments_do_not_create_vue_blocks(self):
        text = '<!--\n```vue\n<script setup>await fetch("/api")</script>\n```\n-->'
        self.assertEqual(check_frontend_practices(text.splitlines(), markdown_lines), [])

    def test_cli_default_integration_cannot_be_disabled_by_config(self):
        with tempfile.TemporaryDirectory() as directory:
            note = Path(directory) / 'note.md'
            note.write_text('```vue\n<script setup>\nimport request from "./api/request.js"\nawait request.get("/api")\n</script>\n```', encoding='utf-8')
            config = Path(directory) / '.formal-docs.json'
            config.write_text('{"disable_frontend_gates": true}', encoding='utf-8')
            run = subprocess.run([sys.executable, str(ROOT / 'scripts/check_notes.py'), str(note), '--scan-only'], capture_output=True, encoding='utf-8')
            self.assertEqual(run.returncode, 1)
            self.assertIn('FE202', run.stdout)

    def test_current_course_final_component_passes_without_exemption(self):
        code = '''<template><p v-if="loading">加载中</p><p v-else>{{ activity.name }}</p></template>
<script setup>
import { onMounted, ref } from 'vue'
import { getActivity } from './api/activity.js'
const activity = ref(null)
const loading = ref(true)
const errorMessage = ref('')
async function loadActivity() {
  try { activity.value = await getActivity(1) }
  catch (error) { errorMessage.value = error.message }
  finally { loading.value = false }
}
onMounted(loadActivity)
</script>
<style>p { color: blue; }</style>'''
        self.assertEqual(self.check(code), [])


if __name__ == '__main__':
    unittest.main()
