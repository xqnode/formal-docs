"""Conservative, non-executing checks for Python examples in Markdown."""

import ast
import re
import textwrap
from collections import Counter


RULES = {
    "PY000": "Python检查覆盖",
    "PY101": "函数内导入",
    "PY102": "多模块导入",
    "PY103": "星号导入",
    "PY104": "导入顺序",
    "PY105": "裸except",
    "PY106": "函数用途docstring",
    "PY107": "模块级常量命名",
    "PD201": "Pydantic2旧API",
    "PD202": "Pydantic2旧配置",
    "SA201": "SQLAlchemy2旧查询",
    "SA202": "SQLAlchemy2旧执行",
    "FA201": "FastAPI旧生命周期",
    "FA202": "HTTPException返回方式",
    "FA203": "接口文档说明",
    "SA203": "只读查询显式回滚",
    "SA204": "写操作缺少异常回滚",
    "LOG201": "异常处理器日志",
    "ERR201": "原始异常响应",
    "ERR202": "业务错误分层",
    "CON201": "先读后写并发复核",
    "SEC201": "动态SQL复核",
    "CX101": "函数圈复杂度",
    "CX102": "函数有效代码行",
    "CX103": "函数控制流嵌套",
}


def name_of(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = name_of(node.value)
        return base + "." + node.attr if base else ""
    return ""


def _module_relative_path(value, canonical):
    while isinstance(value, ast.BinOp) and isinstance(value.op, ast.Div):
        if not isinstance(value.right, ast.Constant) or not isinstance(value.right.value, str):
            return False
        value = value.left
    if not isinstance(value, ast.Attribute) or value.attr != "parent":
        return False
    value = value.value
    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
            and value.func.attr == "resolve" and not value.args and not value.keywords):
        value = value.func.value
    return (isinstance(value, ast.Call) and canonical(value.func) == "pathlib.Path"
            and len(value.args) == 1 and name_of(value.args[0]) == "__file__" and not value.keywords)


def _immutable_literal(value):
    if isinstance(value, ast.Constant):
        return True
    return isinstance(value, ast.Tuple) and all(_immutable_literal(item) for item in value.elts)


def _constant_name_candidates(tree):
    """Nominate explicit constants without guessing intent from module scope alone."""
    bindings = Counter()
    named_bindings = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                      getattr(ast, "pattern", ()))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if any(alias.name == "*" for alias in node.names):
                return
            bindings.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bindings[name_of(node).split(".")[0]] += 1
        elif isinstance(node, named_bindings):
            name = getattr(node, "name", None) or getattr(node, "rest", None)
            if name:
                bindings[name] += 1

    imports = {}

    def canonical(node):
        root, separator, rest = name_of(node).partition(".")
        return imports.get(root, "") + separator + rest if root in imports else ""

    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                name = alias.asname or alias.name
                if bindings[name] == 1:
                    imports[name] = f"{node.module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                name = alias.asname or root
                if bindings[name] == 1:
                    imports[name] = alias.name if alias.asname else root
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if len(targets) != 1 or not isinstance(targets[0], ast.Name):
                continue
            name = targets[0].id
            if bindings[name] != 1 or name == name.upper():
                continue
            if not bindings["__file__"] and _module_relative_path(node.value, canonical):
                yield node, name
            elif isinstance(node, ast.AnnAssign) and _immutable_literal(node.value):
                annotation = node.annotation
                if isinstance(annotation, ast.Subscript):
                    annotation = annotation.value
                if canonical(annotation) in {"typing.Final", "typing_extensions.Final"}:
                    yield node, name


def parse_example(code):
    for source, shift in ((code, 0), (code + "\n    pass", 0),
                          ("def __fragment__(\n" + code + "\n):\n    pass", 1)):
        try:
            return ast.parse(source), shift
        except SyntaxError:
            pass
    return None, 0


def python_blocks(lines, scanner):
    """Keep source lines and local, rule-specific exception reasons."""
    blocks, active, pending = [], None, {}
    file_context, file_level = "", 0
    marker = re.compile(r'^\s*<!-- formal-docs: python-gate-ignore rules="([A-Z0-9, ]+)" reason="([^"\n]+)" -->\s*$')
    for number, line, kind, info in scanner(lines, normalized=True):
        if active is not None and kind != "body":
            active["code"] = textwrap.dedent("\n".join(active.pop("body")))
            blocks.append(active)
            active = None
        if kind == "comment":
            match = marker.fullmatch(line)
            pending = {rule.strip(): match[2].strip() for rule in match[1].split(",")
                       if rule.strip() in RULES} if match and match[2].strip() else {}
        elif kind == "open":
            if info in {"python", "py", "python3"}:
                active = {"line": number, "body": [], "ignores": pending, "path": file_context}
            pending = {}
        elif kind == "body" and active is not None:
            active["body"].append(line)
        elif kind not in {"close", "unclosed"} and line.strip():
            pending = {}
            if kind == "text":
                heading = re.match(r"^\s*(#{1,6})\s+", line)
                file_heading = re.match(r"^\s*(#{1,6})\s+`(app/[\w/]+\.py)`", line)
                if file_heading:
                    file_context, file_level = file_heading[2], len(file_heading[1])
                elif heading and len(heading[1]) <= file_level:
                    file_context, file_level = "", 0
    return blocks


