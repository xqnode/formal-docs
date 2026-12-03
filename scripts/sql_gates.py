"""Static checks for explicit MySQL and PostgreSQL DDL; never connect to a database."""

import re
from dataclasses import dataclass


RULES = {'SQL201', 'SQL202', 'SQL203', 'SQL204'}
CONSTRAINTS = {'PRIMARY', 'KEY', 'INDEX', 'UNIQUE', 'CONSTRAINT', 'FOREIGN', 'CHECK', 'FULLTEXT', 'SPATIAL'}
PG_CONSTRAINTS = {'PRIMARY', 'UNIQUE', 'CONSTRAINT', 'FOREIGN', 'CHECK', 'EXCLUDE'}
PG_FENCES = {'postgresql', 'postgres', 'pgsql'}
CHINESE = re.compile(r'[\u3400-\u9fff\U00020000-\U0002fa1f]')
IGNORE = re.compile(r'^\s*<!-- formal-docs: sql-gate-ignore rules="([A-Z0-9, ]+)" reason="([^"\n]+)" -->\s*$')
DIALECT = re.compile(r'^\s*<!-- formal-docs: sql-dialect="(mysql|postgresql|sqlite|sqlserver|oracle)" reason="([^"\n]+)" -->\s*$')


@dataclass
class Token:
    kind: str
    value: str
    offset: int


def tokens(code, dialect='mysql'):
    """Keep quoted values atomic, including commas, semicolons and comment-like text."""
    result, index = [], 0
    is_pg = dialect == 'postgresql'
    while index < len(code):
        start = index
        if code[index].isspace():
            index += 1
        elif (not is_pg and code[index] == '#') or (
            code.startswith('--', index) and (is_pg or index + 2 == len(code) or code[index + 2].isspace())
        ):
            end = code.find('\n', index)
            index = len(code) if end < 0 else end
        elif code.startswith('/*', index):
            end = code.find('*/', index + 2)
            index = len(code) if end < 0 else end + 2
        elif code[index] in "'\"`":
            quote, value = code[index], []
            index += 1
            closed = False
            while index < len(code):
                if not is_pg and code[index] == '\\' and index + 1 < len(code):
                    value.append(code[index + 1])
                    index += 2
                elif code[index] == quote:
                    index += 1
                    if index < len(code) and code[index] == quote:
                        value.append(quote)
                        index += 1
                    else:
                        closed = True
                        break
                else:
                    value.append(code[index])
                    index += 1
            is_ident = quote == '`' or (is_pg and quote == '"')
            result.append(Token(('identifier' if is_ident else 'string') if closed else 'unfinished', ''.join(value), start))
        else:
            word = re.match(r'[\w$]+', code[index:])
            if word:
                index += word.end()
                result.append(Token('word', word[0], start))
            else:
                result.append(Token('symbol', code[index], start))
                index += 1
    return result


def is_word(token, value):
    return token.kind == 'word' and token.value.upper() == value


def split_top(items, delimiter=','):
    groups, current, depth = [], [], 0
    for token in items:
        if token.kind == 'symbol':
            depth += (token.value == '(') - (token.value == ')')
            if token.value == delimiter and depth == 0:
                if current:
                    groups.append(current)
                current = []
                continue
        current.append(token)
    if current:
        groups.append(current)
    return groups


def top_level(items):
    result, depth = [], 0
    for token in items:
        if token.kind == 'symbol' and token.value in {'(', ')'}:
            depth += 1 if token.value == '(' else -1
        elif depth == 0:
            result.append(token)
    return result


def option_values(items, option):
    items = top_level(items)
    result = []
    for index, token in enumerate(items):
        end = index + 1
        if option == 'charset' and is_word(token, 'CHARACTER') and end < len(items) and is_word(items[end], 'SET'):
            end += 1
        elif not is_word(token, 'CHARSET' if option == 'charset' else option.upper()):
            continue
        if end < len(items) and items[end].value == '=' and items[end].kind == 'symbol':
            end += 1
        if end < len(items):
            result.append(items[end])
    return result


