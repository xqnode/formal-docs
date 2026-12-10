# Python 教程与 Web API 约定

仅在编写或审查 Python 教程时读取；用户已定技术版本与接口契约优先。静态机械闸门（`PY`/`PD`/`SA`/`FA`/`LOG`/`ERR`/`CON`/`SEC`/`CX`）详细边界与豁免见 [gates-reference.md](gates-reference.md)。

## 环境与依赖（默认 `uv`）

- 新建 Python 教程默认 `uv` 项目管理：`uv init`（单脚本可用 `uv init --bare`）、`uv add`（注明核验版本）、有 `uv.lock` 时用 `uv sync --locked`，统一用 `uv run`（跨平台命令用 `uv run --locked python`）执行；接续 `requirements.txt` 项目则沿用原方案。
- 系列后续课沿用前文环境，仅写本节新增依赖与执行目录；需手动激活时 Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1`，macOS/Linux 用 `source .venv/bin/activate`。

## 教学代码私有约定

- **版本主线**：Pydantic 2 用新版模型 API/配置，SQLAlchemy 2 用 `select()` + Session/Connection，FastAPI 生命周期优先 `lifespan`；不覆盖用户已定版本。
- **导入与常量**：禁止函数内导入（除非已证实循环依赖并说明理由）；非显然数值常量或经验阈值（如相似度阈值 `0.45`）须就近注明来源与校准范围。
- **直白简洁，禁用偏门省行技巧**：不为了省 1～2 行使用 `dict.setdefault()`、`next(iter(d))`、利用 `True == 1` 写 `sum(x <= 2 for ...)`、嵌套三元/短路 `a or (b if cond else c)`，或把复杂生成器塞进 f-string（先提具名变量或写普通 `if / elif / else`）。
- **类型与返回值审查**：沿调用链核对新增/修改函数的 `Any`/`dict[str, Any]`，业务有固定字段或有限取值且有收益时优先复用已有类型或用 `TypedDict`/`Literal`。
- **FastAPI 与事务课程约定**：
  - 主线用 `Annotated` 声明 `Query`/`Path`/`Depends`（默认值放 `=` 后，不放 `Query()` 内）；
  - 业务 HTTP 路由显式写非空 `summary` 与 `description`；
  - 只读查询不调 `rollback()`；写操作保留数据库异常回滚（`with/async with db.begin()` 等效）。
- **首次使用 `logging`**：在首次日志调用前于应用入口（如 `main.py`）给可运行初始化配置，其余模块用 `logger = logging.getLogger(__name__)`，不无条件用 `force=True`：

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
```

## FastAPI Web CRUD 分层与统一响应（仅 Web CRUD 教程适用）

单点示例、脚本、Agent 编排不套本节；不为套命名额外引入分层。

| 层 | 文件命名规则（小写下划线） | 示例 |
| :--- | :--- | :--- |
| API | 资源名复数 | `api/products.py` |
| Service | 实体名单数 + `_service` | `services/product_service.py` |
| Models / Schemas | 实体名单数（同实体多模型放同一 schema 文件） | `models/product.py`、`schemas/product.py` |

- **模型命名**：`XxxCreateRequest`、`XxxUpdateRequest`、`XxxResponse`（同系列不混用 `Create`/`Read` 等后缀）；请求模型只接允许提交的字段，响应模型显式过滤返回字段（不把裸 ORM 塞进 `Any`）。
- **统一响应与异常分层**（仅项目已采用或本节目标包含时适用）：
  - 共用 `Response(code, message, data)` 与 `Response.success(...)`/`Response.error(...)`（流式/下载/无正文响应不强套 JSON 外壳）；
  - API 层直接判失败（如查空 404）抛 `HTTPException(status_code=404, detail=...)`，Service 层业务错误抛 `BusinessError("...", code=409)`（不按提示建一堆子类，不把整个 `ValueError` 注册为业务异常）；
  - 异常处理器注册到 Starlette `HTTPException` 基类并保留响应头，**错误必须配真实 HTTP 状态码，禁止全用 HTTP 200 包错误**；同步兜底处理器显式传 `exc_info=exc`，客户端不暴露原始堆栈或数据库错误。

## 单块豁免注释

仅用于明确旧写法对照或受限片段（作用于紧邻一块，不批量豁免主线）：
- `<!-- formal-docs: fastapi-legacy-example reason="..." -->`
- `<!-- formal-docs: python-gate-ignore rules="PY101,FA203" reason="..." -->`
