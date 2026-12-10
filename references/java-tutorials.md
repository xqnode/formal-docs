# Java 与 Spring Boot 教程约定

仅在编写或审查 Java / Spring Boot / MyBatis-Plus 教程及已授权随课源码时读取；用户已定方案优先，纯语法或单点演示不强补成 Web 工程。

## 私有项目约定

- **配置统一 `application.yml`**：空格缩进，含字符串语义的密码/编号加引号；同步笔记与资源目录，不混留同用途 `application.properties` 产生覆盖。
- **命名与分层**：按实际职责与调用方分包（不迷信 `common`/`dto` 固定包名，不堆 `Manager`/`Helper` 空转层、不强迫所有 Service 继承 `IService`）；分层时跨业务响应外层放 `common`，业务请求/响应按 `XxxCreateRequest`/`XxxUpdateRequest`/`XxxResponse` 命名。
- **依赖注入与 `record` 边界**：
  - 新写组件必需依赖优先构造器注入 + `final`（不强行引入 Lombok）；
  - 首次使用 `record` 前须说明选择理由、访问方式及不可变限制（并说明普通类也可用），需要可变属性或框架填值时不机械套 `record`。
- **统一响应与真实 HTTP 状态**（仅采用统一响应的课程适用）：
  - 沿用项目已定外层（如 `Response.success()/Response.error()`、`code/msg/data`），不因其他参考项目用 `R.ok/fail` 擅自改名；
  - **严禁用 HTTP 200 包装明确 404/500 错误**：通过 `ResponseEntity`、`@ResponseStatus` 或全局异常处理器设置真实 HTTP 状态码；未教全局异常时允许最小 Controller 显式返回 404，不硬套 Python 的 `HTTPException`/`BusinessError`。
- **注释人工核对**：`COM201` 未自动覆盖 Java，Java 长实现的业务分支注释须人工核对。

## 机械闸门（`java_gates.py`）与豁免

`check_notes.py` 默认扫描 `java` 围栏：
- `JAVA201` (WARN)：`@Autowired`/`@Resource` 字段注入提示；
- `JAVA202` (ERROR)：`ResponseEntity.ok(Response.error(400..599, ...))` 阻断；
- `JAVA203` (WARN)：直接 `return Response.error(...)`，需人工核对真实 HTTP 状态。

单块豁免（紧邻围栏前）：`<!-- formal-docs: java-gate-ignore rules="JAVA202" reason="旧接口对照" -->`
