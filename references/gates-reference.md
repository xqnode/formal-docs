# 机械闸门诊断码与豁免速查字典

> **按需查阅**：写作期**禁止预读本文件**；仅在 `check_notes.py` / `verify_doc.py` / `code_complexity.py` / `burden_hook.py` 命中具体诊断码，需核对识别边界或单块豁免语法时查阅对应条目。

## 1. Python 与框架闸门（`python_gates.py` / `code_complexity.py`）

| 诊断码 | 级别 | 触发条件与处理 |
| :--- | :--- | :--- |
| FastAPI 参数声明 | ERROR | 默认值位置写 `Query`/`Path`/`Depends`/`Body`/`Header`/`Cookie`/`File`/`Form`/`Security`；改 `Annotated[T, ...] = default`（`Annotated` 内不写 `default`） |
| `PY000` | ERROR | Python 围栏语法无法解析（支持缺函数体的签名片段；故障例须豁免） |
| `PY101`–`PY104` | ERROR | `PY101` 函数内导入；`PY102` 单行 `import a, b`；`PY103` `import *`；`PY104` 代码后才写模块导入 |
| `PY105` | ERROR | 裸 `except:`（改具体异常或 `Exception`） |
| `PY106` | ERROR | 完整自定义 `def`/`async def` 缺少首句三双引号 `"""..."""` 用途 docstring（不含仅 `pass`/`...` 占位） |
| `PY107` | WARN | 可确认的模块级常量（固定相对路径或 `Final`）未全大写 |
| `PD201`–`PD202` | ERROR | Pydantic 2 旧 API（`dict/json/parse_obj/from_orm/schema` 等）或内部 `class Config`（改 `model_config`） |
| `SA201`–`SA202` | ERROR | SQLAlchemy 2 的 `Session.query()`（改 `select()`/`Session.get()`）或 `Engine.execute()` |
| `SA203`–`SA204` | ERROR | `SA203` 只读查询显式 `rollback()`；`SA204` 含 `commit()` 却缺异常路径回滚保护（须先 `rollback()` 再记日志，或用 `with db.begin()`；`AsyncSession` 须 `await rollback()`） |
| `FA201`–`FA203` | ERROR | `FA201` `on_event()`（改 `lifespan`）；`FA202` 路由 `return HTTPException`（改 `raise`）；`FA203` 路由缺非空 `summary` 或 `description` |
| `LOG201` | ERROR | 同步异常回调在 `except` 外调 `logger.exception()` 未显式传 `exc_info=exc` |
| `ERR201`–`ERR202` | ERROR | `ERR201` 未知/DB 异常处理器返回 `str(exc)`/`repr(exc)`；`ERR202` 统一响应项目中 API 层抛 `BusinessError`、Service 层抛 `HTTPException` 或业务函数直返错误 `Response` |
| `CON201` / `SEC201` | WARN | `CON201` 同 Session 先读后写并发候选；`SEC201` `text()` 收到动态/非字面量 SQL 字符串 |
| `CX101`–`CX104` | WARN / ERROR | `CX101` 函数 CC 12/18；`CX102` 函数有效行 50/80；`CX103` 嵌套深度 4/5（`elif` 链与平铺 `with` 不叠加）；`CX104` 独立 CLI `scripts/code_complexity.py <路径>` 单 `.py` 有效行 300/500（默认跳过 `tests/`） |

- **单块豁免语法**（紧邻 Python 围栏上方，不支持 `ALL` 或空 `reason`）：
  - `<!-- formal-docs: python-gate-ignore rules="PY101,CX101" reason="..." -->`
  - `<!-- formal-docs: fastapi-legacy-example reason="..." -->`
- **项目配置**：`.formal-docs.json` 可配 `python_api_versions: {"pydantic": 2, "sqlalchemy": 2}`（`1`/`2`/`"auto"`）与 `python_complexity` 阈值（正整数且 `warn <= error`）。

## 2. 教学代码注释闸门（`code_comments.py`）