def sql_blocks(lines, scanner):
    active, ignores, dialect = None, {}, 'mysql'
    for number, line, kind, info in scanner(lines, normalized=True):
        if active is not None and kind != 'body':
            yield active
            active = None
        if kind == 'comment':
            ignore, db = IGNORE.fullmatch(line), DIALECT.fullmatch(line)
            if ignore and ignore[2].strip():
                ignores = {r.strip(): ignore[2].strip() for r in ignore[1].split(',') if r.strip() in RULES}
            elif db and db[2].strip():
                dialect = db[1]
            else:
                ignores, dialect = {}, 'mysql'
        elif kind == 'open':
            target_dialect = None
            if info == 'mysql':
                target_dialect = 'mysql'
            elif info in PG_FENCES:
                target_dialect = 'postgresql'
            elif info == 'sql' and dialect in {'mysql', 'postgresql'}:
                target_dialect = dialect
            if target_dialect is not None:
                active = {'line': number, 'body': [], 'ignores': ignores, 'dialect': target_dialect}
            ignores, dialect = {}, 'mysql'
        elif kind == 'body' and active is not None:
            active['body'].append(line)
        elif kind not in {'close', 'unclosed'} and line.strip():
            ignores, dialect = {}, 'mysql'


def _pg_ident_parts(statement, start):
    """Parse dotted identifier sequence (e.g. schema.table or schema.table.col)."""
    parts, index = [], start
    while index < len(statement) and statement[index].kind in {'word', 'identifier'}:
        parts.append(statement[index].value.lower())
        index += 1
        if index < len(statement) and statement[index].kind == 'symbol' and statement[index].value == '.':
            index += 1
        else:
            break
    return parts, index


def _pg_norm_table(parts):
    if len(parts) == 1:
        return ('public', parts[0])
    if len(parts) >= 2:
        return (parts[-2], parts[-1])
    return None


