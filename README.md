# formal-docs

一个给 AI 编码助手用的中文文档写作与审稿技能：把**面向内部或口播**的内容，改写成**面向读者**的正式中文文档，并带一个可自动运行的检查器。

## 它解决什么

内部讲稿、录制脚本、口播整理稿里常带着读者看不懂的东西：

* 内部流程用语（“讲解点”“带敲提示”“不敲”“本集”“讲解 3~5 分钟”）；
* 口播腔（“我们来看一下”“很简单”“你会发现”）；
* 人称代词（你 / 我 / 您 / 大家）；
* 对内部产物的称呼（各项目自定义）；
* 排版问题（中英文空格、引号混用、连续空行）。

本技能把这些整理成一套可复用的规则，并提供脚本机械校验。

## 新手课程的教学推导

新手课程先让读者迅速找到本节为何值得学、学什么和能做到什么，用适度强调与分段突出重点，再给本节实际能得到的输入与输出，带读者演练一次数据处理，再推导步骤、图、字段和数据结构，最后进入代码与运行。不能只给现成方案、字段译名或“模块化、扩展性”等抽象理由。[教学推导参考](references/beginner-reasoning.md)提供流程、图、字段、结构及空泛解释的正反例，写作和整篇审查时必读。

完整新手课程除原有检查外，还执行 `python scripts/check_teaching.py note.md --scan-only --report teaching-review.json` 生成待复核项，填写后用 `--review teaching-review.json` 校验。每篇核对学习目的、重点扫读、已有基础、具体输入输出、过程演练及设计承接；Mermaid 图和明确的 Python 数据结构另列复核项。图和结构允许引用先前小节的推导，并要求说明与当前对象的具体关联，避免重复正文。理由与完整原句必须对应当前文稿，空记录、待处理项和过期记录不能通过。它约束复核流程，不自动判定教学正确，不依靠“因为/所以”等关键词放行。局部文字修改只核对受影响维度，不要求重做整篇。

## 组成

```
formal-docs/
  SKILL.md                        # 关键约束与按需读取入口
  references/
    banned-phrases.md             # 禁用词分组与替换建议
    default-rules.json            # 检查器的通用扫描规则
    structure-template.md         # 文档骨架
    examples.md                   # before → after 对照
    course-notes.md               # 初学者系列实操课约定
    python-tutorials.md           # Python 环境与命令
    command-validation.md         # Redis / SQL / shell 验证流程
    diagrams.md                   # 图解细节
    example-validation.md         # 日常示例验证与交叉核对
    review-loop.md                # 复审：单独触发的多代理审改闭环
    course-review-to-publish.md    # 课程复审到发布的可选参考，不自动执行
  scripts/
    check_notes.py                # 自检脚本
    reading_burden.py             # 阅读候选、开头复核与默认交付闸门
    code_comments.py              # 大段实现代码的注释最低闸门 COM201
    evidence_framing.py           # 开头证据边界的保守 WARN，不验证来源真实性
    python_gates.py               # Python 与框架静态闸门，不执行示例
    extract_blocks.py             # 只读抽取命令与输出，不执行
  tests/
    test_check_notes.py           # 回归测试
    test_reading_burden.py        # 候选边界、复核失效与默认交付闸门回归
    test_opening_review.py        # 开头证据、空泛理由、灵活入口与失效记录回归
    test_evidence_framing.py      # 假设/来源首述、后置声明、确定措辞及误报边界
    test_code_comments.py         # 注释闸门、字符串与配置例外回归
    test_extract_blocks.py        # 抽取工具回归测试
    test_fastapi_annotations.py   # FastAPI 参数声明闸门回归
    test_python_gates.py          # 官方 API、导入与异常闸门回归
    test_api_transaction_gates.py # 接口说明与读写事务闸门回归
    test_error_layer_gates.py     # API 与非 API 业务错误分层闸门回归
    test_concurrency_security_gates.py # 并发和动态 SQL 风险提示回归
```

## 安装

把 `formal-docs/` 放到助手的技能目录。通用位置：

* `~/.agents/skills/formal-docs/`
* `~/.claude/skills/formal-docs/`
* `~/.config/opencode/skills/formal-docs/`（OpenCode）
* 项目内：`.opencode/skills/formal-docs/`

技能 ID 取目录名 `formal-docs`。

本机同时保留 `~/.agents/skills/formal-docs/` 与 `~/.codex/skills/formal-docs/` 时，以前者为维护主副本；规则、README、脚本、参考资料和测试修改后同步两处，避免同名技能执行不同版本。

## 使用

在对话里直接描述任务（会自动触发），或显式点名：

```
@formal-docs 审一下 docs/某笔记.md
```

默认流程是读取材料、写稿或修改、必要验证、机械检查与作者自检、交付。结构、运行操作、截图和示例验证按 `SKILL.md` 路由加载；新写完整文章与普通审稿均不自动派代理或进入复审。

[复审](references/review-loop.md) 是单独触发的流程，只有明确要求“复审”、多代理审改闭环或本任务已有明确授权时才执行。其模型配置、核实修改、针对性复审和停止条件集中在该文件。可用“对这篇笔记执行复审闭环，允许修改文档”触发；若只要求复审报告，则只报告、不修改。

[课程复审到发布参考](references/course-review-to-publish.md) 用于复审后建议临时验证、源码同步和发布的下一步，按需采用，不参与默认流程，也不扩展执行授权。

