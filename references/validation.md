# 检查与交付

形成内容或代码判断后再使用本页；提前扫描可定位问题，但报告字段不能代替判断。本页负责选择检查与组织验证；具体规则、报告结构和例外由对应参考文件维护。检查脚本使用 Python 3 标准库，以技能目录为执行目录，文档与报告路径使用绝对路径。

## 选择检查

| 检查 | 适用范围与入口 |
| --- | --- |
| `scripts/verify_doc.py` | 推荐的统一编排入口：按目录一键生成、迁移或校验 `check_notes.py` 与可选 `check_teaching.py` 报告，退出码严格透传，不放宽任何闸门 |
| `scripts/check_notes.py` | 文档机械检查，以及默认的阅读／开头复核与最小实现候选检查。含 Python 或 FastAPI 代码的写作、修改和审查必须对当前版本运行；其他文档按本次范围检查 |
| `scripts/check_teaching.py` | 新手完整教程的教学推导复核；系列课程同时绑定相邻材料和大纲，检查跨课节分配。设计原则见[教学推导](beginner-reasoning.md)与[课节分配](course-balance.md)，记录操作见[教学报告](teaching-report.md) |
| `scripts/check_minimal.py` | 实现新增或调整校验、防御、依赖、抽象，或专项检查过度设计时检查有关文件；若 `check_notes.py` 已覆盖同一范围，复用有效判断，不重复扫描。详见[最小实现](minimal-implementation.md) |

局部修订只复核受影响内容和必要回归；已有报告须核对是否仍适用。原文、候选或相邻课节变化导致报告失效时，按对应参考重新生成并复核，不能只改哈希、照抄旧结论或删除候选。

## 检查分级

| 级别 | 适用 | 命令 | 通过条件 | 交付措辞 |
| --- | --- | --- | --- | --- |
| 草稿级（日常主力） | 日常写作、局部修改、只报告审查、配合直观核查与真相源终审外审的常规交付 | `verify_doc.py` / `check_notes.py` 加 `--draft` | 无机械 ERROR（含 `RD201`–`RD205` 硬闸门） | 「草稿级检查完成，未填 JSON 复核报告」，附未复核候选数 |
| 验收级（旗舰归档） | 旗舰大课终版归档，或用户明确要求完整 JSON 证据链时 | 默认命令加 `--reading-review`、`--minimal-review`；完整新手教程另跑 `check_teaching.py --review` | 现有全部闸门 | 可宣称整篇验收通过 |

在 `check_notes.py` 中 `--draft` 与 `--scan-only` 互为别名；在 `verify_doc.py` 中二者分流（`--draft` 直接跑草稿级机械检查，`--scan-only` 用于生成报告且必须同时指定 `--report-dir`）。不带参数的默认命令就是验收级。**日常写作与常规交付优先采用「`--draft` 秒级机械检查 + 直观核查（看图/顺句）+ 真相源终审外审」的轻量主力闭环**，不强迫每次改动都手填整套 JSON 复核报告；仅在旗舰课程终版归档或用户显式要求完整验收记录时，再启用验收级 JSON 报告，避免把精力消耗在重复填表上。已有有效报告的局部修改可选用迁移刷新到验收级，不强制。

改稿后重新验收时，用迁移生成新报告，只重填受影响项：

```bash
python scripts/check_notes.py /absolute/path/note.md --draft --reading-report /absolute/path/reading-v2.json --reading-carry-from /absolute/path/reading-v1.json --minimal-report /absolute/path/minimal-v2.json --minimal-carry-from /absolute/path/minimal-v1.json
python scripts/check_teaching.py /absolute/path/note.md --draft --report /absolute/path/teaching-v2.json --carry-from /absolute/path/teaching-v1.json
```

迁移按内容指纹匹配旧判断：证据原句在新版本允许范围内唯一出现的沿用并改写行号，其余置为 pending 并写 `carry_note`。跨课节分配仅在相邻材料、大纲和 BAL101 信号均未变化时整体沿用。检测器版本、阅读灵敏度或文稿路径变化时拒绝迁移。新报告仍须按验收级命令验证。

## 检查器的边界

以下边界适用于本技能全部检查脚本与复核报告，各参考文件不再逐处重复：

