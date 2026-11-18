"""Conservative Vue example gates; never execute JavaScript or change projects."""

import re
from html.parser import HTMLParser

if __package__:
    from .code_comments import mask_javascript
else:
    from code_comments import mask_javascript


RULES = {'FE201', 'FE202', 'FE203'}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
MARKER = re.compile(r'^\s*<!-- formal-docs: frontend-gate-ignore rules="([A-Z0-9, ]+)" reason="([^"\n]+)" -->\s*$')


class Component(HTMLParser):
    """Collect root SFC blocks while ignoring nested templates and comment text."""

    def __init__(self, code):
        super().__init__(convert_charrefs=False)
        self.code, self.stack, self.blocks = code, [], []
        self.offsets, offset = [], 0
        for line in code.splitlines(keepends=True):
            self.offsets.append(offset)
            offset += len(line)
        self.feed(code)

    def position(self):
        line, column = self.getpos()
        return self.offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if not self.stack and tag in {'template', 'script', 'style'}:
            self.blocks.append({'tag': tag, 'line': self.getpos()[0], 'start': self.position() + len(self.get_starttag_text()), 'end': len(self.code), 'attrs': dict(attrs)})
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        # A root external script/style still participates in block ordering.
        if not self.stack and tag in {'template', 'script', 'style'}:
            self.blocks.append({'tag': tag, 'line': self.getpos()[0], 'start': self.position(), 'end': self.position(), 'attrs': dict(attrs)})

    def handle_endtag(self, tag):
        if tag not in self.stack:
            return
        if len(self.stack) == 1 and self.blocks and self.blocks[-1]['tag'] == tag:
            self.blocks[-1]['end'] = self.position()
        self.stack = self.stack[:len(self.stack) - 1 - self.stack[::-1].index(tag)]


def vue_blocks(lines, scanner):
    active, pending = None, {}
    for number, line, kind, info in scanner(lines, normalized=True):
        if active is not None and kind != 'body':
            yield active
            active = None
        if kind == 'comment':
            match = MARKER.fullmatch(line)
            reason = match[2].strip() if match else ''
            pending = {rule.strip(): reason for rule in match[1].split(',') if rule.strip() in RULES} if match and reason else {}
        elif kind == 'open':
            if info == 'vue':
                active = {'line': number, 'body': [], 'ignores': pending}
            pending = {}
        elif kind == 'body' and active is not None:
            active['body'].append(line)
        elif kind not in {'close', 'unclosed'} and line.strip():
            pending = {}


def check_frontend_practices(lines, scanner):
    """Check Vue fences only; other JS snippets and raw output are intentionally excluded."""
    findings = []
    for block in vue_blocks(lines, scanner):
        code = '\n'.join(block['body'])
        component = Component(code)

        def emit(rule, local_line, detail, level='ERROR'):
            reason = block['ignores'].get(rule)
            findings.append(('INFO' if reason else level, block['line'] + local_line, rule,
                             f'单块例外：{reason}' if reason else detail))

        rank, previous = {'template': 0, 'script': 1, 'style': 2}, -1
        for part in component.blocks:
            current = rank[part['tag']]
            if current < previous:
                emit('FE201', part['line'], 'Vue组件按template、script、style排列；这是课程约定。局部块无需补齐其他块，但已有块不能倒序')
                break
            previous = current

        for part in component.blocks:
            if part['tag'] != 'script' or part['attrs'].get('lang', 'js') not in {'js', 'ts', 'javascript', 'typescript'}:
                continue
            raw = code[part['start']:part['end']]
            clean = mask_javascript(raw)
            base_line = code[:part['start']].count('\n') + 1
            # Import paths establish that a callable is Axios or a common HTTP client.
            clients, imported_fetch = set(), False
            for match in re.finditer(r'\bimport\s+([\w$*{},\s]+?)\s+from\s*([\'"])([^\'"\n]+)\2', raw):
                if not re.match(r'\bimport\b', clean[match.start():]):
                    continue
                source = match[3]
                binding = match[1].strip()
                # A business API imported under this name is not the browser's fetch.
                names = re.findall(r'(?:^|[,{])\s*([\w$]+)(?:\s+as\s+([\w$]+))?', binding)
                imported_fetch |= any((alias or name) == 'fetch' for name, alias in names)
                imported_fetch |= bool(re.search(r'\*\s+as\s+fetch\b', binding))
                if source != 'axios' and not re.search(r'(?:^|/)(?:request|http|axios)(?:\.[cm]?[jt]s)?$', source):
                    continue
                default = re.match(r'^([\w$]+)(?:\s*,|$)', binding)
                namespace = re.search(r'\*\s+as\s+([\w$]+)', binding)
                alias = re.search(r'\bdefault\s+as\s+([\w$]+)', binding)
                if default or namespace or alias:
                    clients.add((default or namespace or alias)[1])
            calls = {}
            if not imported_fetch:
                for match in re.finditer(r'(?<![\w$.])fetch\s*\(', clean):
                    calls[match.start()] = 'WARN'
            for client in clients:
                for match in re.finditer(r'(?<![\w$.])' + re.escape(client) + r'\s*(?:\(|(?:\?\.|\.)\s*(?:get|post|put|patch|delete|head|options|request)\s*\()', clean):
                    calls[match.start()] = 'ERROR'
            for offset, level in sorted(calls.items()):
                detail = ('页面直接调用已识别的Axios或公共请求实例；业务路径、方法与参数应封装到业务API' if level == 'ERROR' else
                          '发现fetch调用，人工核对是否属于应统一封装的业务请求；静态资源和已有业务函数不要求额外API层，不按URL扩展名判定')
                emit('FE202', base_line + clean[:offset].count('\n'), detail, level)
            for index, line in enumerate(clean.splitlines()):
                if re.search(r'\b[\w$]+\s*(?:\?\.|\.)\s*data\s*(?:\?\.|\.)\s*data\b|\b[\w$]+\s*(?:\?\.|\.)\s*response\s*(?:\?\.|\.)\s*data\s*(?:\?\.|\.)\s*(?:msg|message)\b', line):
                    emit('FE203', base_line + index, '复核页面是否重复解析响应外层或后端错误消息；已统一取data/message的项目应由公共请求文件完成。嵌套业务data或不同契约须按实际含义判断', 'WARN')
    return findings