## 自检脚本

```bash
python scripts/check_notes.py docs/note.md
```

输出按 `ERROR / WARN / INFO` 分级并带行号，有 ERROR 时退出码为 1。

命令默认执行[阅读负担与交付闸门](references/reading-burden.md)：有正文时须记录开头的读者入口、概念前置和正文承接，不强制故事、反问或固定结构。连续解释、长记录、状态变化和数值比较只产生阅读候选，不按字数或图数判错；开头或候选未复核、理由空泛或记录过期则以 ERROR 阻止通过。`--scan-only --reading-report reading-review.json` 生成同一份待复核报告，`--reading-review reading-review.json` 校验具体理由与原句；扫描模式退出码 0 不表示交付通过。详见该参考的范围、记录格式与灵敏度说明。

COM201 拦截达到 20 行有效代码且完全没有说明性注释的实现围栏；纯导入、配置和原始输出除外，函数用途 docstring 不能代替实现注释。当前支持语言、计数与覆盖边界见[代码呈现与注释闸门](references/structure-template.md#代码呈现与注释闸门)。机械通过后仍须人工判断业务分支、数据来源和异常处理是否解释充分。

图文课程的多步流程必须使用目标站点能渲染的图解。检查器对纯文本围栏中两行以上的 `→` 流程报 ERROR；发布前还须人工核对单行或列表式流程，并确认 Mermaid 或图片在目标站点实际显示。

FastAPI 教程默认启用参数声明闸门：Python 围栏中的旧式 `Query`、`Path`、`Depends` 参数默认值报 ERROR，要求采用 `Annotated`。当前版本写作、修改与审查交付前必须运行检查；规则、单块例外与覆盖边界见 [FastAPI 参数声明闸门](references/banned-phrases.md#fastapi-参数声明闸门)。

Python 代码还检查 PEP 8 导入、裸 except、Pydantic 2 旧 API/配置、SQLAlchemy 2 旧查询/执行、FastAPI 旧生命周期与异常回调等。版本识别、官方依据、逐规则例外及无法机械判断的内容见 [Python 与框架闸门](references/python-gates.md)。

课程约定同时启用 FA203（业务路由显式填写非空 `summary`、`description`）、SA203（只读查询不显式回滚）、SA204（拥有提交边界的写操作保留异常回滚）。识别自动回滚的 `begin()` 上下文；动态说明或无法判断的 SQL 需人工核对。细则见上述闸门文档。

统一响应项目还启用 ERR202：API 层直接判断的失败使用 `raise HTTPException`，Service 等非 API 业务层使用 `BusinessError`，由统一异常处理器生成错误响应并设置真实 HTTP 状态码；不能只返回带错误 code 的普通响应模型。

涉及共享状态、数据库写入、外部输入、凭据或权限的教程，交付前必查 [并发与安全边界](references/concurrency-security.md)。CON201 提示先读后写候选，SEC201 提示动态 SQL；二者仅 WARN，不自动判定漏洞或证明安全。免费入门课保留当前简单实现和必要约束，讲清关键并发限制即可；VIP 付费实战课按业务目标实现并验证必要的并发控制。基本安全底线不分收费与否，静态提示不按收费标签自动切换。按定位完成人工核对后，可以保留有依据的风险提示。

常用参数：

```bash
python scripts/check_notes.py docs/          # 目录内所有 .md
python scripts/check_notes.py docs/note.md --space      # 强制检查中英文空格
python scripts/check_notes.py docs/note.md --no-space   # 强制关闭
python scripts/check_notes.py docs/note.md --config .formal-docs.json
```

检查项：H1（ATX / Setext / HTML，ERROR）、编码损坏、配置用语、人称、可选标题编号、代码围栏配对与语言、连续空行、引号风格混用、行尾空白、可选的中英文空格。`markdown` / `md` 围栏扫描文风；`text` / `txt` / `output`、代码与提示词围栏跳过文风，保留原始输出，仍检查编码与围栏闭合。围栏和行内代码中的示例 H1 不会触发禁令。密钥、路径/链接有效性、语气仍需人工判断。

## 项目配置

在项目根放 `.formal-docs.json`，脚本会从文档目录向上自动查找：

```json
{
  "banned": ["仅内部使用的模块名", "对照版"],
  "allow_line_patterns": ["INSERT INTO", "VALUES \\("],
  "person_style": "neutral",
  "space_check": false,
  "numbered_headings": "auto",
  "first_heading_number": 1,
  "check_link_labels": false,
  "check_troubleshooting_identifiers": false
}
```

人称策略可用 `--person-style neutral|instructional|preserve` 覆盖项目配置；默认保持中性文风，操作教程可允许第二人称。详细配置见 `references/banned-phrases.md`。结构按受众和项目约定选择，不强制套固定骨架。

## 命令块抽取

```bash
python scripts/extract_blocks.py docs/note.md --language bash
```

只输出 JSON，不运行文档里的命令。保留行号、原始输入和空行；未找到紧随的输出围栏时返回 null。执行器选择、隔离环境、结果比较与验证记录见 `references/command-validation.md`。

课程时长和 Python 安装细节按需读取，不用于所有技术文档。可选 `check_link_labels` 与 `check_troubleshooting_identifiers` 只生成 INFO 提醒，不确认语言、官方性或语义错误，也不访问网络。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 许可

MIT
