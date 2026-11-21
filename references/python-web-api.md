# Python Web API 分层、模型与统一响应约定

仅在编写或审查采用 API / Service / Models / Schemas 分层，或目标包含统一接口契约与异常体系的 Python Web CRUD 教程时读取；Agent、脚本、数据分析或单点机制示例不加载本文件。用户已确定的接口契约和项目规范优先。

## 分层文件命名

适用于已采用 API、Service、Models、Schemas 分层的 Python Web API 教程；不为套用命名约定额外引入分层。新设计默认统一采用下表，已有项目规范或用户明确约定优先。这是项目命名约定，不是 Python 或框架的强制标准。

| 层 | 命名规则 | 示例 |
| --- | --- | --- |
| API | 资源名复数 | `api/products.py`、`api/categories.py` |
| Service | 实体名单数加 `_service` | `services/product_service.py`、`services/category_service.py` |
| Models | 实体名单数 | `models/product.py`、`models/category.py` |
| Schemas | 实体名单数 | `schemas/product.py`、`schemas/category.py` |

- 文件名统一使用小写与下划线；`services`、`models`、`schemas` 目录名使用复数。API 模块按资源集合命名，Service、Models、Schemas 模块按业务实体命名。资源 URL 默认用复数（如 `/products`），但 URL 的复数形式并不强制决定 Python 文件名。
- 一个 schema 文件可容纳同一实体的新增、修改、响应等多个模型，类名仍按下节的 `XxxCreateRequest`、`XxxUpdateRequest`、`XxxResponse` 约定，不因文件名单数而拆成每个类一个文件。
- 同一系列的目录树、正文路径、文件标题、导入语句和代码示例保持一致，不交替使用 `product.py` 与 `product_service.py` 表达同一个 Service 模块。更新本约定不自动重命名已交付项目；已授权迁移时同步相关引用。

## API 请求模型与统一响应

模型命名适用于 Python Web API 教程与项目笔记，用户已确定的接口契约和项目规范优先。不因修订 skill 自动改写已交付课程的模型名或接口格式；已授权迁移时同步相关章节、代码、导入、调用方、示例与验证。

- **模型命名**：新增请求用 `XxxCreateRequest`，修改请求用 `XxxUpdateRequest`，业务响应用 `XxxResponse`，例如 `CategoryCreateRequest`、`CategoryUpdateRequest`、`CategoryResponse`。`Xxx` 是实际业务对象名，其他请求按用途命名（如 `LoginRequest`）；不要把示例类名固定到所有项目，也不要在同一系列混用 `Create`、`CreateRequest`、`Read`、`Response` 等后缀表达相同角色。请求模型只接收允许客户端提交的字段，响应模型显式声明允许返回的字段及序列化规则。

### 统一响应与异常体系的适用范围

以下约定仅在项目已采用统一响应，或本篇目标包含统一接口契约与异常体系设计时适用。单讲请求校验、路由或其他单点机制的示例，沿用框架常规响应与错误处理，不为满足本约定额外引入响应外壳、业务异常类或整套共用处理器。普通脚本、命令行程序不套 API 响应封装。

- **全局响应**：为普通 JSON API 定义并复用一份 `Response`，统一外层 `code`、`message`、`data`。`code` 表达结果代码，`message` 提供可理解的提示，`data` 承载业务响应模型、列表、分页数据或 `None`；业务 `XxxResponse` 定义 `data` 内的结构，不重复外层字段。通过共用的 `Response.success(...)`、`Response.error(...)` 或既有等价构造方法返回，避免每个接口手写一份封装；分页结构沿用已定字段，放在 `data` 内，不因统一封装更换分页契约。引用框架同名 `Response` 时使用明确别名，避免覆盖项目的响应模型。
- **业务序列化**：ORM 结果显式转换为业务响应 schema 后封装，或由具有明确 `data` 类型的完整响应模型统一完成校验、字段过滤和序列化，不要求路由提前手动转换 JSON；不能把未经处理的 ORM 对象塞进 `Any` 就当作已完成字段过滤。金额、时间等输出格式放在 schema 中，保持路由简洁。
- **统一异常处理**：FastAPI 使用框架提供的自定义异常处理器机制，集中定义异常与处理函数，在应用入口注册；例如把共用代码放在 `common/exceptions.py`、`common/response.py`，由 `main.py` 调用 `app.add_exception_handler()`，不要把这套目录说成官方强制结构。Service 等非 API 业务层的业务错误使用 `BusinessError` 携带提示和代码，例如 `BusinessError("名称已存在", code=409)`；未另定业务码时，普通输入业务错误可用 `code=400`、HTTP400，本例重名用 `code=409`、HTTP409，不为重名、库存不足等不同提示逐项新建异常子类或专用处理器，也不注册整个 `ValueError` 来替代明确的业务异常。业务代码与 HTTP 状态的关系按下条约定说明，不能直接把任意业务码作为 HTTP 状态。共用处理器覆盖业务错误、数据库故障、HTTP 异常、请求校验失败和未知故障，统一输出 `Response`；HTTP 处理器注册到 Starlette 的 `HTTPException` 基类并保留响应头，校验错误保留可定位字段的信息。新增、修改和删除的数据库异常回滚仍由业务层负责；只读查询不显式回滚，由请求级 `get_db()` 关闭 Session、清理事务和连接；处理器将异常转换成响应，不替业务函数提交事务。服务端保留可定位日志，跨线程的同步兜底处理器显式传入异常（如 `exc_info=exc`），不能依赖已丢失的异常上下文，也不能把原始数据库错误或堆栈返回客户端。
- **错误分层**：API 层直接判断记录不存在等失败时，使用 `raise HTTPException(status_code=404, detail="商品不存在")`；Service 等非 API 业务层抛 `BusinessError`，API 不重复捕获并转换。两类异常都交给已有统一处理器生成 `Response`，同时设置真实 HTTP 状态码。正常结果仍返回 `Response.success(...)`；不能仅用 `return Response(code=404, message="商品不存在")` 代替 HTTP404。数据库故障保留原有回滚及异常重抛；框架 HTTP 异常、请求校验和未知异常继续使用既定处理器。已接入 ERR202，边界见 [Python 与框架闸门](python-gates.md)。
- **代码与协议语义**：区分响应体的 `code` 与 HTTP 状态码，沿用明确的成功码、业务码及错误状态约定；未另作约定时，示例可用 `code=200` 表示成功，错误仍使用对应的 HTTP 错误状态，不能因采用统一格式就把所有错误改成 HTTP 200。若有自定义业务码，明确它与 HTTP 状态码的关系。没有返回体的响应、文件下载及流式响应按其协议处理，不强塞 JSON 封装；普通新增、查询、修改、删除 JSON 接口保持契约一致。
- **按定位讲清与核对**：入门教程先让读者分清请求 schema、业务响应 schema 和外层 `Response` 的职责，结合一个成功与一个失败过程说明数据怎样转换，再让其他接口复用；不为封装本身提前堆泛型、装饰器或自动包装中间件。进阶教程承接已有机制，重点解释契约、边界与扩展。只核对本篇实际新增或依赖的契约：外层结构、`data` 字段过滤及格式、涉及的列表/分页/删除结果、HTTP 状态与响应头、错误分支和 OpenAPI 描述，而不只检查代码能运行；不为核对清单补建本篇未涉及的接口或异常分支。