- **只验证记录形式**：报告闸门核对记录是否完整、具体、定位正确并绑定当前原文与规则版本；不验证理由在语义或教学上是否成立，不证明读者能看懂、作者确已同意或填写人身份。`reviewed`、`retain` 等状态只表示判断已记录。
- **只做静态识别**：机械规则只识别常见写法，未命中不证明代码、结构或说明正确；不证明示例能运行、HTTP 状态正确、事务可靠、链接有效或教学清楚。候选只是复核入口，不代替逐项人工判断。
- **报告只新建**：扫描生成的报告拒绝覆盖已有文件；原文、相邻材料、大纲、规则版本或灵敏度变化后旧记录失效，须用新文件名重新扫描并核对变化项。报告留在协作目录，不进入读者正文。
- **草稿级不等于整篇验收**：`--draft`（即 `--scan-only`）退出码 0 只表示无机械 ERROR，不表示报告闸门通过；提供已有复核记录时不能同时使用该选项。
- **不扩大授权**：局部修订或单纯运行检查不自动启动子代理，也不自动改源码、改课节、提交或发布；新写完整课节或长文的默认闭环按 `SKILL.md` 执行，完整多路独立复审仅按[复审流程](review-loop.md)和用户授权执行。
- **不为过闸门造内容**：不得捏造演练、堆砌因果词、复制或换标点重复理由、截取词语充当证据、删除候选、改围栏语言或调高灵敏度来通过检查。

## 局部任务的检查范围

只改开头、个别段落或少量文字时，先界定修改及其影响范围，再按草稿级运行适用检查。脚本仍可扫描当前整篇文件；将发现区分为本次新增／受影响的问题与原已存在的范围外问题，不能因范围外候选自行扩写或重审全文。

没有历史报告时，不为局部交付补填整篇判断，也不伪造有效记录或关闭候选。处理范围内实质问题并完成必要验证后，可以交付「局部检查完成，整篇未验收」，同时说明实际命令、范围外发现及整篇闸门尚未通过。已有报告可按所属参考复用，但原文变化后的失效记录不能充当整篇通过依据。

范围内仍有实质问题或必要验证未完成时，继续处理或明确说明阻碍；不能用「局部」标签掩盖改动引入的问题。完整新写、续写或整篇审改仍须完成其适用的全部检查与记录。

## 运行文档检查

推荐直接用统一入口 `scripts/verify_doc.py` 编排（减少多条长路径命令试错，不改变底层闸门）：

```bash
# 草稿级
python scripts/verify_doc.py /absolute/path/note.md --draft
# 验收级扫描（新手完整教程加 --teaching；改稿迁移加 --carry-dir /absolute/path/reports-v1）
python scripts/verify_doc.py /absolute/path/note.md --scan-only --report-dir /absolute/path/reports-v1 --teaching
# 验收级校验
python scripts/verify_doc.py /absolute/path/note.md --review-dir /absolute/path/reports-v1 --teaching
```

需要单独运行底层脚本或自定义报告文件名时，先运行当前文档：

```bash
python scripts/check_notes.py /absolute/path/note.md
```

需要创建复核记录时，扫描生成新模板，再填写并验证：

```bash
python scripts/check_notes.py /absolute/path/note.md --scan-only --reading-report /absolute/path/reading-review.json --minimal-report /absolute/path/minimal-review.json
python scripts/check_notes.py /absolute/path/note.md --reading-review /absolute/path/reading-review.json --minimal-review /absolute/path/minimal-review.json
```

