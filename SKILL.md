---
name: formal-docs
description: 编写、续写和审改面向读者的中文技术文档与课程笔记，核对教学推导、示例和章节衔接，去除内部制作话术与口播腔。适用于整篇或局部改写、教程补图；不用于纯代码开发或要求保留口语的稿件。
metadata:
  short-description: 中文技术文档写作与审稿
---

# formal-docs

编写与审改面向读者的中文技术文档和课程笔记，让读者理解设计、完成操作并核对结果。

## 范围与核心约束

先读用户要求、项目规范和原稿，确认读者基础、教学目标及当前代码版本；系列材料核对实际进度，不凭编号猜测已教或已发布内容。

- 只处理已授权内容及必要同步。局部任务不扩为整篇重写或无关重构；明确只报告时只读，已授权的常规修正直接完成。
- 未定的教学顺序、课程范围、技术与业务行为交作者选择；文档任务不自动授权改源码、提交、推送、发布或外发。
- 正文只保留理解、操作和判断结果需要的信息，不写制作、审查或交付记录；逐句核对必要性。
- 新手先看懂要解决的问题、具体输入输出及数据交接，再理解设计；本节新出现的非常规写法、库参数与设计差异须就近点明，不以术语定义、代码跑通或报告齐全代替讲解。
- 保留当前必要实现及权限、数据完整性保护；不为假想或未来需求增加机制、防御或默认值兜底，不为表面整洁拆出无独立职责的单次调用辅助函数或中间层，不凭「最佳实践」擅改既定方案。
- 名称与强调统一用「……」，代码增量标记也用「新增」；保留语法引号和原样引用。正文最高H2，章节间不加无关横线。案例首述区分真实、引用、构造与推演，不泄漏敏感信息。
- 指代数据库表主键的值及引用该主键的外键值时，统一用「`<业务对象> ID`」写法（如「用户 ID」「商品 ID」），正文、图解、示例注释和输出用语一致。保留订单号、商品编码、序号等业务用语及实际界面标签。

## 先选任务入口

按两阶段推进，避免写作与填表互相干扰：
- **阶段一（内容与代码态）**：只读下方匹配任务与技术栈的小节，专心完成内容判断、写作/修订与示例核对；**此阶段不加载报告格式文档**（如 `teaching-report.md`、`review-reports.md` 及 `validation.md` 的字段细则）。
- **阶段二（验证与交付态）**：正文与代码定稿后，再读[检查与交付](references/validation.md)运行检查器并按需填写报告；若暴露实质问题再回改正文。