def check_python_practices(lines, scanner, config):
    """Analyze only preceding fragments of the same file; future imports cannot rewrite history."""
    groups, findings, seen = {}, [], set()
    blocks = python_blocks(lines, scanner)
    if not blocks:
        return _check_python_group(lines, scanner, config, [])
    for block in blocks:
        prefix = groups.setdefault(block['path'], [])
        prefix.append(block)
        last = block['line'] + block['code'].count('\n') + 1
        for finding in _check_python_group(lines, scanner, config, prefix):
            if (finding[1] == 0 or block['line'] <= finding[1] <= last) and finding not in seen:
                findings.append(finding)
                seen.add(finding)
    return findings


def _check_python_group(lines, scanner, config, blocks):
    """Return (level, source line, rule, detail); never load user dependencies."""
    findings, imports, parsed, node_imports = [], {}, [], {}
    for original in blocks:
        block = dict(original)
        tree, shift = parse_example(block["code"])
        block.update(tree=tree, shift=shift)
        parsed.append(block)
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    for alias in node.names:
                        imports[alias.asname or alias.name] = node.module + "." + alias.name
            # Earlier class bases keep the imports active at their declaration.
            snapshot = dict(imports)
            node_imports.update({id(node): snapshot for node in ast.walk(tree)})

    def canonical(node):
        value = name_of(node)
        first, separator, rest = value.partition(".")
        return node_imports.get(id(node), imports).get(first, first) + (separator + rest if separator else "")

    text = "\n".join(lines)
    version_config = config.get("python_api_versions", {})
    if not isinstance(version_config, dict):
        findings.append(("ERROR", 0, "Python版本配置", "python_api_versions 必须是对象，取值为 1、2 或 auto"))
        version_config = {}
    versions = {}
    evidence = {
        "pydantic": bool(re.search(r"\bpydantic\s*(?:v\s*)?2(?:\b|\.)", text, re.I))
                    or any(value in {"pydantic.ConfigDict", "pydantic.field_validator", "pydantic.field_serializer", "pydantic.model_validator"} for value in imports.values()),
        "sqlalchemy": bool(re.search(r"\bsqlalchemy\s*(?:v\s*)?2(?:\b|\.)", text, re.I))
                      or any(value in {"sqlalchemy.orm.Mapped", "sqlalchemy.orm.mapped_column", "sqlalchemy.orm.DeclarativeBase"} for value in imports.values()),
    }
    for library in evidence:
        value = version_config.get(library, "auto")
        if isinstance(value, bool) or value not in (1, 2, "auto"):
            findings.append(("ERROR", 0, "Python版本配置", f"{library} 版本仅接受 1、2 或 auto"))
            value = "auto"
        versions[library] = 2 if value == "auto" and evidence[library] else value

    classes = [node for block in parsed if block["tree"] is not None
               for node in ast.walk(block["tree"]) if isinstance(node, ast.ClassDef)]
    models = set()
    for _ in range(len(classes) + 1):
        for cls in classes:
            if any(canonical(base) == "pydantic.BaseModel" or name_of(base) in models for base in cls.bases):
                models.add(cls.name)

    factories = set()
    for block in parsed:
        if block["tree"] is None:
            continue
        for node in ast.walk(block["tree"]):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and canonical(node.value.func) == "sqlalchemy.orm.sessionmaker":
                factories.update(target.id for target in node.targets if isinstance(target, ast.Name))

    def annotation_type(annotation):
        if isinstance(annotation, ast.Subscript):
            if canonical(annotation.value) in {"typing.Annotated", "typing_extensions.Annotated"} or name_of(annotation.value) == "Annotated" and "Annotated" not in imports:
                values = annotation.slice.elts if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
                return annotation_type(values[0])
        if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
            left = annotation_type(annotation.left)
            return annotation_type(annotation.right) if isinstance(annotation.left, ast.Constant) and annotation.left.value is None else left
        return canonical(annotation)

    constructors = {
        "sqlalchemy.orm.Session": "session", "sqlalchemy.ext.asyncio.AsyncSession": "session",
        "sqlalchemy.create_engine": "engine", "fastapi.FastAPI": "app", "fastapi.APIRouter": "app",
        "logging.getLogger": "logger",
    }
    constructors.update({factory: "session" for factory in factories})
    constructors.update({model: "model" for model in models})

    def bindings(nodes, initial=None, inherited_sessions=False):
        result = dict(initial or {})
        for node in nodes:
            if isinstance(node, ast.arg):
                # Every local parameter shadows an inherited module binding.
                result.pop(node.arg, None)
                annotation = annotation_type(node.annotation)
                if annotation in {"sqlalchemy.orm.Session", "sqlalchemy.ext.asyncio.AsyncSession"} or inherited_sessions and annotation in {"Session", "AsyncSession"} and annotation not in imports:
                    result[node.arg] = "session"
                elif annotation in models:
                    result[node.arg] = "model"
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                kind = constructors.get(canonical(node.value.func)) if isinstance(node.value, ast.Call) else result.get(name_of(node.value))
                for target in targets:
                    if isinstance(target, ast.Name):
                        if kind:
                            result[target.id] = kind
                        elif node.value is not None:
                            result.pop(target.id, None)
            elif isinstance(node, ast.withitem) and isinstance(node.context_expr, ast.Call):
                kind = constructors.get(canonical(node.context_expr.func))
                if isinstance(node.context_expr.func, ast.Attribute) and node.context_expr.func.attr == "begin" and name_of(node.context_expr.func.value) in factories:
                    kind = "session"
                if kind and isinstance(node.optional_vars, ast.Name):
                    result[node.optional_vars.id] = kind
        return result

    def local_nodes(function):
        yield from function.args.posonlyargs + function.args.args + function.args.kwonlyargs
        if function.args.vararg:
            yield function.args.vararg
        if function.args.kwarg:
            yield function.args.kwarg
        stack = list(reversed(function.body))
        while stack:
            node = stack.pop()
            yield node
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                stack.extend(reversed(list(ast.iter_child_nodes(node))))

    globals_ = bindings(node for block in parsed if block["tree"] is not None for node in block["tree"].body)
    handlers = {}
    for block in parsed:
        if block["tree"] is not None:
            for node in ast.walk(block["tree"]):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "add_exception_handler" and len(node.args) >= 2):
                    handlers[name_of(node.args[1])] = canonical(node.args[0])

    fastapi_context = bool(re.search(r"\bfastapi\b", text, re.I)) or any(value.startswith("fastapi.") for value in imports.values())
    sqlalchemy_context = any(value.startswith("sqlalchemy.") for value in imports.values())
    declared_globals = {target.id for block in parsed if block["tree"] is not None
                        for node in block["tree"].body if isinstance(node, ast.Assign)
                        for target in node.targets if isinstance(target, ast.Name)}
    route_methods = {"get", "post", "put", "patch", "delete", "head", "options", "trace", "api_route", "add_api_route"}
    http_exceptions = {"fastapi.HTTPException", "fastapi.exceptions.HTTPException", "starlette.exceptions.HTTPException"}
    business_errors = {value for value in imports.values() if value.endswith(".BusinessError")}
    business_errors.update(cls.name for cls in classes if cls.name == "BusinessError")
    # Incremental lessons can inherit BusinessError's import from an earlier lesson.
    business_context = bool(business_errors) or any(
        isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and name_of(node.exc.func) == "BusinessError"
        for block in parsed if block["tree"] is not None for node in ast.walk(block["tree"])
    )
    response_roots = {value for value in imports.values() if value.endswith(".Response")
                      and not value.startswith(("fastapi.", "starlette.", "requests.", "httpx."))}
    response_roots.update(cls.name for cls in classes if cls.name == "Response" and cls.name in models)
    layered_errors = business_context or bool(response_roots)

    def is_business_error(call):
        return (isinstance(call, ast.Call) and (canonical(call.func) in business_errors
                or name_of(call.func) == "BusinessError" and "BusinessError" not in imports and business_context))

    def error_response(call):
        """Return definite/dynamic error kind without executing response helpers."""
        if not isinstance(call, ast.Call):
            return None
        target = canonical(call.func)
        root = target.rsplit(".", 1)[0] if target.endswith(".error") else target
        known = root in response_roots or root == "Response" and "Response" not in imports and business_context
        if not known:
            return None
        if target.endswith(".error"):
            return "error"
        code = next((kw.value for kw in call.keywords if kw.arg == "code"), None)
        if isinstance(code, ast.Constant):
            value = code.value
            if isinstance(value, str) and value.strip().isdigit():
                value = int(value.strip())
            if isinstance(value, int) and not isinstance(value, bool):
                return "error" if value >= 400 else None
            return "dynamic"
        return "dynamic" if code is not None else None

    def route_call(call, block):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or call.func.attr not in route_methods:
            return False
        receiver = name_of(call.func.value)
        if globals_.get(receiver) == "app":
            return True
        # Incremental API blocks inherit the router constructed in an earlier lesson.
        return (receiver in {"app", "router"} and receiver not in declared_globals and receiver not in imports
                and (fastapi_context or block["path"].startswith("app/api/")))

    def check_metadata(call, emit):
        values = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        unknown_expansion = False
        for kw in call.keywords:
            if kw.arg is None:
                if isinstance(kw.value, ast.Dict) and all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in kw.value.keys):
                    values.update({k.value: value for k, value in zip(kw.value.keys, kw.value.values)})
                else:
                    unknown_expansion = True
        if isinstance(values.get("include_in_schema"), ast.Constant) and values["include_in_schema"].value is False:
            return
        missing, dynamic = [], []
        for field in ("summary", "description"):
            value = values.get(field)
            if value is None:
                (dynamic if unknown_expansion else missing).append(field)
            elif isinstance(value, ast.Constant):
                if not isinstance(value.value, str) or not value.value.strip():
                    missing.append(field)
            else:
                dynamic.append(field)
        if missing:
            emit("FA203", call, "路由装饰器必须显式提供非空的 " + "、".join(missing) + "；函数名或文档字符串不替代本课程的显式声明")
        if dynamic:
            emit("FA203", call, "动态配置的 " + "、".join(dynamic) + " 无法静态确认内容，需人工核对 OpenAPI", "WARN")

    def check_transactions(function, block, parents, emit):
        nodes = list(local_nodes(function))
        assignments, statements = {}, {}
        parameters = function.args.posonlyargs + function.args.args + function.args.kwonlyargs
        # A later reassignment must not erase the parameter's earlier Session type.
        initial_scope = bindings(parameters, globals_, inherited_sessions=sqlalchemy_context or block["path"].startswith("app/services/"))
        session_keys = {name for name, kind in initial_scope.items() if kind == "session"}
        async_keys = {arg.arg for arg in parameters
                      if annotation_type(arg.annotation) in {"sqlalchemy.ext.asyncio.AsyncSession", "AsyncSession"}}
        for node in nodes:
            if isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name) and isinstance(node.context_expr, ast.Call):
                expr = node.context_expr
                if (constructors.get(canonical(expr.func)) == "session"
                        or isinstance(expr.func, ast.Attribute) and expr.func.attr == "begin" and name_of(expr.func.value) in factories):
                    session_keys.add(node.optional_vars.id)
            if (isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name)
                    and isinstance(node.context_expr, ast.Call)
                    and canonical(node.context_expr.func) == "sqlalchemy.ext.asyncio.AsyncSession"):
                async_keys.add(node.optional_vars.id)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        statements.setdefault(target.id, []).append(node.value)
                        assignments.setdefault(target.id, []).append(node)
                        if isinstance(node.value, ast.Call):
                            constructor = canonical(node.value.func)
                            if constructors.get(constructor) == "session":
                                session_keys.add((target.id, node.lineno, node.col_offset))
                            if constructor == "sqlalchemy.ext.asyncio.AsyncSession":
                                async_keys.add((target.id, node.lineno, node.col_offset))

        def same_region(assignment, use):
            # An assignment in a different branch is not a proven alias at this use.
            path = {}
            child = use
            while child in parents and child is not function:
                parent = parents[child]
                path[parent] = next((field for field, value in ast.iter_fields(parent)
                                     if value is child or isinstance(value, list) and child in value), None)
                child = parent
            child = assignment
            while child in parents and child is not function:
                parent = parents[child]
                field = next((field for field, value in ast.iter_fields(parent)
                              if value is child or isinstance(value, list) and child in value), None)
                if parent not in path or path[parent] != field:
                    return False
                child = parent
            return True

        def session_key(expr, before=None, seen=frozenset()):
            key = name_of(expr)
            at = before if before is not None else expr
            position = (key, at.lineno, at.col_offset)
            if position in seen:
                return ("uncertain", id(at))
            preceding = [node for node in assignments.get(key, [])
                         if (node.lineno, node.col_offset) < (at.lineno, at.col_offset)]
            if preceding:
                assignment = max(preceding, key=lambda node: (node.lineno, node.col_offset))
                if not same_region(assignment, at):
                    return ("uncertain", id(at))
                if isinstance(assignment.value, ast.Name):
                    return session_key(assignment.value, assignment, seen | {position})
                return (key, assignment.lineno, assignment.col_offset)
            return key

        def session_call(call):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                return False
            key = session_key(call.func.value)
            return (key in session_keys or isinstance(key, tuple) and key[0] == "uncertain"
                    and possible_session(call.func.value))

        def possible_session(expr, before=None, seen=frozenset()):
            name = name_of(expr)
            at = before if before is not None else expr
            position = (name, at.lineno, at.col_offset)
            if position in seen:
                return False
            if name in session_keys:
                return True
            for assignment in assignments.get(name, []):
                if (assignment.lineno, assignment.col_offset) >= (at.lineno, at.col_offset):
                    continue
                value = assignment.value
                if isinstance(value, ast.Call) and constructors.get(canonical(value.func)) == "session":
                    return True
                if isinstance(value, ast.Name) and possible_session(value, assignment, seen | {position}):
                    return True
            return False

        def sql_kind(expr, seen=frozenset()):
            if isinstance(expr, ast.Name):
                if expr.id in seen or expr.id not in statements:
                    return "unknown"
                kinds = {sql_kind(value, seen | {expr.id}) for value in statements[expr.id]}
                return "write" if "write" in kinds else "read" if kinds == {"read"} else "unknown"
            if not isinstance(expr, ast.Call):
                return "unknown"
            constructors_ = {canonical(part.func) for part in ast.walk(expr) if isinstance(part, ast.Call)}
            if constructors_ & {"sqlalchemy.insert", "sqlalchemy.update", "sqlalchemy.delete"}:
                return "write"
            if "sqlalchemy.select" in constructors_:
                return "read"
            if canonical(expr.func) == "sqlalchemy.text" and expr.args and isinstance(expr.args[0], ast.Constant) and isinstance(expr.args[0].value, str):
                command = expr.args[0].value.strip().split(maxsplit=1)
                if command:
                    if command[0].upper() in {"SELECT", "SHOW", "DESCRIBE", "EXPLAIN"}: return "read"
                    if command[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER", "DROP"}: return "write"
            return "unknown"

        def sql_kind_at(expr, before, seen=frozenset()):
            # Risk detection follows simple statement rebinding at the actual call site.
            if isinstance(expr, ast.Name):
                position = (expr.id, before.lineno, before.col_offset)
                preceding = [node for node in assignments.get(expr.id, [])
                             if (node.lineno, node.col_offset) < (before.lineno, before.col_offset)]
                if position in seen or not preceding:
                    return "unknown"
                latest = max(preceding, key=lambda node: (node.lineno, node.col_offset))
                return sql_kind_at(latest.value, latest, seen | {position}) if same_region(latest, before) else "unknown"
            return sql_kind(expr)

        calls = [node for node in nodes if session_call(node)]
        groups = {}
        for call in calls:
            groups.setdefault(session_key(call.func.value), []).append(call)

        def is_rollback(stmt, key):
            if not isinstance(stmt, ast.Expr): return False
            awaited = isinstance(stmt.value, ast.Await)
            call = stmt.value.value if awaited else stmt.value
            return (session_call(call) and call.func.attr == "rollback" and session_key(call.func.value) == key
                    and (key not in async_keys or awaited))

        def cleanup_states(body, key, initial=False):
            # Prove an attempted rollback on all simple branches, including early exits.
            normal, exits, errors = {initial}, set(), set()
            for stmt in body:
                next_states = set()
                for state in normal:
                    if is_rollback(stmt, key):
                        next_states.add(True)
                        errors.add(True)  # The cleanup was attempted even if rollback itself fails.
                    elif isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)): exits.add(state)
                    elif isinstance(stmt, ast.If):
                        for branch in (stmt.body, stmt.orelse):
                            n, e, failures = cleanup_states(branch, key, state)
                            next_states.update(n); exits.update(e); errors.update(failures)
                    elif isinstance(stmt, ast.Try) or type(stmt).__name__ == "TryStar":
                        n, e, exceptional = cleanup_states(stmt.body, key, state)
                        success, success_exits = set(), set(e)
                        else_errors, handler_errors = set(), set()
                        for value in n:
                            bn, be, failures = cleanup_states(stmt.orelse, key, value)
                            success.update(bn); success_exits.update(be)
                            else_errors.update(failures)
                        # Unknown exceptions remain possible unless a general handler catches them.
                        for value in tuple(exceptional):
                            for handler in stmt.handlers:
                                hn, he, failures = cleanup_states(handler.body, key, value)
                                success.update(hn); success_exits.update(he); handler_errors.update(failures)
                        if any(handler.type is None or canonical(handler.type) in {"Exception", "BaseException"} for handler in stmt.handlers):
                            exceptional = set()
                        exceptional.update(else_errors | handler_errors)
                        for value in success:
                            fn, fe, failures = cleanup_states(stmt.finalbody, key, value)
                            next_states.update(fn); exits.update(fe); errors.update(failures)
                        for value in success_exits:
                            fn, fe, failures = cleanup_states(stmt.finalbody, key, value)
                            exits.update(fn | fe); errors.update(failures)
                        for value in exceptional:
                            fn, fe, failures = cleanup_states(stmt.finalbody, key, value)
                            errors.update(fn | failures); exits.update(fe)
                    else:
                        next_states.add(state)
                        # Calls before cleanup can fail; nested finally still gets its chance.
                        if any(isinstance(node, ast.Call) for node in ast.walk(stmt)):
                            errors.add(state)
                normal = next_states
            return normal, exits, errors

        def cleans(body, key):
            normal, exits, errors = cleanup_states(body, key)
            return bool(normal | exits | errors) and all(normal | exits | errors)

        def catches(handler):
            types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            resolved = {canonical(value) for value in types}
            if (sqlalchemy_context or block["path"].startswith("app/services/")):
                resolved = {"sqlalchemy.exc." + value if value in {"SQLAlchemyError", "IntegrityError", "OperationalError", "DBAPIError"} and value not in imports else value for value in resolved}
            broad = handler.type is None or bool(resolved & {"Exception", "BaseException", "sqlalchemy.exc.SQLAlchemyError"})
            relevant = broad or any(value.startswith("sqlalchemy.exc.") for value in resolved)
            return relevant, broad

        def managed_with(node, key):
            if not isinstance(node, (ast.With, ast.AsyncWith)): return False
            for item in node.items:
                expr = item.context_expr
                if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "begin":
                    if session_call(expr) and session_key(expr.func.value) == key: return True
                    if name_of(expr.func.value) in factories and isinstance(item.optional_vars, ast.Name) and session_key(item.optional_vars) == key: return True
            return False

        def commit_is_covered(commit, key):
            child, parent = commit, parents.get(commit)
            while parent is not None and parent is not function:
                if managed_with(parent, key): return True
                if isinstance(parent, ast.Try) or type(parent).__name__ == "TryStar":
                    if child not in parent.finalbody and cleans(parent.finalbody, key): return True
                    if child in parent.body:
                        handlers_ = [(h, catches(h)) for h in parent.handlers]
                        relevant = [h for h, (r, _) in handlers_ if r]
                        broad = any(b for _, (_, b) in handlers_)
                        if broad and all(cleans(h.body, key) for h in relevant): return True
                        for handler in relevant:
                            if not cleans(handler.body, key):
                                # Only an unconditional bare re-raise can safely defer to an outer owner.
                                reraises = handler.body and isinstance(handler.body[-1], ast.Raise) and handler.body[-1].exc is None
                                early_returns = any(isinstance(n, ast.Return) for statement in handler.body for n in ast.walk(statement))
                                if not reraises or early_returns: return False
                child, parent = parent, parents.get(parent)
            return False

        writes = {"add", "add_all", "delete", "merge", "bulk_save_objects", "bulk_insert_mappings", "bulk_update_mappings"}
        for key, operations in groups.items():
            read, write, unknown = False, False, False
            commits, rollbacks = [], []
            read_calls, mutation_nodes = [], []
            for call in operations:
                method = call.func.attr
                if method in {"get", "query"}:
                    read = True
                    read_calls.append(call)
                if method in writes:
                    write = True
                    mutation_nodes.append(call)
                if method in {"execute", "scalar", "scalars"}:
                    statement = call.args[0] if call.args else next((kw.value for kw in call.keywords if kw.arg == "statement"), None)
                    kind = sql_kind(statement)
                    read |= kind == "read"; write |= kind == "write"; unknown |= kind == "unknown"
                    risk_kind = sql_kind_at(statement, call)
                    if risk_kind == "read": read_calls.append(call)
                    if risk_kind == "write": mutation_nodes.append(call)
                if method in {"commit", "flush", "begin", "begin_nested"}: write = True
                if method == "flush": mutation_nodes.append(call)
                if method == "commit": commits.append(call)
                if method == "rollback": rollbacks.append(call)
            # ORM writes can be ordinary attribute assignments rather than Session.add().
            def loaded_object(expr, before, seen=frozenset()):
                name = name_of(expr)
                position = (name, before.lineno, before.col_offset)
                preceding = [assignment for assignment in assignments.get(name, [])
                             if (assignment.lineno, assignment.col_offset) < (before.lineno, before.col_offset)]
                if position in seen or not preceding:
                    return False
                latest = max(preceding, key=lambda item: (item.lineno, item.col_offset))
                if isinstance(latest.value, ast.Name):
                    return loaded_object(latest.value, latest, seen | {position})
                return any(part in read_calls for part in ast.walk(latest.value))

            for node in nodes:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
                if any(isinstance(target, ast.Attribute) and loaded_object(target.value, node) for target in targets):
                    mutation_nodes.append(node)
                elif (isinstance(node, ast.Call) and name_of(node.func) == "setattr" and node.args
                      and isinstance(node.args[0], ast.Name) and loaded_object(node.args[0], node)):
                    mutation_nodes.append(node)
            earlier_reads = [call for call in read_calls if any(
                (call.end_lineno, call.end_col_offset) <= (mutation.end_lineno, mutation.end_col_offset)
                and call is not mutation for mutation in mutation_nodes
            )]
            if earlier_reads:
                emit("CON201", min(earlier_reads, key=lambda call: (call.lineno, call.col_offset)),
                     "同一 Session 中发现先读后写候选；核对并发窗口、数据库约束、冲突响应及教程边界说明。事务、锁或版本号的出现不能自动证明已解决并发", "WARN")
            # Legacy Query.update/delete may write even though Session.query is a read entry point.
            write |= any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"update", "delete"} and isinstance(node.func.value, ast.Call)
                         and any(session_call(inner) and inner.func.attr == "query" and session_key(inner.func.value) == key for inner in ast.walk(node.func.value)) for node in nodes)
            # A helper accepting this session may write; do not infer purity from its name.
            delegated = any(isinstance(node, ast.Call) and not session_call(node)
                            and any(isinstance(arg, ast.Name) and session_key(arg) in session_keys and session_key(arg) == key
                                    for arg in [*node.args, *(kw.value for kw in node.keywords)]) for node in nodes)
            if read and not write and not unknown and not delegated:
                for call in rollbacks:
                    emit("SA203", call, "只读查询不显式 rollback()；记录异常并交给请求级 get_db() 关闭 Session、清理事务和连接")
            elif rollbacks and unknown and not write:
                emit("SA203", rollbacks[0], "execute() 的语句类型无法静态确认，需人工核对读写及 Session 生命周期", "WARN")
            for commit in commits:
                if not commit_is_covered(commit, key):
                    emit("SA204", commit, "本函数提交写操作，但未确认数据库异常路径会回滚同一 Session；保留异常 rollback() 或使用 begin() 事务上下文")

    for block in parsed:
        suppressed = set()

        def emit(rule, node, detail, level="ERROR"):
            if rule in block["ignores"]:
                suppressed.add(rule)
            else:
                findings.append((level, block["line"] + node.lineno - block["shift"],
                                 rule + ":" + RULES[rule], detail))

        tree = block["tree"]
        if tree is None:
            # Python fences are code, not natural-language pseudocode. Known partial
            # signatures are repaired by parse_example; other fragments need context.
            emit("PY000", ast.Constant(value=None, lineno=0), "片段无法静态解析；补全上下文，语法示意改用 text，故障/对照例须逐规则标注原因")
        else:
            for node, name in _constant_name_candidates(tree):
                suggestion = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).upper()
                emit("PY107", node, f"模块级常量 `{name}` 建议用全大写下划线命名，如 `{suggestion}`", "WARN")
            parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

            def ancestor(node, types):
                current = parents.get(node)
                while current is not None:
                    if isinstance(current, types):
                        return current
                    current = parents.get(current)
                return None

            def error_layer(function):
                if function is None:
                    return None
                if function.name in handlers or any(
                    isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "exception_handler"
                    for d in function.decorator_list
                ):
                    return "handler"
                if any(route_call(d, block) for d in function.decorator_list) or block["path"].startswith("app/api/"):
                    return "api"
                return "business" if block["path"].startswith("app/") else None

            def check_sql_text(call):
                if canonical(call.func) != "sqlalchemy.text":
                    return
                function = ancestor(call, (ast.FunctionDef, ast.AsyncFunctionDef))
                root = name_of(call.func).split(".")[0]
                parameters = function.args.posonlyargs + function.args.args + function.args.kwonlyargs if function else []
                scope_function = function
                while scope_function is not None:
                    local = list(local_nodes(scope_function))
                    if any(isinstance(node, ast.Global) and root in node.names for node in local):
                        break
                    args = scope_function.args.posonlyargs + scope_function.args.args + scope_function.args.kwonlyargs
                    if any(arg.arg == root for arg in args) or any(
                        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == root
                        or isinstance(node, (ast.Assign, ast.AnnAssign)) and any(
                            isinstance(target, ast.Name) and target.id == root
                            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])) for node in local
                    ):
                        return
                    scope_function = ancestor(scope_function, (ast.FunctionDef, ast.AsyncFunctionDef))
                module_nodes = [node for node in ast.walk(tree)
                                if ancestor(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)) is None]
                if any((node.end_lineno, node.end_col_offset) <= (call.lineno, call.col_offset) and (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == root
                    or isinstance(node, (ast.Assign, ast.AnnAssign)) and any(
                        isinstance(target, ast.Name) and target.id == root
                        for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))
                ) for node in module_nodes if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign))):
                    return  # Module assignments take effect after the RHS, not before it.
                candidates = (list(local_nodes(function)) if function else []) + module_nodes

                def literal_sql(expr, before, seen=frozenset()):
                    if isinstance(expr, ast.Constant):
                        return isinstance(expr.value, str)
                    if isinstance(expr, ast.JoinedStr):
                        return not any(isinstance(part, ast.FormattedValue) for part in expr.values)
                    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
                        return literal_sql(expr.left, before, seen) and literal_sql(expr.right, before, seen)
                    if isinstance(expr, ast.Name):
                        position = (expr.id, before.lineno, before.col_offset)
                        if position in seen or any(arg.arg == expr.id for arg in parameters):
                            return False
                        assignments = [node for node in candidates if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                                       and any(isinstance(target, ast.Name) and target.id == expr.id
                                               for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))
                                       and (node.lineno, node.col_offset) < (before.lineno, before.col_offset)]
                        if not assignments:
                            return False
                        latest = max(assignments, key=lambda node: (node.lineno, node.col_offset))
                        # Branch assignments are uncertain; do not certify them as a safe constant.
                        parent = parents.get(latest)
                        if isinstance(latest, ast.AugAssign) or parent not in {tree, function}:
                            return False
                        return literal_sql(latest.value, latest, seen | {position})
                    return False

                sql = call.args[0] if call.args else next((kw.value for kw in call.keywords if kw.arg == "text"), None)
                if sql is not None and not literal_sql(sql, call):
                    emit("SEC201", call, "SQLAlchemy text() 使用非静态 SQL；核对外部输入是否通过绑定参数传值，动态表名/列名是否限制为可信允许列表。此提示不等于已证实 SQL 注入", "WARN")

            executable = False
            for node in tree.body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    if executable:
                        emit("PY104", node, "模块导入应位于文档字符串之后、全局赋值和其他代码之前；增量导入需单独展示")
                elif not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
                    # PEP 8 permits module dunder declarations before imports.
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
                    dunder = bool(targets) and all(isinstance(t, ast.Name) and t.id.startswith("__") and t.id.endswith("__") for t in targets)
                    if not dunder:
                        executable = True
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    check_sql_text(node)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for decorator in node.decorator_list:
                        if route_call(decorator, block): check_metadata(decorator, emit)
                    check_transactions(node, block, parents, emit)
                if layered_errors and isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                    layer = error_layer(ancestor(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
                    if layer == "business" and canonical(node.exc.func) in http_exceptions:
                        emit("ERR202", node, "Service 等非 API 业务层使用 BusinessError；HTTPException 由 API 层抛出")
                    elif layer == "api" and is_business_error(node.exc):
                        emit("ERR202", node, "API 层直接判断的业务失败使用 raise HTTPException(status_code=..., detail=...)；BusinessError 由非 API 业务层抛出")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_api_route" and route_call(node, block):
                    check_metadata(node, emit)
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    if ancestor(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                        emit("PY101", node, "导入放到模块顶部；已确认的循环依赖例外须标注具体原因")
                    if isinstance(node, ast.Import) and len(node.names) > 1:
                        emit("PY102", node, "import 每行导入一个模块；from 模块 import 多个名字可以保留")
                    if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
                        emit("PY103", node, "避免星号导入；明确列出名称，公开 API 重导出例外须说明原因")
                    if versions["pydantic"] == 2 and isinstance(node, ast.ImportFrom) and node.module == "pydantic":
                        if any(alias.name in {"validator", "root_validator"} for alias in node.names):
                            emit("PD201", node, "Pydantic 2 使用 field_validator / model_validator；迁移需验证语义，不能只替换名字")
                if isinstance(node, ast.ExceptHandler) and node.type is None:
                    emit("PY105", node, "避免裸 except；仅捕获需要处理的异常，正常程序错误兜底用 Exception，清理用 finally")
                if isinstance(node, ast.ClassDef) and node.name == "Config":
                    parent = parents.get(node)
                    if versions["pydantic"] == 2 and isinstance(parent, ast.ClassDef) and parent.name in models:
                        emit("PD202", node, "Pydantic 2 模型配置使用 model_config / ConfigDict；orm_mode 改为 from_attributes")
                if versions["pydantic"] == 2:
                    if isinstance(node, ast.Call) and canonical(node.func) == "pydantic.ConfigDict" and any(kw.arg == "orm_mode" for kw in node.keywords):
                        emit("PD202", node, "ConfigDict 中使用 from_attributes，不使用旧配置名 orm_mode")
                    if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "model_config" for target in node.targets) and isinstance(node.value, ast.Dict):
                        parent = parents.get(node)
                        if isinstance(parent, ast.ClassDef) and parent.name in models and any(isinstance(key, ast.Constant) and key.value == "orm_mode" for key in node.value.keys):
                            emit("PD202", node, "model_config 中使用 from_attributes，不使用旧配置名 orm_mode")
                if isinstance(node, ast.Return) and node.value is not None:
                    function = ancestor(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    if function is not None:
                        is_route = any(route_call(d, block) for d in function.decorator_list)
                        handled = handlers.get(function.name)
                        for decorator in function.decorator_list:
                            if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                                if decorator.func.attr in {"get", "post", "put", "patch", "delete", "options", "head", "api_route"} and globals_.get(name_of(decorator.func.value)) == "app":
                                    is_route = True
                                if decorator.func.attr == "exception_handler" and decorator.args:
                                    handled = canonical(decorator.args[0])
                        if is_route and isinstance(node.value, ast.Call) and canonical(node.value.func) in http_exceptions:
                            emit("FA202", node, "路由中的 HTTPException 应使用 raise 抛出，不能 return 为普通返回对象")
                        if layered_errors:
                            layer = error_layer(function)
                            response_kind = error_response(node.value)
                            if layer in {"api", "business"} and response_kind:
                                if response_kind == "dynamic":
                                    emit("ERR202", node, "动态 Response.code 无法静态确认成功或失败；人工核对错误分层及真实 HTTP 状态码", "WARN")
                                else:
                                    detail = ("API 层业务失败应 raise HTTPException；仅 return Response(code=错误码, ...) 不会设置真实 HTTP 状态码"
                                              if layer == "api" else "非 API 业务层应 raise BusinessError，由全局处理器生成统一错误响应")
                                    emit("ERR202", node, detail)
                        if handled in {"Exception", "BaseException", "sqlalchemy.exc.SQLAlchemyError"}:
                            args = function.args.posonlyargs + function.args.args
                            exc_names = {args[1].arg} if len(args) == 2 else set()
                            if any(isinstance(part, ast.Call) and name_of(part.func) in {"str", "repr"} and part.args and isinstance(part.args[0], ast.Name) and part.args[0].id in exc_names for part in ast.walk(node.value)):
                                emit("ERR201", node, "未知故障或数据库故障处理器不能把原始异常文本放进响应；返回公开提示并在服务端记录堆栈")
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                function = ancestor(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                scope = bindings(local_nodes(function), globals_) if function else globals_
                receiver = node.func.value
                kind = scope.get(name_of(receiver))
                method = node.func.attr
                if versions["pydantic"] == 2 and (kind == "model" or name_of(receiver) in models):
                    replacements = {"dict": "model_dump", "json": "model_dump_json", "parse_obj": "model_validate", "parse_raw": "model_validate_json", "from_orm": "model_validate + from_attributes=True", "copy": "model_copy", "schema": "model_json_schema"}
                    if method in replacements:
                        emit("PD201", node, f"Pydantic 2 使用 {replacements[method]}；不要沿用 {method}()")
                if versions["sqlalchemy"] == 2 and kind == "session" and method == "query":
                    emit("SA201", node, "Session.query() 属于旧式 API；用 select() 配合 Session.execute/scalars/scalar，按主键查询用 Session.get()")
                if versions["sqlalchemy"] == 2 and kind == "engine" and method == "execute":
                    emit("SA202", node, "SQLAlchemy 2 不再使用 Engine.execute()；通过 Connection 或 Session 执行，并明确事务范围")
                if kind == "app" and method == "on_event":
                    emit("FA201", node, "已有启动/关闭逻辑使用 FastAPI lifespan；不要新增 on_event，迁移时保留资源清理行为")
                if isinstance(function, ast.FunctionDef) and kind == "logger" and method == "exception":
                    handled = handlers.get(function.name)
                    for decorator in function.decorator_list:
                        if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) and decorator.func.attr == "exception_handler" and decorator.args:
                            handled = canonical(decorator.args[0])
                    if handled and not ancestor(node, (ast.ExceptHandler,)):
                        values = {kw.arg: kw.value for kw in node.keywords}
                        explicit = values.get("exc_info")
                        if explicit is None or isinstance(explicit, ast.Constant):
                            emit("LOG201", node, "回调异常处理器不在原 except 上下文中；使用 logger.error(..., exc_info=exc) 显式传入收到的异常")
        for rule in sorted(suppressed):
            findings.append(("INFO", block["line"], "Python规则豁免", rule + ": " + block["ignores"][rule]))
    return findings
