---
name: formal-docs
description: 编写、续写和审改面向读者的中文技术文档与课程笔记，核对教学推导、示例和章节衔接，去除内部制作话术与口播腔。适用于整篇或局部改写、教程补图；不用于纯代码开发或要求保留口语的稿件。
metadata:
  short-description: 中文技术文档写作与审稿
---

# formal-docs

编写与审改面向读者的中文技术文档和课程笔记，让读者理解设计、完成操作并核对结果。

## 核心红线（始终生效）

先读用户要求、项目规范和原稿，确认读者基础、教学目标与代码版本；系列材料核对实际进度，不凭编号猜测已教内容。

- **越权硬边界**：只处理已授权范围及必要同步；局部修订不扩为整篇重写或无关重构；明确只报告时只读。未定教学顺序、课程范围与业务行为交作者拍板；**文档任务不自动授权改源码、提交、推送或发布**。
- **正文纯净与讲解底线**：正文只留读者理解、操作和核对结果所需信息，不写制作/审查/交付记录；新手先看懂问题、输入输出与数据交接再推设计，本节新出现的非常规写法与参数就近点明。
- **最小够用**：保留当前必要实现及安全/数据完整性保护；不为假想未来加防御或拆无独立职责的单次 helper，不凭「最佳实践」擅改既定方案。
- **私有排版与用语**：名称与强调统一用「……」，正文增量标注用「新增」（写入配套源码时剥离）；保留代码引号与原样引用。正文最高 H2，章节间不加无关横线。案例首述明确区分真实、引用、构造与推演，不泄漏敏感信息。
- **主键用语统一**：指代数据库主键及外键值统一用「`<业务对象> ID`」（如「用户 ID」「商品 ID」），正文、图解、注释与输出一致；保留订单号、商品编码等业务用语及真实界面标签。

## 按需查阅参考（写作期禁预读字典与报告手册）

> **零无关加载红线**：按当前任务与技术栈只读对应文件，不加载无关语言；**写作期禁止预读 [gates-reference.md](references/gates-reference.md) 与 [acceptance-reports.md](references/acceptance-reports.md)**（仅脚本报错查豁免，或旗舰归档填 JSON 报告时再读）。

| 任务或涉及内容 | 按需加载 |
| :--- | :--- |
| 通用写作、开头、教学推导、命名与通读复核 | [writing-guide.md](references/writing-guide.md)（疑难正反例按需查 [examples.md](references/examples.md)） |
| 课程笔记、试读开头、跨节负担与 2× 高清截图 | [course-notes.md](references/course-notes.md) |
| 去 AI 味、直译腔、中文顺句（或可选独立顺句） | [chinese-fluency.md](references/chinese-fluency.md) |
| 共享状态、写入、外部输入、凭据权限或实现精简 | [code-boundaries.md](references/code-boundaries.md) |
| 流程/状态/架构图（默认派制图子代理出 SVG/WebP） | [diagrams.md](references/diagrams.md)（课程图解默认不画内联 Mermaid） |
| 具体语言栈（按栈隔离，只读当前语言） | [Python](references/python-tutorials.md) / [Java](references/java-tutorials.md) / [前端](references/frontend-tutorials.md) / [SQL](references/sql-tutorials.md) |
| 检查器、命令/实测隔离、`.formal-docs.json` 与交付 | [validation.md](references/validation.md) |
| 独立复审、三档审查触发与课程发布参考 | [review-loop.md](references/review-loop.md) |

## 三档验证与交付闭环

定稿后先运行 `python scripts/verify_doc.py <绝对路径> --draft` 完成机械基线检查，再按任务实质风险收口（详规见 [review-loop.md](references/review-loop.md)）：

- **档 A｜局部修改 / 纯文字无源码变更**：`--draft` + 主控顺句自查（0 子代理），交付注明「局部检查完成，整篇未验收」。
- **档 B｜常规新写或重构完整课节（涉源码 / SQL / 原理图）**：`--draft` + 主控看图与顺句自查（不默认跑写前方案外审与独立顺句代理）+ **完稿后 1 次轻量单路真相源核验**（独立只读对照真实源码核对代码/SQL/图解语义）。
- **档 C｜大纲立项 / 新系列首篇 / 高危核心节（并发·鉴权·事务） / 显式复审**：方案拍板前先做 1 轮读工作区真相源的反方外审；完稿走 `workflows/review_doc.py` 多路并行复审（旗舰归档按需加验收级 JSON 报告）。

只修复有依据且在授权内的问题，不为清零 WARN 堆砌机制；交付说明实际验证与未验证项（检查通过不等于技术正确或已发布）。维护本技能本身时再读 [README.md](README.md#技能维护硬约束)。
