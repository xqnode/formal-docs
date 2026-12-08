# formal-docs

面向 AI 编码助手的中文技术文档与课程笔记技能。支持写作、续写、局部修改和审改，关注读者能否理解设计、完成操作并核对结果。

## 使用

把整个目录安装到助手支持的技能目录，例如 `~/.agents/skills/formal-docs/` 或 `~/.codex/skills/formal-docs/`。在对话中点名 `formal-docs`，或直接提出适用的文档任务。

示例：

- 「用 formal-docs 整理这篇课程笔记，保留现有教学顺序。」
- 「只修改开头，让新手知道本节解决什么问题。」
- 「审查这篇笔记与前后课节的衔接，只报告问题。」
- 「对这篇笔记做独立复审，允许修复不改变既定方案的问题。」

默认不启动子代理；独立复审与修订按用户授权执行。不从文档任务推导修改源码、提交或发布权限。

## 资料组织

| 位置 | 职责 |
| --- | --- |
| [SKILL.md](SKILL.md) | 任务范围、共用原则、按任务与技术栈选择资料 |
| [代码审查入口](references/code-review.md) | 先形成代码判断，再按问题读取所属细则 |
| [教学检查与报告](references/teaching-report.md) | 教学与跨课节报告操作、字段和失效要求；判断后读取 |
| `references/` | 教学设计、语言／框架约定、示例验证及专项流程；由主入口按需路由 |
| [检查与交付](references/validation.md) | 检查器选择、报告生成、退出码与人工核对 |
| `scripts/` | 本机静态扫描、报告验证、复审预检（`review_preflight.py`）与只读代码块抽取；不运行文档中的业务代码 |
| `workflows/` | Antigravity 可选 `run_workflow` 编排层（如只读并行盲审 `review_doc.py`）；不影响 Codex/Claude Code 使用 |
| `tests/` | 检查器的行为与误报边界回归测试 |

规则的详细定义保留在所属参考文件，README 不另列一份规则清单。长文风正反例仅在需要时读取。

## 检查入口

在技能目录运行，文档与报告使用绝对路径（推荐通过 `scripts/verify_doc.py` 统一编排，也可直接调用 `check_notes.py`）：

```bash
python scripts/verify_doc.py /absolute/path/note.md --draft
python scripts/check_notes.py /absolute/path/note.md
```

日常写作、局部修改与常规交付优先加 `--draft` 走草稿级（机械检查 + 防劝退硬闸门），配合人工通读或独立盲审；旗舰大课终版归档或明确要求完整证据链时，再用默认命令走验收级 JSON 报告（见[检查与交付](references/validation.md#检查分级)）。静态检查不替代实际运行和教学判断。

文风、编号、版本等项目配置见[配置说明](references/banned-phrases.md#项目配置-formal-docsjson)。抽取命令与相邻输出时使用：

```bash
python scripts/extract_blocks.py /absolute/path/note.md --language bash
```

该工具只输出 JSON，不执行抽取的命令；执行环境与结果核对见[命令验证](references/command-validation.md)。

## 技能维护硬约束

以下约束适用于后续对本技能的所有维护，包括新增规则、局部补丁和结构调整：

- **先规划归属，再修改**：确定本次解决的问题、规则所属文件、影响范围和验证方式；不得只因出现一次问题就把局部经验追加为通用硬规则。
- **保持分层与单一归属**：`SKILL.md` 只保留共用原则、决策与加载入口；细则、示例、报告结构和例外归对应参考；README 只负责使用与维护说明。不得将细则重新堆回主入口，或在多处复制维护同一规则。
- **新增前先查重**：已有规则能够覆盖时直接修正所属位置；只有职责确实独立才新增文件，并写明加载条件，避免入口、文件和检查步骤无计划增长。
- **整理不改变既定语义**：保留用户已确认约定、权限边界和检查能力；不得为缩短篇幅删除必要约束，也不得为消除检查失败擅自放宽闸门。实质改变既定方案须先说明影响并取得确认，已有授权直接沿用。
- **改后核对结构与效果**：检查重复、遗漏、相对链接、标题锚点及受影响的真实任务路径；移动内容先查引用者，必要时保留旧入口跳转。验证按变动范围执行，不为措辞小改默认启动全量独立审查。
- **验证并同步后交付**：按[维护与验证](README.md#维护与验证)完成适用测试、三处差异核对和同步，保留未提交内容；报告实际验证及限制。未完成必要检查不得宣称维护完成，提交与推送仍需用户授权。

## 维护与验证

本机维护主副本为 `C:/Users/Administrator/.agents/skills/formal-docs/`，安装副本为 `C:/Users/Administrator/.codex/skills/formal-docs/`，维护仓库为 `D:/CodeDemos/Develop/formal-docs/`。修改前比较三处差异并保留未提交内容；修改后同步有关规则、README、脚本、参考和测试，核对内容一致，不覆盖 `.git`、计划记录或其他本地文件。

所有维护必须遵守 [技能维护硬约束](#技能维护硬约束)。新增通用规则需有可复用的实际依据并获得用户确认；本轮已授权的规范落实直接执行。

修改规则或脚本后运行：

```bash
python -m unittest discover -s tests -v
```

同步不等于提交或推送，仍按用户授权执行。

## 许可

MIT，见 [LICENSE](LICENSE)。