- **`COM201` (ERROR)**：单个实现代码块 ≥ 20 行有效代码且零说明性注释，或连续 > 24 行有效代码无说明性注释。覆盖 Python / JS / TS / JSX / TSX / Vue / HTML / CSS / SCSS；排除导入、docstring、纯文件路径头注释、省略占位注释与裸 `# 「新增」` 标签。
- **`COM202` (ERROR)**：`python` 围栏中的 `TypedDict`、`@dataclass`、`BaseModel` 及 ORM `Base` 子类，每个字段须同行/上行中文 `#` 注释或 `Field(description=...)`/`mapped_column(comment=...)`（跳过 `model_config`/`Config`/`ClassVar`/双下划线）。
- **`COM203` (WARN)**：高分支 `if`/`except`/`finally` 漏注提示。
- **单块豁免**：`<!-- formal-docs: code-comment-ignore rules="COM202" reason="..." -->`

## 3. 阅读负担、视觉压迫与整篇复杂度（`reading_burden.py` / `doc_complexity.py`）

| 诊断码 | 级别 | 触发阈值与边界 |
| :--- | :--- | :--- |
| `RD101`–`RD104` | WARN | 软候选：连续纯文字（≥4 段累计 ≥600 字）、长代码块（≥28 行）、多状态变化、多数值比较 |
| `RD201` | ERROR | 整篇 `RD102` 长块 ≥ 5 个，或非空代码/记录累计 > 320 行 |
| `RD202`–`RD204` | ERROR | `RD202` 纯数据/输出块 ≥ 45 行；`RD203` 终端命令块 ≥ 40 行；`RD204` 同语言家族重复贴码 ≥ 35 行且高度重合 |
| `RD205` | ERROR | 正文出现原始 `<details>`/`<summary>`（仅放行同节 ≥2 个短 OS 平台切换卡，或 `.formal-docs.json` 细粒度 `allow_details`） |
| `RD301`–`RD302` | ERROR | `RD301` 单段/列表项/引用 ≥ 400 字；`RD302` 单处括号附注 ≥ 80 字 |
| `RD303` / `RD307` | WARN | `RD303` 单段 ≥ 15 处行内代码；`RD307` 单段 > 260 字或 ≥5 条列表 > 700 字缓冲预警 |
| `RD304` | WARN / ERROR | Markdown 表格单格 ≥ 150 字（WARN）/ ≥ 260 字（ERROR） |
| `RD305`–`RD306` | ERROR | `RD305` 单句 ≥ 200 字；`RD306` 连续同类型列表 ≥ 6 条且 ≥ 1,200 字 |
| `RD308` | ERROR | ① 导语或单段出现 ≥ 4 个文件路径；② 单段 ≥ 12 处行内代码且占比高（灰色胶囊墙） |
| `RD309` | ERROR | 连续纯文字自然段 ≥ 2 段累计 ≥ 1,000 字，或连续 ≥ 3 段均为 260+ 字厚段（无呼吸带） |
| `DOC101`–`DOC102` | WARN / ERROR | `DOC101` 整篇可见正文 8,000 / 12,000 字；`DOC102` 全篇 Python `SumCC` 50 / 80 |
| `DOC103`–`DOC104` | WARN | `DOC103` 出现 H4 或 H3 ≥ 14 个；`DOC104` 正文 ≥ 5,000 字且无图或总行数/图数 > 180 |

- **单块/单篇豁免语法**（不支持 `ALL` 或空 `reason`）：
  - `<!-- formal-docs: burden-gate-ignore rules="RD202" reason="..." -->`（紧邻块上方，`RD201` 可放页首）
  - `<!-- formal-docs: prose-ignore rules="RD301,RD308" reason="..." -->`（段落/列表首条上方；`RD304` 仅认整表紧邻上方）
  - `<!-- formal-docs: doc-complexity-ignore rules="DOC101,DOC102" reason="..." -->`（文档顶部正文前单行）
- **自动钩子（`scripts/burden_hook.py`）**：可挂 Antigravity `PostToolUse`/`Stop` 或 Git `pre-commit`（`--git-staged`）；自动跳过元文件（`README.md`/`SKILL.md` 等）与 `.planning/`；教程跑 `--draft`，普通带 H1 设计文档归入 `burden_only` 仅跑 `RD201`–`RD205`；单轮最多拦截 2 次防死循环。仓库内读者向教程可在 `.formal-docs.json` 用 `notes_globs` 声明。