新写、续写或整篇审查须覆盖对应任务的全部适用判断。用户要求「通读全文」或检查全文是否自然、好懂时，执行[通读与可读性复核](references/structure-template.md#通读与可读性复核)，再按任务加载下表的其他适用内容。

| 本轮任务 | 起点与范围 |
| --- | --- |
| 局部文字或格式 | 按[局部修订](references/structure-template.md#技术说明与局部修订)核对受影响内容，疑难表述查[相应正反例](references/examples.md)，不因此重审全文 |
| 开头与学习目的 | [开头入口](references/structure-template.md#开头的读者入口)及[教学推导](references/beginner-reasoning.md#固定复核流程灵活组织正文)；系列课及试读追加[课程开头与试读](references/course-notes.md#课程开头与试读) |
| 局部改名 | [命名与字段解释](references/beginner-reasoning.md#命名与字段解释)，核对受影响引用、契约与必要回归 |
| 代码审查或实现精简 | [代码审查入口](references/code-review.md)，先判断需求、职责与行为，再查对应技术细则 |
| 新写、续写或整篇教学审查 | [结构与写作](references/structure-template.md)、[教学推导](references/beginner-reasoning.md)与[中文顺句](references/chinese-fluency.md#人工自查清单)的适用内容；课程追加[课程开头与试读](references/course-notes.md#课程开头与试读)、[操作与运行](references/course-notes.md#操作与运行)与[运行截图](references/course-notes.md#运行截图)，系列追加[课节分配](references/course-balance.md)。拟定课程大纲或任何新写／整篇重构课节的落稿与配图方案（含单节；配图须显式拆列「原理图」与「真实运行截图」，无界面变化须注明跳过理由）后、交付用户拍板前，默认先按[方案外审](references/course-balance.md#方案交付前的反方外审)调用外部异构模型在工作区先读真实源码、前序已发课节与本地真实证据再做反方外审，主控裁决修订后再呈交拍板；新写完整课节或长文跑完 `--draft` 后，默认按[两类审查分层](references/review-loop.md#直观核查与真相源事实核验分层)完成收口：①**直观核查**（可脱源）——派 1 个零上下文只读子代理按 `chinese-fluency.md` 做中文顺句核查并修订重跑 `--draft`（配图出图当下已由主控完成视觉直观核查）；②**终审外审**（严禁脱源盲审）——调用外部异构模型在工作区先读真实源码、前序已发课节、本地真实证据与本篇最终成图/成稿，交叉核验代码/SQL、并发与状态机、接口参数、图解技术语义、实测数字归因、外部库/工具行为（受限无网项标未验证交主控补验）与测试断言口径，主控逐条回读真相源裁决修订（大段重写顺手复核语感）并重跑 `--draft` 后交付；整篇审查涉及实现代码时，同时走代码审查入口 |
| 独立复审 | 在已授权范围加载[复审流程](references/review-loop.md)与[四大板块审核总清单](references/review-loop.md#四大板块审核总清单统一入口)（AGY 整篇独立复审优先走 `workflows/review_doc.py` 硬流水线）；局部任务不自动派全套复审代理，专项不扩成全篇闭环 |
| 去 AI 味、顺句或中文自然表达 | 按[人工自查清单](references/chinese-fluency.md#人工自查清单)核对（局部只查受影响段落）；仅在用户要求或已授权时加载[可选跨模型 SOP](references/chinese-fluency.md#可选跨模型独立顺句-sop)，已授权修改后重跑 `--draft` |

按锚点读取相关小节，遇到同级或上级标题时结束。判断所需的上下文可向前后扩展。多个入口指向同一规则时合并读取，适用判断仍须覆盖。

## 按代码与内容追加

| 涉及内容 | 按需加载 |
| --- | --- |
| Python代码 | [通用写法](references/python-tutorials.md#通用代码写法)；环境命令、HTTP参数、日志按该文件独立小节读取；CRUD分层与统一响应按需读[Web API约定](references/python-web-api.md)；[机械闸门细节](references/python-gates.md)在诊断命中项或使用例外时读取 |
| Java／前端（React·Vue）／MySQL | 对应[Java](references/java-tutorials.md)、[前端](references/frontend-tutorials.md)、[SQL](references/sql-tutorials.md)的小节；不加载无关语言 |
| 选型或工程写法疑义／示例运行 | 分别读[工程取证](references/example-validation.md#工程写法取证)或[运行核对](references/example-validation.md#运行与结果核对)；命令另查[命令验证](references/command-validation.md)，npm按专节 |
| 共享状态、写入、外部输入、凭据或权限 | 必查[并发与安全边界](references/concurrency-security.md)的相关内容，不以代码短或只读为理由省略适用风险判断，也不超出当前任务与课节范围强加非必要机制 |
| 数据流、分支、状态与图 | 判断[是否需要图解](references/diagrams.md#是否需要图解)、核对[图文语义](references/diagrams.md#图文语义核对)；在支持多模态看图的宿主统一派独立制图子代理调用定制制图技能／本地 SVG 脚本按[图型制作](references/diagrams.md#图型与制作)与[渲染交付](references/diagrams.md#渲染与交付)出定制 SVG/WebP 并看图目检（课程图解默认不画内联 Mermaid；仅降级或显式要求 Mermaid 时须满足 `DIAG106`） |
| 界面展示与运行截图 | 读[运行截图](references/course-notes.md#运行截图)；本地环境可达时由代理直接截高分图并目检归档，不在正文留 `<!-- 待截图 -->` 占位 |

## 验证与交付

先形成内容或代码判断，再按[检查分级](references/validation.md#检查分级)选择草稿级（`--draft`）或验收级验证当前版本，不围绕报告字段编造判断。含Python代码的修改和审查仍须运行当前文档机械检查；系列仍须核对课节分配。

只修复有依据且在授权内的问题；不为清零WARN增加机制或解释。报告实际验证和未验证项，检查通过不等于技术正确、真实跟学成功或已发布。后续发布建议按需查[发布参考](references/course-review-to-publish.md)，不自动执行。

## 技能维护硬约束

仅维护本技能时读取[维护约束与验证](README.md#技能维护硬约束)；常规文档任务不加载维护流程。