def _check_postgresql_block(code, emit):
    statements = split_top(tokens(code, dialect='postgresql'), ';')
    table_comments = {}
    column_comments = {}
    checked_tables = set()
    checked_columns = set()

    for statement in statements:
        if len(statement) < 6 or not (is_word(statement[0], 'COMMENT') and is_word(statement[1], 'ON')):
            continue
        if is_word(statement[2], 'TABLE'):
            parts, idx = _pg_ident_parts(statement, 3)
            key = _pg_norm_table(parts)
            if key and idx + 1 < len(statement) and is_word(statement[idx], 'IS'):
                val = statement[idx + 1]
                valid = val.kind == 'string' and bool(CHINESE.search(val.value))
                table_comments[key] = (valid, val)
        elif is_word(statement[2], 'COLUMN'):
            parts, idx = _pg_ident_parts(statement, 3)
            if len(parts) >= 2 and idx + 1 < len(statement) and is_word(statement[idx], 'IS'):
                table_key = _pg_norm_table(parts[:-1])
                col_key = (*table_key, parts[-1])
                val = statement[idx + 1]
                valid = val.kind == 'string' and bool(CHINESE.search(val.value))
                column_comments[col_key] = (valid, val)

    for statement in statements:
        if not statement or not (is_word(statement[0], 'CREATE') or is_word(statement[0], 'ALTER')):
            continue
        create, index = is_word(statement[0], 'CREATE'), 1
        if create:
            while index < len(statement) and any(is_word(statement[index], w) for w in ['TEMPORARY', 'TEMP', 'UNLOGGED']):
                index += 1
        if index >= len(statement) or not is_word(statement[index], 'TABLE'):
            continue
        index += 1
        if create:
            while index < len(statement) and any(is_word(statement[index], w) for w in ['IF', 'NOT', 'EXISTS']):
                index += 1
        else:
            while index < len(statement) and any(is_word(statement[index], w) for w in ['IF', 'EXISTS', 'ONLY']):
                index += 1
        parts, index = _pg_ident_parts(statement, index)
        table_key = _pg_norm_table(parts)
        if not table_key:
            continue
        rest = statement[index:]
        if not rest:
            emit('SQL204', statement[0], 'DDL缺少可核对的显式表结构，需人工核对完整语句', 'WARN')
            continue
        if create:
            if rest[0].value != '(' or rest[0].kind != 'symbol':
                emit('SQL204', statement[0], 'CREATE TABLE AS SELECT 等间接结构需人工核对最终表/字段中文注释，不能仅据静态检查宣称符合规范', 'WARN')
                continue
            depth, close = 0, None
            for position, token in enumerate(rest):
                if token.kind == 'symbol':
                    depth += (token.value == '(') - (token.value == ')')
                if depth == 0:
                    close = position
                    break
            if close is None:
                emit('SQL204', rest[0], '表结构括号未闭合，需核对完整DDL', 'WARN')
                continue
            checked_tables.add(table_key)
            tc = table_comments.get(table_key)
            if not tc or not tc[0]:
                emit('SQL201', statement[0], 'PostgreSQL 建表必须配套 COMMENT ON TABLE 保存有业务含义的中文注释；SQL 行注释不能替代表注释')
            for part in split_top(rest[1:close]):
                if not part:
                    continue
                if part[0].kind == 'word' and part[0].value.upper() == 'LIKE':
                    emit('SQL204', part[0], 'CREATE TABLE (LIKE ...) 间接结构需人工核对最终表/字段中文注释', 'WARN')
                    continue
                if part[0].kind == 'word' and part[0].value.upper() in PG_CONSTRAINTS:
                    continue
                if part[0].kind not in {'word', 'identifier'}:
                    continue
                col_key = (*table_key, part[0].value.lower())
                checked_columns.add(col_key)
                cc = column_comments.get(col_key)
                if not cc or not cc[0]:
                    emit('SQL202', part[0], 'PostgreSQL 字段必须配套 COMMENT ON COLUMN 保存中文说明，包括主键、数字、时间及生成列；SQL 行注释或默认值不算字段注释')
        else:
            for part in split_top(rest):
                if not part or not is_word(part[0], 'ADD'):
                    continue
                spec = part[1:]
                if not spec:
                    continue
                if spec[0].kind == 'word' and spec[0].value.upper() in PG_CONSTRAINTS:
                    continue
                if is_word(spec[0], 'COLUMN'):
                    spec = spec[1:]
                while spec and any(is_word(spec[0], w) for w in ['IF', 'NOT', 'EXISTS']):
                    spec = spec[1:]
                if not spec or spec[0].kind not in {'word', 'identifier'}:
                    continue
                col_key = (*table_key, spec[0].value.lower())
                checked_columns.add(col_key)
                cc = column_comments.get(col_key)
                if not cc or not cc[0]:
                    emit('SQL202', part[0], 'PostgreSQL 新增字段必须配套 COMMENT ON COLUMN 保存中文说明；SQL 行注释或默认值不算字段注释')

    for key, (valid, token) in table_comments.items():
        if key not in checked_tables and not valid:
            emit('SQL201', token, 'PostgreSQL 表注释必须通过 COMMENT ON TABLE 保存有业务含义的中文说明')
    for key, (valid, token) in column_comments.items():
        if key not in checked_columns and not valid:
            emit('SQL202', token, 'PostgreSQL 字段注释必须通过 COMMENT ON COLUMN 保存有业务含义的中文说明')


