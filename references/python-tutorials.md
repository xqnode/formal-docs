## Python 教程的环境、依赖与 API 约定

在 Python 教程涉及环境、依赖、分层文件命名、logging 配置、API 模型命名、统一响应或增量代码时读取。示例版本不作为其他项目的固定要求。

### 依赖安装

- **新建 Python 教程项目默认使用 uv 项目管理模式。** 在 `pyproject.toml` 声明 Python 版本要求和依赖，由 uv 创建项目虚拟环境并维护 `uv.lock`。从空目录带敲时按项目类型选择 `uv init` 的用法，简单的脚本项目可用 `uv init --bare` 只生成 `pyproject.toml`。核对生成的 `requires-python`，按代码和依赖的实际要求设置版本范围。确需固定解释器版本时，依据课程约定设置。 [uv 项目管理指南](https://docs.astral.sh/uv/guides/projects/)
- **按读者拿到的材料给出命令。** 带敲添加依赖时，在项目根目录执行 `uv add`，注明已核验的版本或约束，只加入当节所需的包。它会更新依赖声明、锁文件和环境。课程源码同时提供 `pyproject.toml` 与 `uv.lock` 时，用 `uv sync --locked` 按锁文件安装。后续课节按实际增量说明怎样添加依赖或同步环境，并同步目录结构和运行说明。 [uv 锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/)
- **接续既有项目时沿用已确定的依赖方案。** 用户或项目指定 `requirements.txt` 时，列出本节需要的完整依赖或明确追加内容，按项目约定使用 `uv pip install -r requirements.txt` 或对应安装命令。首次用到手动激活时写明命令和执行目录。仅固定直接依赖版本时，按实际范围说明可复现性。

### 通用代码写法

可静态检查的官方写法与本技能约定已接入 `scripts/check_notes.py`；诊断命中项或使用例外时，按规则定位[机械闸门](python-gates.md)相关小节。Pydantic 2 主线使用新版模型 API 和配置，SQLAlchemy 2 主线使用 `select()` 与 Session/Connection 执行，已有 FastAPI 生命周期管理优先采用 `lifespan`。这些版本偏好不能覆盖用户已确定的技术版本或业务行为。

- **导入位置**：禁止在函数内部导入模块、函数或常量；仅在已确认模块顶层导入会造成循环依赖时，允许在必要的函数内部导入，并说明具体依赖关系。不得以可能存在循环依赖、方便复制示例或减少顶部导入为由使用函数内导入。其余情况遵循 [PEP 8 的导入约定](https://peps.python.org/pep-0008/#imports)，将导入集中放在模块顶部，位于模块注释和文档字符串之后、全局变量和常量之前，按标准库、第三方库、本地模块分组，组间空一行；其他代码写法沿用 Python 与所用框架的官方推荐方式。
- **模块级常量**用全大写，单词间用下划线分隔，例如 `MATERIALS_DIR`、`MAX_RETRIES`。路径即使在模块加载时计算，也可以作为固定值使用。模块级服务实例、普通变量和运行时状态按各自用途命名。 [PEP 8 常量命名](https://peps.python.org/pep-0008/#constants)
- **非显然常量与经验阈值**：教学代码中出现非显然数值常量或经验阈值（如相似度提醒线 `0.45`、切片重叠长度等），须就近写明来源、用途与适用范围（例如更换模型或语料后需重新校准），避免读者误当作固定通用标准。
- **直白简洁优先，短不等于简单**：目标是一眼能看懂且没有多余防御／分层，而不是靠偏门简写压行数。在语义等价且更易读时采用自然简洁的写法，但避免为了省 1～2 行使用增加阅读负担的技巧——例如用 `dict.setdefault()` 代替普通的 `if key not in d: d[key] = {}`、用 `next(iter(d))` 代替 `list(d)[0]`、利用 `True == 1` 写 `sum(x <= 2 for ...)`、把多路判断塞进 `a or (b if cond else c)` 嵌套短路（改普通 `if / elif / else`），或把复杂生成器直接嵌进 f-string（先提取具名局部变量）。必要时在首次出现处解释短路求值、真值判断等前置概念。
- **条件分组**。遇到容易误读的条件，优先用括号标出运算范围，例如 `if not (1 <= len(keyword) <= 80):`。混用 `and` 和 `or` 时也按实际逻辑分组。核对加括号前后的求值顺序、短路行为和判断结果一致。
- 简化前核对参数类型和边界值。只需排除 None、空字符串的可选字符串可用真值判断；纯空白仍需单独处理。需要保留有效的 0、False 或区分空容器与 None 时，保留显式的 `is not None`，不机械替换。同步核对代码、注释和验收结果。

完整函数的用途docstring约定见[函数用途说明](python-gates.md#函数用途-docstring)，代码内业务分支说明见[教学注释](structure-template.md#条件分支的教学注释)。这些要求仍需执行，无需为此通读全部机械闸门。

### 类型与返回值的人工审查

沿调用链主动核对本节新增或修改的函数。看调用方传入什么、函数实际返回什么、下游读取哪些字段或依赖哪些取值。遇到 `Any`、`str`、`dict[str, Any]` 等宽泛标注，先判断业务是否已有更精确的约束。固定字段或有限取值优先复用已有类型，有实际收益时再考虑 `TypedDict` 或 `Literal`。动态查询列等确实开放的数据可保留灵活标注。核对返回值的实际用途，确认当前和既有调用方均无依赖后，再评估是否改为 `-> None`。

涉及框架时，按[工程写法取证](example-validation.md#工程写法取证)核对目标版本的接口和行为。审查意见说明更精确的标注能发现哪类错误，或现有标注为何适用。将 `Any` 等标注作为定位线索，按实际契约判断。

### HTTP参数与事务

- **接口说明与事务约定**：业务 HTTP 路由显式填写非空的 `summary`（接口摘要）和 `description`（具体行为与必要限制）；不以函数名或文档字符串替代。查询函数不显式调用 `rollback()`；新增、修改和删除保留数据库异常回滚，写操作前的查询不改变这一要求。`with/async with db.begin()` 的自动回滚可作为等效事务保护，不重复添加回滚。本课程继续沿用已确定的分层和事务方案，不为通过闸门调整业务设计。交付前运行 FA203、SA203、SA204；识别范围与人工核对事项见 [Python 与框架闸门](python-gates.md)。这些是作者确定的课程约定，不宣称是框架强制要求。
- **FastAPI 参数声明**：主线示例采用官方推荐的 `Annotated` 声明 `Query`、`Path`、`Depends`，例如 `page: Annotated[int, Query(ge=1)] = 1`、`product_id: Annotated[int, Path(gt=0)]`、`db: Annotated[Session, Depends(get_db)]`；在模块顶部导入 `Annotated`，查询默认值写在参数的 `=` 后，不放进 `Annotated` 内的 `Query`。路径参数保持必填，调整签名时遵守 Python 必填参数在默认参数之前的规则。沿用原校验条件、默认值、依赖与业务行为，不能以“旧写法仍能运行”为由跳过官方推荐。已有课程经作者明确选择的声明方式优先；旧写法仅作对照或确有版本限制时，说明原因并使用检查器的单块例外标记，不得为了清空报错给主线批量加例外。机械规则、例外语法和覆盖边界见 [检查器说明](python-gates.md#fastapi-参数声明闸门)。官方依据：[查询参数与字符串校验](https://fastapi.tiangolo.com/zh/tutorial/query-params-str-validations/)、[依赖注入](https://fastapi.tiangolo.com/zh/tutorial/dependencies/)。

### 运行命令

- **uv 项目在项目根目录用 `uv run` 运行脚本或框架命令。** 脚本名、模块名和参数取自当节实现，由 uv 同步并使用项目环境。外部工具需要解释器路径时，先确认项目环境已同步，再配置 `.venv` 内的解释器，例如 Windows 下项目的 `.venv/Scripts/python.exe`。 [uv 运行命令](https://docs.astral.sh/uv/guides/projects/#running-commands)
- **系列后续章节沿用前文环境。** 只说明本节需要新增的依赖和实际执行目录。已有课程使用手动激活时，按已教过的安装和运行命令简写。切换解释器、重建环境或排查激活问题时，再补具体步骤与原因。VS Code 选择解释器和终端激活分别核对。
- 已有项目需要手动激活时，Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1`，macOS 或 Linux 用 `source .venv/bin/activate`。激活失败时可直接使用虚拟环境内的解释器路径。
- 提供有助于当前知识点的代码技巧时，解释用途与必要限制。实际命令、依赖声明、选中的环境和安装目标保持一致。

### 命令简写与惯用写法

通用代码、HTTP参数和环境命令已按上方三个小节分开；只读当前任务涉及部分。保留此标题供原引用定位。

### 分层文件命名与统一响应

涉及 FastAPI Web CRUD 分层命名、请求/响应模型命名及统一 `Response` / `BusinessError` 异常体系时，按需读取 [Python Web API 约定](python-web-api.md)；普通脚本、Agent 编排或单点示例不加载。

### 首次使用 logging

- 教程首次引入 `logging` 时，在第一次日志调用前给出可运行的初始化配置，明确日志级别与输出格式，不能只给 `logger.error(...)` 或 `logging.exception(...)`。默认将配置放在应用入口 `main.py` 的初始化位置，在业务日志产生前执行；项目已有统一日志配置时沿用，并说明配置位置与生效方式，不重复配置。
- 入门示例可采用以下配置，并解释 `INFO` 会输出 INFO 及以上级别，格式依次包含时间、级别、logger 名称与消息；级别和格式有项目约定时以项目为准。

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
```

- 其他模块使用 `logger = logging.getLogger(__name__)` 获取 logger，复用入口配置，不在每个模块或请求中重复调用 `basicConfig()`。若运行环境已有 root handler，`basicConfig()` 默认可能不生效；核对启动方式和实际输出，沿用现有配置或在统一入口调整，不无条件使用 `force=True` 覆盖配置。

### 增量示例验证

按正文的新增、替换、追加顺序拼装完整文件。可用 `ast` 检查缺少的导入、常量和函数名，再在隔离虚拟环境中整体运行；语法检查不证明名字已定义，也不证明运行结果正确。固定直接依赖不等于完整锁定传递依赖。修改版本要求前，用目标版本验证，并记录实际版本与结果。
