# Java与Spring Boot项目约定

适用于Java、Spring Boot、MyBatis-Plus技术笔记和已授权的随课源码同步。用户已定方案优先；纯Java语法、算法或单点机制演示不强行补成Web工程。只约束本篇实际涉及的技术，不因本参考自动增加框架、依赖或迁移旧课。

## 依据与优先级

1. 先查目标JDK、框架与依赖版本的官方文档、API和源码，确认可用性、默认行为与推荐方式，不能拿旧教程替代当前版本依据。
2. 工程组织与重复业务写法，交叉参考国内成熟开源项目的实际代码；优先采用职责清楚、使用广泛且适合当前规模的做法。写清参考项目与具体位置，不以星数、生成器默认值或某一仓库惯例证明唯一标准。
3. 区分“语言／框架约束”“官方推荐”“开源工程实践”“本课程约定”。有多种合理方案时，解释本项目为何选择当前写法；不把BO/VO/DTO后缀、I前缀、Lombok、ServiceImpl或record当作Java强制规范。
4. 已有用户约定优先于参考工程的差异；发现版本不兼容或实质性设计冲突时说明影响。未获迁移授权，不自动改包名、响应字段、业务行为或课节顺序。

2026-10-30核对的依据如下；分支和官方默认页面会更新，后续按任务核对目标版本，不将这里的分支当作锁定版本：

