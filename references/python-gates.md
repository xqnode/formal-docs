# Python 与框架代码的机械闸门

写作、修改和审查交付前，对当前文档运行 `python scripts/check_notes.py 文件.md`。检测到 ERROR 时退出码为1；只读审查报告问题，不自动改正文。规则只静态解析 Python 围栏，不运行文档代码、不连接数据库、不安装依赖。

## 已实现的检查

以下规则默认启用。官方推荐与本技能的更严格约定分别标明；旧 API 受支持不代表主线应继续采用，报错也不表示该 API 已被删除。

| 规则 | 拦截条件与建议 | 依据及限制 |
| --- | --- | --- |
| FastAPI参数声明 | 默认值位置使用 `Query`、`Path`、`Depends`、`Body`、`Header`、`Cookie`、`File`、`Form`、`Security`；改用 `Annotated`，默认值写在参数的 `=` 后 | [FastAPI 参数声明官方推荐](https://fastapi.tiangolo.com/tutorial/query-params-str-validations/)；`Annotated` 内再次设置 `default` 也报错 |
| PY000 | Python 围栏无法解析；补全代码或明确它只是语法示意 | 本技能要求区分可运行代码与示意；支持补全仅缺函数体的签名及参数声明片段，无法补全的故障示例须标注例外 |
| PY101 | 函数内导入；移到模块顶部 | 本技能比 [PEP 8 的导入建议](https://peps.python.org/pep-0008/#imports)更严格；仅已确认循环依赖且写明关系时允许例外 |
| PY102 | `import os, sys` 等一行导入多个模块 | PEP 8；`from os import path, name` 不报错 |
| PY103 | `from module import *` | PEP 8；公开 API 重导出例外需要说明原因 |
| PY104 | 同一个代码块内，在全局赋值、函数定义或其他代码之后才写模块导入 | PEP 8；模块文档字符串和 `__all__` 等 dunder 声明不阻断导入。分步展示的新增导入单独放块，不按整篇代码块顺序判断 |
| PY105 | 裸 `except:` | [PEP 8 异常捕获建议](https://peps.python.org/pep-0008/#programming-recommendations)；捕获具体异常，普通兜底使用 `Exception`，资源清理使用 `finally`；需要捕获退出信号后重抛的示例可解释后豁免 |
| PY106 | 完整自定义函数或 `async def` 缺少非空用途 docstring，或未使用三双引号 | 作者确定的教程约定；用途说明放在函数体首条语句，不能由 `#`、`summary` 或 `description` 代替。定义与边界见下方「函数用途 docstring」 |
| PY107（WARN） | 可确认的模块级常量用了小写或混合大小写 | [PEP 8 常量命名](https://peps.python.org/pep-0008/#constants)。只看同一 Python 围栏中有明确导入依据、未发现重绑定的固定模块相对路径，或用 `Final` 标注的不可变字面值。普通模块级实例、运行时配置和有歧义的名称交人工判断 |
| PD201 | 已确认 Pydantic 2，且已知模型或模型实例使用 `dict/json/parse_obj/parse_raw/from_orm/copy/schema`；或从 `pydantic` 导入旧验证装饰器 | [Pydantic 2 迁移指南](https://docs.pydantic.dev/latest/migration/)；提示对应新 API，不自动改写验证器语义，不因任意对象有同名方法就报错 |
| PD202 | Pydantic 2 模型仍定义内部 `class Config` | 同上；使用 `model_config`，ORM 属性读取使用 `from_attributes`；显式的 `pydantic.v1` 兼容模型不报错 |
| SA201 | 已确认 SQLAlchemy 2 的 Session 对象调用 `query()` | [SQLAlchemy 2 ORM 迁移指南](https://docs.sqlalchemy.org/en/20/changelog/migration_20.html#orm-usage)；使用 `select()` 和 Session 查询方法，按主键查找用 `Session.get()`；其他对象的 `query()` 不报错 |
| SA202 | 已确认 SQLAlchemy 2，由 `create_engine()` 得到的 Engine 调用 `execute()` | 同上；通过 Connection 或 Session 执行并明确事务范围，不把所有 `execute()` 都当作错误 |
| FA201 | 已知 FastAPI/APIRouter 对象调用 `on_event()` | [FastAPI 生命周期官方推荐](https://fastapi.tiangolo.com/advanced/events/)；已有生命周期管理改用 `lifespan`，不要求原本没有生命周期需求的示例增加该机制 |
| FA202 | 已知 FastAPI 路由直接 `return HTTPException(...)` | [FastAPI 异常官方说明](https://fastapi.tiangolo.com/tutorial/handling-errors/)；应使用 `raise`，普通异常工厂函数不按路由处理 |
| FA203 | 业务 HTTP 路由缺少显式、非空字符串 `summary` 或 `description`，或设置为空值 | 作者确定的课程约定；[FastAPI 接口配置](https://fastapi.tiangolo.com/tutorial/path-operation-configuration/)支持这些字段，但框架不强制二者必填。函数名、文档字符串不能替代本课程的显式声明；`include_in_schema=False` 的隐藏接口除外 |
| SA203 | 已识别的只读查询函数显式调用 Session 的 `rollback()` | 作者确定的请求级 Session 约定；查询异常可记录并重抛，由 `get_db()` 关闭 Session、清理事务和连接。不代表查询没有事务；不改变新增、修改、删除的异常回滚 |
| SA204 | 本函数调用 Session 的 `commit()`，但数据库异常路径缺少同一 Session 的回滚保护 | 作者确定的写操作约定；保留 `except SQLAlchemyError: db.rollback(); raise` 等异常处理，或使用具有自动回滚语义的 `with/async with db.begin()`。依据：[SQLAlchemy 事务上下文](https://docs.sqlalchemy.org/en/20/orm/session_basics.html#framing-out-a-begin-commit-rollback-block) |
| LOG201 | 已注册的同步异常回调中，已知 logger 在 `except` 上下文外使用 `exception()`，却没有显式传入异常实例 | [Python logging 异常信息](https://docs.python.org/3/library/logging.html#logging.Logger.exception)及本技能的跨线程处理器约定；`exc_info=True` 仍依赖当前上下文，使用 `exc_info=exc`；正常 `except` 内日志不报错 |
| ERR201 | 已注册的未知异常或 SQLAlchemyError 处理器，在返回表达式中直接包含 `str(exc)` / `repr(exc)` | 本技能的服务端错误公开范围约定；返回安全提示，原始信息写日志。明确的 BusinessError 提示不按未知故障处理 |
| ERR202 | 已采用统一响应或 BusinessError 的项目，非 API 业务层直接抛 HTTPException、API 层直接抛 BusinessError，或业务函数直接返回统一模型的错误响应 | 作者确定的分层约定；API 层直接判断的失败用 `raise HTTPException(status_code=..., detail=...)`，Service 等非 API 业务层用 `raise BusinessError(...)`；全局处理器生成统一错误响应。只返回 `Response(code=404, ...)` 不会自动设置 HTTP404 |
| CON201（WARN） | 已识别的同一 SQLAlchemy Session 内，查询调用在可见写操作之前出现 | 人工复核候选；核对并发窗口、数据约束、冲突反馈及教学限制，不自动判错。事务、锁、版本号或文字说明不会自动消除提示 |
| SEC201（WARN） | 已识别的 SQLAlchemy `text()` 收到无法静态确认的 SQL 字符串 | 人工核对绑定参数、输入来源和动态标识符限制；提示不等于已经证实 SQL 注入，常量 SQL 的绑定参数写法不提示 |
| CX101（WARN/ERROR） | Python 函数自身圈复杂度达到 12（WARN）或 18（ERROR） | 只计本函数自身函数体内的控制分支（不含装饰器、默认参数与嵌套函数/类）；命中时先判断是否存在独立子职责，**禁止为消告警硬拆无独立职责的单次辅助函数** |
| CX102（WARN/ERROR） | Python 函数自身有效代码行达到 50（WARN）或 80（ERROR） | 扣除空行、纯 `#` 注释、函数首句 docstring 与嵌套定义（多行字符串内的 `#` 与 docstring 同行后续语句仍计入）；不可拆主流程须配分阶段注释并按需辅以前置原理图 |
| CX103（WARN/ERROR） | Python 函数自身控制流嵌套深度达到 4（WARN）或 5（ERROR） | 仅计 `if`/`for`/`async for`/`while`/`try`/`match`；链式 `elif` 与平铺 `with` 不叠加深度，`else:` 下缩进嵌套的 `if` 正常加层 |
| CX104（仅源码 CLI，WARN/ERROR） | 独立运行 `scripts/code_complexity.py <路径>` 时，单个 `.py` 源码有效代码行达到 300（WARN）或 500（ERROR） | 扫目录时默认跳过 `tests/` 与 `test_*.py`（加 `--include-tests` 可显式纳入）；笔记围栏篇幅继续由 `RD102`/`RD201` 管理，不重复触发 `CX104` |

## FastAPI 参数声明闸门

`check_notes.py` 默认检查包含 FastAPI 上下文的 `python`、`py`、`python3` 围栏。默认值位置使用 `Query`、`Path`、`Depends`、`Body`、`Header`、`Cookie`、`File`、`Form`、`Security` 报 `ERROR` 并使命令退出码为1。改用 `Annotated[类型, ...]`；默认值写在参数的 `=` 后，路径参数保持必填。`Annotated` 内部的参数声明再次设置 `default` 也报错。

检查通过 AST 静态解析，不导入或执行文档代码；支持跨代码块展示的 FastAPI 导入、导入别名、异步函数、仅关键字参数、多行签名和参数片段。字符串、注释、普通 Python 默认值及原始输出不按参数声明处理。相关 FastAPI 片段无法解析时会报 `FastAPI检查覆盖` ERROR，不能静默跳过后声称通过。

确实用于旧写法对照、明确的版本限制或作者已确定的例外时，在对应 Python 围栏前单独写一行：

```text
<!-- formal-docs: fastapi-legacy-example reason="旧写法对照，不用于主线" -->
```

原因必须非空，标记只豁免紧随其后的一个代码块，允许中间有空行；存在正文或其他块时标记失效。豁免会输出包含原因的 INFO，不能在整个项目关闭此闸门。未经作者决定，不得通过添加标记来掩盖主线旧写法。

这不是任意 Python 程序的语义分析器：以文档中的 FastAPI 名称或导入识别上下文，不能可靠解析动态赋值的别名、所有作用域遮蔽和跨文件定义。行内代码、表格及未标记为 Python 的围栏不执行此参数检查。代码可运行不等于符合官方推荐，机械检查通过也不代表所有官方规范都已核实，仍需人工核对相关版本文档。

## 并发与安全风险提示的边界

CON201 根据 Session/AsyncSession 的类型证据及简单别名，检查函数内的先读后写顺序，不按函数名或“并发”关键词猜测。读取包括 `get/query` 和已识别 SELECT 的 `execute/scalar/scalars`；写入包括 `add/delete/merge` 等、DML 执行、显式 flush，以及对直接查询赋值所得变量的属性赋值或 `setattr()`。只读、纯新增、仅查询后 commit、写完再读和不同 Session 不据此提示。简单嵌套调用按参数先求值、外层后调用的顺序分析，查询结果明确重绑为普通对象后不当作 ORM 写入。它不证明读写针对同一条记录，也不验证不同分支是否会同时走到；反过来，嵌套辅助函数、动态对象别名、循环解包、条件更新和跨文件事务可能超出识别范围。未提示不能当作已验证安全。

SEC201 检查已识别的 `sqlalchemy.text()` 及导入别名；包含插值的 f-string、拼接、格式化、动态或来源不明的 SQL 变量会提示。可直接确认的字符串、纯常量拼接和同块简单常量赋值可通过；未知分支赋值保留提示。`text("SELECT ... WHERE name = :name")` 后另传参数的写法不提示；动态构造 SQL 后再调用 `bindparams()` 不会自动消除提示。动态表名或列名即使实际受允许列表保护，仍需人工核对。按模块调用位置及函数、闭包参数作用域处理同名 helper 遮蔽；模块后续赋值不会抹去此前调用，赋值右侧求值时也不会提前遮蔽。明确被遮蔽的 helper 不当作已知 SQLAlchemy 调用；跨代码块常量、动态工厂、其他数据库驱动及完整输入污染分析不在覆盖范围内。

两项提示都使用 WARN，单独命中时退出码仍为0；现有 ERROR 的退出行为不变。交付前仍须完成 [并发与安全边界审查](concurrency-security.md)，不以出现锁、事务、版本字段、说明段落或机械检查通过作为安全证明。免费入门课在保留必要约束并讲清关键限制后，可以保留 CON201 和当前方案，不要求额外并发控制；VIP 付费实战课按课程整体目标、当节任务与所处阶段，核对当前必要并发保护的实现与验证（具体要求见并发与安全边界）。两类课程都不以定位豁免明确的安全错误。静态提示不按课程收费标签自动切换，已核对的风险不自动改正文或追加豁免。

## 业务错误的分层检查

API 层正常结果继续返回项目的 `Response`；当 API 层直接判断商品不存在等业务失败时，使用 `raise HTTPException(status_code=404, detail="商品不存在")`。Service 及其他非 API 业务层用 `BusinessError` 表达业务失败，继续由全局处理器设置 HTTP 状态并生成统一响应。API 不必再次捕获 Service 传出的 BusinessError；原始数据库异常的回滚、记录和重抛规则保持原样。不能用普通的 `return Response(code=404, message="商品不存在")` 替代 HTTP404。

ERR202 仅在代码中识别到项目统一 Response 模型或 BusinessError 上下文时启用，不要求普通 FastAPI 教程引入本课程的自定义异常。通过已识别 HTTP 路由及 `app/api/*.py` 标题判断 API 层，通过其他 `app/*.py` 路径标题判断非 API 业务层；缺少位置证据时不根据函数名猜层级。支持导入别名及分步示例继承的名称；静态检查直接抛出的异常构造调用、返回的 `.error()` 和明确大于等于400的 `Response.code`（含数字字符串）。动态 code 输出 WARN，需人工核对。动态异常变量、自定义工厂、跨文件封装和完整调用链不在已证明范围内。

已注册的统一异常处理函数可以构造错误响应；框架的 FastAPI/Starlette Response 不当作项目的 Pydantic Response，成功结果也不拦截。识别这些例外不代表验证了运行时 HTTP 状态码；仍须核对实际响应。FA202 继续拒绝路由中 `return HTTPException(...)`，正确写法是 `raise`。

## 接口说明与事务规则的识别边界

常规符号识别按显式文件标题分组；同一文件的后续片段可以继承前面已经给出的导入，后文导入不会覆盖已经检查的前文，不同文件的同名导入互不混用。模型基类保留声明时的导入含义。函数形参（包括未标注、普通dict及可变参数）遮蔽同名全局实例；明确的Session或模型注解仍恢复相应类型。跨文件类型导出、动态替换和完整程序执行语义不据此自动证明，仍需核对实际模块与运行结果。

FA203 检查已识别 FastAPI/APIRouter 的 HTTP 装饰器和 `add_api_route()`；增量笔记中，`app/api/*.py` 文件标题下继承的 `app`、`router` 也会检查。静态字典展开可解析，动态说明或未知 `**kwargs` 输出 WARN，须人工核对 OpenAPI；WebSocket 和已知其他库的同名对象不套用此规则。

SA203、SA204 根据已识别 Session/AsyncSession 的实际操作判断，不按函数名或 GET/POST 猜测。支持部分注解、导入别名、简单 Session 别名和增量 `app/services/*.py` 标题；区分 `select()`、`get()` 与 `insert/update/delete`，不会把返回标量的写语句当成查询。写操作前的查询仍属于写事务。未知 SQL 类型伴随回滚时输出 WARN，交给人工核对；传递 Session 给未知辅助函数时，不擅自断言整个函数只读。

SA204 检查本函数拥有的提交边界；仅修改对象、执行 DML 或 `flush()`，但由调用方提交的辅助函数，不强制就地回滚，审查时须核对调用方事务。识别同一 Session 的异常回滚、无条件 `finally` 清理及 `begin()` 事务上下文；仅关闭 Session、仅 `begin_nested()`、回滚其他 Session、条件不保证执行的回滚或 `return/raise` 后不可达的回滚，不能替代所检查提交的异常保护。`try` 的 `else` 中提交不会被同一 `try` 的 `except` 捕获。

回滚保护按调用位置解析简单 Session 别名，后续赋值不能追溯改变前面调用的对象；分支中的不确定赋值不能证明是同一 Session。已识别的 AsyncSession 必须实际 `await rollback()`，未等待的协程不算保护。提交位于 `finally` 内时，不能用同一 `finally` 中后续的回滚保护该提交；异常处理分支中的嵌套 `try/finally` 无条件回滚则可识别。向未知辅助函数传递 Session 时，位置参数与具名参数采用相同的保守判断。

回滚前的日志或其他函数调用也可能抛出异常；若没有 `finally` 等保护，不能证明随后一定尝试回滚，会报 SA204。先回滚再记录日志，或用嵌套 `try/finally` 保证回滚，均可通过。这里检查的是异常路径上是否尝试了正确回滚，不保证数据库连接失效时回滚本身一定成功。

这些是有限的静态路径检查，不证明完整控制流、调用链、动态 SQL、自动刷新或数据库实际效果。请求结束时是否正确关闭 Session，以及写失败是否实际回滚，仍需隔离运行验证。旧课的检查与发布范围按用户及项目已确认约定保持不变，不因新增规则批量改写旧课。

## 函数用途 docstring

- 完整展示的自定义 Python 函数、异步函数、方法及内嵌回调，使用函数体首条语句的非空 `"""..."""` 文档字符串说明实际用途；只写函数上方 `#` 不符合本课程约定。单引号、普通双引号、三单引号、空字符串、拼接字符串及放在其他语句之后的字符串均不能代替。
- `# 「新增」` 是增量标记，保留在对应代码位置；业务分支、数据来源、事务和异常清理等过程说明继续用 `#`。PY106 检查函数用途，COM201 检查实现说明，不能互相代替。路由的 `summary`、`description` 也须按 FA203 单独保留。
- 检查 `python`、`py`、`python3` 围栏，不执行示例。不完整的签名／参数片段、只有 `pass` 或 `...` 的纯占位声明、导入和其他语言不按完整函数实现检查。不可解析片段继续由 PY000 报告；识别不了的动态代码仍须人工核对。
- 必须原样展示的外部代码、错误示例和已发布旧课对照，可使用现有 `python-gate-ignore rules="PY106" reason="具体原因"` 单块标记，并在读者可见的文字中说明用途；空原因不生效，例外不延续到下一个围栏，也不豁免其他规则。不追溯批量修改已发布课程。
- 这是作者确定的教程规范，不宣称 Python 语法强制所有函数写 docstring。机械检查能确认格式与位置，不能证明用途解释正确或充分。

## 代码复杂度检测与单文件扫描

`check_notes.py` 默认通过 `scripts/code_complexity.py` 对笔记中的 Python 代码块执行 `CX101`–`CX103` 函数级静态复杂度检查；需要同时核对工程源码的复杂度与单文件长度（`CX104`）时，可直接运行独立 CLI：

```bash
python scripts/code_complexity.py /absolute/path/backend/app
python scripts/code_complexity.py /absolute/path/backend --config /absolute/path/.formal-docs.json --include-tests --json
```

- **口径与防误报**：统计单函数指标时只遍历本函数体（排除装饰器、默认参数及嵌套 `def`/`async def`/`class`），无 guard 的 `case _:` / `case x:` 兜底分支不额外计入 CC；`CX102`/`CX104` 基于词法 token 计数，多行字符串中的 `#` 行和 docstring 同行后续语句不会被误扣；`CX103` 不把 `elif` 链或平铺 `with` 计入额外嵌套，但 `else:` 内缩进的 `if` 正常加层。
- **配置与豁免**：在 `check_notes.py` 中自动读取项目 `.formal-docs.json` 的 `python_complexity`；独立 CLI 仅在显式传入 `--config` 时读取配置文件（也可用 `--cc-warn` 等命令行参数覆盖）。阈值项（`cc_warn`/`cc_error`/`lines_warn`/`lines_error`/`depth_warn`/`depth_error`/`file_lines_warn`/`file_lines_error`）均须为正整数且 `warn <= error`，不支持静默关闭；笔记内确需完整展示复杂主函数时，在对应代码块紧邻上方使用 `python-gate-ignore rules="CX101" reason="..."` 单块豁免，并在正文中配分阶段注释并按需辅以前置原理图。

## 版本识别与例外

历史课节例外只适用于用户或项目明确指定的课程与范围。例如某课程已约定「已发布的 07 节之前笔记不追溯修改」，就继续保留该课程的历史边界，不将编号推广到其他课程。

Pydantic 与 SQLAlchemy 的版本规则优先读取项目 `.formal-docs.json`：

```json
{
  "python_api_versions": {
    "pydantic": 2,
    "sqlalchemy": 2
  }
}
```

每项只接受 `1`、`2` 或 `"auto"`，类型或取值错误报 ERROR。默认 `auto`：从正文的明确主版本说明及 `ConfigDict`、`field_validator`、`Mapped`、`mapped_column`、`DeclarativeBase` 等导入识别版本2。无法识别版本时，不把旧 API 擅自判为版本2错误；审查者仍须确认课程实际依赖版本。显式版本1教材或跨版本比较不能无条件套版本2规则。

本页带编号规则的例外只作用于紧随的一个 Python 代码块，必须点名规则及非空原因，不支持 `ALL` 或通配符：

```text
<!-- formal-docs: python-gate-ignore rules="PY101" reason="已确认循环依赖：a 调用 b，b 又需要 a 中的类型；仅在调用点导入" -->
```

多个规则用逗号分隔。命中例外时输出带原因的 INFO，未列出的规则与下一个块继续检查；前面标记与围栏间只能有空行。旧写法、错误排查例和版本对照必须先在学员可见的文字中说明用途，不能靠隐藏标记掩盖主线问题。FastAPI 参数声明沿用 [单块旧写法对照标记](python-gates.md#fastapi-参数声明闸门)，不会因为豁免 PY101 就跳过 FastAPI 检查。

## 通读技能后的覆盖边界

| 原始材料 | 已机械化或保留人工判断的内容 |
| --- | --- |
| SKILL、README、禁用词与 default-rules.json | 已有标题、编码、围栏、文风、编号与配置检查保留；新增代码闸门。用户授权、是否保存、发布范围和语气效果由人工判断 |
| Python 教程 | 上表覆盖导入、参数声明、版本 API、异常回调等明确语法。环境是否激活、依赖是否安装、logging 是否实际生效，需要环境实测；命名、分层、统一响应和业务码是课程约定，不能冒充框架强制标准 |
| 结构与写作要点、正反例、课程笔记 | 新概念是否解释充分、分步增量能否接上、截图是否说明重点、教学顺序与前置条件，须对照课程材料人工推演，不能用“含注释”“出现某关键词”替代理解判断 |
| 示例验证、命令验证 | 抽取工具保持只读。语法闸门不证明数据库结果、事务回滚、金额与时间序列化、空值语义、分页条件、日志或状态码正确；这些仍需按相关示例隔离实跑 |
| 图解规则 | 围栏结构可检查；是否需要图、事实对应、箭头、字体、遮挡、Mermaid 实际版本与渲染效果需要预览核对，不凭文本特征阻断 |
| 复审、课程复审到发布 | 读取流程文件不触发委派、执行命令、提交或发布。模型配置、独立性、运行证据与授权不能由文档静态扫描证明 |

名称解析只覆盖静态导入、直接模型继承、部分参数注解、直接构造及 Session 上下文管理；不解析整个项目的运行时作用域、动态别名和自定义工厂。跨代码块导入会在同一文档内合并，不等于跨文件类型分析。行内代码、表格、未标成 Python 的围栏和原始输出不执行 Python 闸门；不能为了通过检查把应可运行的代码改成其他语言。对无法确定的情况，人工核实而不编造静态保证。