def check_sql_practices(lines, scanner):
    findings = []
    for block in sql_blocks(lines, scanner):
        code = '\n'.join(block['body'])

        def emit(rule, token, detail, level='ERROR'):
            reason = block['ignores'].get(rule)
            findings.append(('INFO' if reason else level, block['line'] + code[:token.offset].count('\n') + 1,
                             rule, f'单块例外：{reason}' if reason else detail))

        if block.get('dialect') == 'postgresql':
            _check_postgresql_block(code, emit)
            continue

        def comment(items, table=False):
            values = option_values(items, 'comment')
            if not values or not all(v.kind == 'string' and CHINESE.search(v.value) for v in values):
                emit('SQL201' if table else 'SQL202', items[0],
                     '表必须通过COMMENT保存有业务含义的中文注释；SQL行注释或索引注释不能替代表注释' if table else
                     '字段必须通过COMMENT保存中文说明，包括主键、数字、时间及生成列；SQL行注释或默认字符串不算字段注释')

        def encoding(items, required=False):
            charsets, collations = option_values(items, 'charset'), option_values(items, 'collate')
            if ((required and (not charsets or not collations)) or (charsets and not collations) or
                    any(t.value.lower() != 'utf8mb4' for t in charsets) or
                    any(t.value.lower() != 'utf8mb4_unicode_ci' for t in collations)):
                emit('SQL203', items[0], '字符集使用utf8mb4，排序规则使用utf8mb4_unicode_ci；新建库/表显式声明两者，字段的显式覆盖也必须一致')

        def column(items):
            if not items or (items[0].kind == 'word' and items[0].value.upper() in CONSTRAINTS):
                return
            comment(items)
            encoding(items)
            # These MySQL text-type shorthands override table defaults implicitly.
            attributes = top_level(items[1:])
            text_types = {'CHAR', 'CHARACTER', 'VARCHAR', 'TINYTEXT', 'TEXT', 'MEDIUMTEXT', 'LONGTEXT', 'ENUM', 'SET'}
            national = attributes and attributes[0].kind == 'word' and attributes[0].value.upper() in {'NCHAR', 'NVARCHAR', 'NATIONAL'}
            flags = {t.value.upper() for t in attributes[1:] if t.kind == 'word'}
            explicit_charset, explicit_collation = option_values(items, 'charset'), option_values(items, 'collate')
            shorthand = (attributes and attributes[0].kind == 'word' and attributes[0].value.upper() in text_types
                         and (('BINARY' in flags and not explicit_collation) or
                              flags & {'ASCII', 'UNICODE'} and not explicit_charset and not explicit_collation))
            if national or shorthand:
                emit('SQL203', items[0], 'NCHAR/NATIONAL、ASCII、UNICODE或文本列BINARY属性会隐式改写字符集/排序规则；使用明确的utf8mb4与utf8mb4_unicode_ci。真正的BINARY/VARBINARY/BLOB类型不据此拦截')

        for statement in split_top(tokens(code), ';'):
            if not statement or not (is_word(statement[0], 'CREATE') or is_word(statement[0], 'ALTER')):
                continue
            create, index = is_word(statement[0], 'CREATE'), 1
            if index < len(statement) and is_word(statement[index], 'TEMPORARY'):
                index += 1
            if index >= len(statement) or statement[index].value.upper() not in {'TABLE', 'DATABASE', 'SCHEMA'}:
                continue
            table = is_word(statement[index], 'TABLE')
            index += 1
            while index < len(statement) and any(is_word(statement[index], word) for word in ['IF', 'NOT', 'EXISTS']):
                index += 1
            index += 1  # Database/table identifier.
            while index + 1 < len(statement) and statement[index].value == '.':
                index += 2
            rest = statement[index:]
            if not rest:
                if not table:
                    encoding(statement, required=True)
                else:
                    emit('SQL204', statement[0], 'DDL缺少可核对的显式表结构，需人工核对完整语句', 'WARN')
                continue
            if not table:
                encoding(rest, required=True)
            elif create:
                if rest[0].value != '(' or rest[0].kind != 'symbol':
                    emit('SQL204', statement[0], 'CREATE TABLE LIKE/AS SELECT等间接结构需人工核对最终表/字段中文注释及字符集，不能仅据静态检查宣称符合规范', 'WARN')
                    continue
                depth, close = 0, None
                for position, token in enumerate(rest):
                    if token.kind == 'symbol':
                        depth += (token.value == '(') - (token.value == ')')
                    if depth == 0:
                        close = position
                        break
                if close is None:
                    emit('SQL204', rest[0], '表结构括号未闭合，需核对完整DDL', 'WARN')
                    continue
                for part in split_top(rest[1:close]):
                    column(part)
                options = rest[close + 1:]
                comment(options or [statement[0]], table=True)
                encoding(options or [statement[0]], required=True)
            else:
                table_encoding = []
                for part in split_top(rest):
                    if not part:
                        continue
                    if any(is_word(part[0], word) for word in ['ADD', 'MODIFY', 'CHANGE']):
                        spec = part[1:]
                        if spec and is_word(spec[0], 'COLUMN'):
                            spec = spec[1:]
                        if spec and spec[0].value == '(' and spec[-1].value == ')':
                            for field in split_top(spec[1:-1]):
                                column(field)
                        else:
                            column(spec)
                    elif is_word(part[0], 'COMMENT'):
                        comment(part, table=True)
                    elif option_values(part, 'charset') or option_values(part, 'collate'):
                        table_encoding.extend(part)
                # MySQL permits comma-separated table options in the same ALTER.
                if table_encoding:
                    encoding(table_encoding, required=True)
    return sorted(findings, key=lambda item: item[1])