| 依据 | 可采用的内容 | 不能直接推导的结论 |
| --- | --- | --- |
| [Spring Boot代码组织](https://docs.spring.io/spring-boot/reference/using/structuring-your-code.html) | 使用具名包，启动类放在业务类之上的根包 | 官方强制controller/service/mapper分包；官方也展示按业务域组织 |
| [Spring依赖注入](https://docs.spring.io/spring-framework/reference/core/beans/dependencies/factory-collaborators.html)、[Autowired](https://docs.spring.io/spring-framework/reference/core/beans/annotation-config/autowired.html) | 必需依赖优先构造器注入；唯一构造器可省Autowired | 字段或setter注入不受支持，或所有注入都必须加Autowired |
| [MyBatis-Plus安装](https://baomidou.com/getting-started/install/)、[持久层接口](https://baomidou.com/guides/data-interface/) | 匹配Boot大版本的Starter，复用Mapper与参数化查询；业务逻辑不放Mapper | 所有入门项目都必须增加Repository、IService或通用基类 |
| [RuoYi-Vue控制器](https://github.com/yangzongzhuan/RuoYi-Vue/blob/master/ruoyi-admin/src/main/java/com/ruoyi/web/controller/system/SysUserController.java) | Controller调用Service，按业务组织接口，复用统一结果 | 其中字段注入、AjaxResult和基础控制器都是唯一标准 |
| [RuoYi-Vue-Plus控制器](https://github.com/dromara/RuoYi-Vue-Plus/blob/6.X/ruoyi-modules/ruoyi-system/src/main/java/org/dromara/system/controller/system/SysUserController.java)、[Service](https://github.com/dromara/RuoYi-Vue-Plus/blob/6.X/ruoyi-modules/ruoyi-system/src/main/java/org/dromara/system/service/impl/SysUserServiceImpl.java)、[R](https://github.com/dromara/RuoYi-Vue-Plus/blob/6.X/ruoyi-common/ruoyi-common-core/src/main/java/org/dromara/common/core/domain/R.java) | final依赖与构造器、Controller/Service/Mapper职责、集中结果工厂 | 本课必须引入Lombok、BO/VO转换、多租户、权限框架或复制整套基类；R的业务码会自动设置HTTP状态 |

## 工程与命名

- Spring Boot应用配置统一使用application.yml，层级使用空格缩进，不用制表符；密码、编号等有字符串含义的值加引号。同步笔记、资源路径和打包产物，不混留同用途的application.properties产生覆盖。Spring Boot官方支持两种格式，此处YAML优先是本skill的项目约定。[官方外部配置说明](https://docs.spring.io/spring-boot/reference/features/external-config.html)
- 沿用已经选择的构建工具、JDK、Boot和包根。Maven坐标与Java包名是不同配置，不能因GroupId不同就擅自重命名包；源码路径、package、目录树和导入必须一致。启动类放在合适根包，说明组件与Mapper扫描方式。
- 类名用UpperCamelCase，方法与变量用lowerCamelCase，包名用小写。按对象和职责命名，例如ActivityController、ActivityService、ActivityMapper、Activity；不额外堆Manager/Helper/Util等空转层。Controller类名或Mapper类型名不决定URL必须逐字相同。
- 按[目录、文件与职责选择](beginner-reasoning.md#目录文件与职责选择)检查分包与命名，不能只因既有项目采用controller/service/mapper/entity/dto就照搬或延续职责错放；按业务模块组织的项目也按实际调用与共享边界判断，不强制搬迁。统一响应外层属于跨业务公共契约，采用分层包结构时优先放在common等公共包；具体业务请求和响应可按既定风格放入dto，使用ActivityCreateRequest、ActivityUpdateRequest、ActivityResponse等名称。已有共享模块或BO/VO体系先核对其职责，不另起一套重复结构；common与dto不是Spring规定的固定包名，未获迁移授权不搬动已定包结构。
- 使用Boot依赖管理或已选BOM管理兼容版本；只有需要独立控制的依赖显式锁版本，并解释原因。MP Starter按Boot大版本选择，不重复叠加其他MyBatis Starter；不能因国内项目用了某组件就全部复制依赖。

## 职责与注入

- 正式业务的Controller负责HTTP输入、校验入口、调用业务服务与组织HTTP结果；Service负责业务规则、组合操作和事务边界；Mapper负责数据库访问，实体表达持久化结构。SQL或业务规则不要散落页面与Controller，不在Mapper编排报名、扣减或跨表业务。
- 新写Spring组件的必需依赖优先通过构造器传入，并用final表达构造后不替换；唯一构造器无需冗余Autowired。入门先给出明确构造器；已有项目用RequiredArgsConstructor时说明生成关系，不为省几行代码擅自引入Lombok。setter注入可用于确有需要的可选依赖，旧项目字段注入不因该推荐自动迁移。
- 不用自己new Spring管理的Service/Mapper来绕过容器。是否拆Service接口与实现，沿用项目规模和既定方案；不强迫所有Service继承IService，也不因为只有一次调用就堆一套无独立职责的接口和基类。
- 教学阶段可先完成最小查询链，再在业务组合与复用出现时引入Service。必须说明过渡范围并对照大纲；已经确定“建表后直接查询”的课节，不为套完整层级提前引入Service、全局异常、登录或事务。新增独立机制仍过跨课节五维检查。

## 实体、输入输出与record

- 持久化实体、请求输入、业务输出、统一响应外层分别说明实际职责，不只翻译名称。新增请求只接收允许客户端控制的字段，不让角色、归属用户等由任意输入覆盖；响应不得意外暴露密码等内部字段。
- MyBatis-Plus实体按实际映射方式选择JavaBean、构造映射或项目既有方案，说明主键策略、列名到属性映射、时间类型与访问方法的作用。JavaBean是稳妥的入门选择；Lombok是否使用按已定环境决定，不宣称所有Java实体都只能有setter。
- record是Java官方提供的数据承载形式，不是所有DTO或响应的默认替代品。首次选择时，在声明之前说明当前选择理由及普通类也可用，讲清本例实际使用的构造／访问方式与必要的不可变限制；equals/hashCode/toString等生成机制按使用需要说明或给参考，不要求初次使用一次讲齐。需要可变属性或框架填值时不得机械套record。[Java record说明](https://docs.oracle.com/en/java/javase/25/language/records.html)
- 不为实现几处查询一开始就堆转换框架或通用反射复制。早期实体仅含可公开展示字段时，可按既定方案直接返回；引入敏感字段或输入输出差异后，再使用明确的请求与响应类型，并同步调用方。

## 统一响应与异常

- 仅在项目已采用统一响应、或本篇目标就是设计统一契约时适用；不把所有Spring单点演示都包装成自定义结果。外层集中定义、复用工厂方法，不在每个Controller手工拼Map或新建一套格式。
- 沿用项目已定命名（例如 `Response.success()/Response.error()` 及 `code/msg/data`，成功码 200），不因其他参考项目使用 `R.ok/fail` 或 `message` 而擅自更改。分页放入既定业务结构，不重复包装两层结果。
- 必须区分正文业务码与真实HTTP状态。Response.error本身不能设置HTTP404；由ResponseEntity、ResponseStatus或已有异常处理机制完成HTTP状态和必要响应头。不能在本课用HTTP200包装明确的404/500错误。[Spring ResponseEntity说明](https://docs.spring.io/spring-framework/reference/web/webmvc/mvc-controller/ann-methods/responseentity.html)
- 接入全局异常机制后，业务层用项目已定业务异常表达失败，由处理器统一转换；不在每个Controller重复try/catch，不用catch后返回null或成功对象掩盖错误。保留服务端日志，客户端不暴露SQL、堆栈或原始内部异常；按当前功能核对参数、业务与未知异常。
- 尚未教全局异常时，允许最小Controller用显式分支返回查空404，不把Python的HTTPException/BusinessError规范原样套给Spring。全局异常应在实际需要并已确认的课节引入。

## 持久化、事务与验证

- 简单CRUD优先复用当前框架能力，MP主键查询用selectById，条件值采用参数绑定。跨表等确需自定义SQL时明确原因；不得直接拼接外部输入形成SQL，不能因使用ORM就声称任意自定义SQL都安全。
- 多步写入的事务边界放在相应业务操作，核对异常类型与回滚条件、代理调用能否生效；不能把@Transactional当成所有方法默认生效，或捕获异常后成功返回却仍声称已回滚。按本节目标选择回滚范围，不机械要求每个方法rollbackFor=Exception.class。[Spring事务说明](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/annotations.html)
- 事务与唯一约束各自承担不同职责，事务不自动保证并发计数或名额正确；并发保护和课程简化按已有并发参考处理，不为本规范擅自加锁或扩展课程。
- 按正文增量拼装、编译并运行。核对实际数据库行、SQL参数、成功/查空/相关错误、真实HTTP状态及前端字段；声称联调必须用实际后端和数据源。只验证了模拟错误、另一数据库版本或临时端口时如实注明；不因构建通过就宣称业务运行正确。

## 默认检查与人工必查

`check_notes.py` 默认调用java_gates.py，扫描Markdown的java围栏，不执行Java，也不扫描裸源码。源码同步任务仍须按职责、版本、实体映射、协议及实际运行逐项核对。

| 编号 | 级别 | 识别与处理 |
| --- | --- | --- |
| JAVA201 | WARN | 常见Autowired/Resource字段注入；按官方推荐优先构造器，既有项目或可选依赖按实际说明，不判为语法错误 |
| JAVA202 | ERROR | 将Response.error(400—599,...)直接装入ResponseEntity.ok(...)或ok().body(...)，与真实错误HTTP状态约定冲突 |
| JAVA203 | WARN | 直接return Response.error(...)；人工核对ResponseStatus、已有响应对象或其他设置状态的机制，不能单凭正文码断言HTTP状态 |

机械规则只识别常见字面形式；限定名、动态码值、别名、自定义客户端、跨块定义和高级注解可能不在覆盖范围。未命中不能证明分层、record理由、SQL安全、事务或错误处理正确，这些始终是必查项；Java长实现的注释质量也人工核对，不谎称现有COM201自动覆盖了Java。

对照示例、既有契约或已确认不同方案，可在紧邻的一个Java围栏前使用 `<!-- formal-docs: java-gate-ignore rules="JAVA202" reason="旧接口对照" -->`，只对列出规则生效并输出INFO。原因须非空且具体，不设字数门槛，理由是否成立仍须人工核对；不能批量豁免主线或通过项目配置全局关闭。审稿、改稿与源码同步的权限按主入口和用户已有授权执行；明确只报告时不修改。
