"""Narrow checks for Java teaching fences, not a Java parser or framework analyzer."""

import re


RULES = {'JAVA201', 'JAVA202', 'JAVA203'}
MARKER = re.compile(r'^\s*<!-- formal-docs: java-gate-ignore rules="([A-Z0-9, ]+)" reason="([^"\n]+)" -->\s*$')


def mask_java(code):
    """Preserve offsets/newlines while masking comments, chars, strings and text blocks."""
    out, index = list(code), 0
    while index < len(code):
        start = index
        if code.startswith('//', index):
            end = code.find('\n', index)
            index = len(code) if end < 0 else end
        elif code.startswith('/*', index):
            end = code.find('*/', index + 2)
            index = len(code) if end < 0 else end + 2
        elif code.startswith('"""', index):
            index += 3
            while index < len(code):
                if code[index] == '\\':
                    index += 2
                elif code.startswith('"""', index):
                    index += 3
                    break
                else:
                    index += 1
        elif code[index] in '\'"':
            quote = code[index]
            index += 1
            while index < len(code):
                if code[index] == '\\':
                    index += 2
                elif code[index] == quote:
                    index += 1
                    break
                else:
                    index += 1
        else:
            index += 1
            continue
        for position in range(start, min(index, len(code))):
            if code[position] != '\n':
                out[position] = ' '
    return ''.join(out)


def java_blocks(lines, scanner):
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
            if info == 'java':
                active = {'line': number, 'body': [], 'ignores': pending}
            pending = {}
        elif kind == 'body' and active is not None:
            active['body'].append(line)
        elif kind not in {'close', 'unclosed'} and line.strip():
            pending = {}


def check_java_practices(lines, scanner):
    findings = []
    # A field ends in a semicolon; constructors/setter methods do not match.
    field = re.compile(
        r'@(?:[\w$]+\.)*(?:Autowired|Resource)\b(?:\s*\([^()]*\))?\s*'
        r'(?:@[\w$.]+(?:\s*\([^()]*\))?\s*)*'
        r'(?:(?:private|protected|public|static|final|transient|volatile)\s+)*'
        r'[\w$.]+(?:\s*<[^;{}()]*>)?(?:\s*\[\])?\s+[\w$]+\s*(?:=[^;{}]*)?;'
    )
    wrong_status = re.compile(
        r'\bResponseEntity\s*\.\s*ok\s*\(\s*'
        r'(?:\)\s*\.\s*body\s*\(\s*)?'
        r'Response\s*\.\s*error\s*\(\s*[45]\d{2}\s*,'
    )
    bare_error = re.compile(r'\breturn\s+Response\s*\.\s*error\s*\(')
    for block in java_blocks(lines, scanner):
        clean = mask_java('\n'.join(block['body']))
        for rule, pattern, level, detail in [
            ('JAVA201', field, 'WARN', '字段注入可运行；新写必需依赖优先按Spring官方推荐使用构造器，旧项目约定或可选依赖需按实际复核'),
            ('JAVA202', wrong_status, 'ERROR', 'ResponseEntity.ok将明确的4xx/5xx错误正文作为HTTP200返回；按项目真实错误状态约定设置HTTP状态，正文code不会替代HTTP状态'),
            ('JAVA203', bare_error, 'WARN', '直接返回Response.error不自动设置HTTP错误状态；核对ResponseStatus、既有响应对象或统一处理机制，不能仅凭业务码宣称HTTP状态正确'),
        ]:
            for match in pattern.finditer(clean):
                reason = block['ignores'].get(rule)
                findings.append(('INFO' if reason else level,
                                 block['line'] + clean[:match.start()].count('\n') + 1,
                                 rule, f'单块例外：{reason}' if reason else detail))
    return sorted(findings, key=lambda item: item[1])