扫描只生成定位信息，不执行阅读和最小实现交付闸门；机械 ERROR 在扫描模式仍可导致非零。可一次传多个文件或目录。报告初始为待处理，填写规则分别见[阅读与开头复核](review-reports.md#阅读与开头复核报告)和[最小实现候选](review-reports.md#最小实现候选报告)。简单 README、索引和运行说明的简化边界也由该文件定义，不机械填写完整教程记录。

完整新手教程的教学检查独立执行，不能用 `check_notes.py` 替代；局部任务沿用上方范围规则。命令入口如下，报告字段只在需要填写时查[教学记录](teaching-report.md#教学记录与校验)：

```bash
python scripts/check_teaching.py /absolute/path/note.md --scan-only --report /absolute/path/teaching-review.json
python scripts/check_teaching.py /absolute/path/note.md --review /absolute/path/teaching-review.json
```

系列材料的自动发现、显式绑定与报告失效见[跨课节分配](teaching-report.md#默认检查方式)。缺少必要材料、作者尚未决定或调整未落实时如实报告，不标记已解决。

## 规则定位

- 文风、配置与扫描范围：[禁用词与配置](banned-phrases.md)。默认中性陈述，项目人称约定优先；配置不能关闭明确不可豁免的规则。
- 长代码、段落、状态和数值候选、开头记录、防劝退硬闸门（RD201–RD205，含禁止 `<details>` 折叠标签）及段落与视觉压迫闸门（RD301–RD309）：[阅读负担](reading-burden.md)。RD101–RD104 仅提示复核，RD201–RD205 与 RD301/RD302/RD304(≥260字)/RD305/RD306/RD308/RD309 在草稿级和验收级均报机械 ERROR（支持单块 `prose-ignore` 豁免），RD303/RD304(150–259字)/RD307 报 WARN 不阻断 `--draft`。
- 函数用途 docstring、版本 API、路由说明、读写事务和业务错误分层：[Python 检查规则](python-gates.md)。
- 实现代码的必要注释与 `COM201`–`COM203`（含结构化字段中文注释 `COM202` 与高分支 `if/except/finally` 漏注提示 `COM203`）：[代码呈现与注释](structure-template.md#代码呈现与注释闸门)。不能补一句无关注释来代替业务分支解释。
- 正文与表格的 Markdown 渲染安全（禁止裸 `<br>`、表格行内反引号中的 `\|`、`text` 块内宽 ASCII 表 `FMT301`、shell 内嵌多行交互长脚本 `FMT303` 与代码块逐行 `# 「新增」` 刷屏 `FMT304`；宽终端输出提示 `FMT302` 与编号续篇首句 `OPN101`）：[呈现与来源](structure-template.md#呈现与来源)、[运行截图](course-notes.md#运行截图)。
- 前端（React／Vue）、Java、MySQL：[前端](frontend-tutorials.md)、[Java](java-tutorials.md)、[SQL](sql-tutorials.md)各自维护约定与机械边界。
- npm 命令和 FastAPI 参数：[npm](command-validation.md#npm-命令闸门)、[FastAPI](python-gates.md#fastapi-参数声明闸门)各自维护主线写法与单块例外。
- 课程开头、操作与运行截图（含正文禁止 `<!-- 待截图 -->` 占位注释的机械阻断，以及有界面/接口验证却零真实位图截图的 `SHOT101` 告警）：[课程笔记](course-notes.md#运行截图)。

## 人工核对与交付

修复有效 ERROR；WARN、INFO 和候选按实际语境处理，不为静态清零删除必要保护或扩大任务。原文和示例中的既定例外必须有具体依据，不能通过改围栏语言、添加空泛豁免等方式绕过。

检查器的覆盖范围见[检查器的边界](#检查器的边界)。按[示例验证](example-validation.md)核对当前任务；有命令、图解和并发／权限内容时，追加对应验证。2–3 行的微型流程可用 `text` 箭头块直观示意，其余流程与结构图解优先使用定制 SVG/WebP 图片图解（仅降级或显式要求时使用经目标站点验证的 Mermaid）。

交付前逐句核对新增和修改的正文：删掉后若不影响读者理解、操作或判断结果，就删除。对含配图、表格或终端输出的成稿，交稿前由主控直接目检渲染图/预览效果，排查栏宽折行、留白与观感问题（不为此再叠加额外纯文本子代理）。

停下等待作者人工确认（如提交、打标签或发布前）时，除附精简核验回执（实质改动、实际验证、外审处置与未验证项）外，**主动给出「2 分钟主编扫读清单」**提醒作者快速拍板：

1. **开篇定调**：首段是否符合系列「上一节 → 本节目标」口吻与节奏；
2. **渲染观感**：图文、表格、代码与终端截图是否清晰无丑折行，呈现方式是否符合课程品味；
3. **风险收口**：外审逐条处置与未验证项是否可接受。

审查记录与报告留在协作目录，不进入学员正文。仅报告任务不因检查发现问题自动获得修改授权，已有用户及项目授权继续有效。
