# 检查、实测与交付规范

先形成内容或代码判断，再运行本页检查器；检查脚本均基于 Python 3 标准库，在技能目录运行，文档与报告用绝对路径。

## 检查分级与统一命令

| 级别 | 适用场景 | 命令 | 交付措辞 |
| :--- | :--- | :--- | :--- |
| **草稿级（日常主力）** | 日常写作、局部修改、只报告审查与常规课节交付 | `python scripts/verify_doc.py /abs/note.md --draft` | 「草稿级检查完成，未填 JSON 复核报告」（附未复核候选数） |
| **验收级（旗舰归档）** | 旗舰大课终版归档或用户明确要求完整 JSON 证据链 | `verify_doc.py` 不加 `--draft`（搭配 `--scan-only --report-dir` / `--review-dir`，新手课加 `--teaching`） | 可宣称「整篇验收通过」 |

- `verify_doc.py` 中 `--draft` 直接跑草稿级机械检查（含 `RD201`–`RD205` 与 `RD301`–`RD309` 硬闸门），`--scan-only` 须配 `--report-dir` 生成 JSON 模板；改稿迁移旧判断加 `--carry-dir /abs/reports-v1`（或底层 `check_notes.py` / `check_teaching.py` 的 `--*-carry-from`）。验收级 JSON 字段与填表细则仅在触发验收级时查阅 [acceptance-reports.md](acceptance-reports.md)。
- **局部任务边界**：只改局部时可扫整篇但须区分「本次受影响问题」与「范围外存量问题」，不为范围外候选扩改全文；交付措辞为「局部检查完成，整篇未验收」。
- **检查器通用边界**：静态检查不执行代码、不验证技术正确或运行成功；未命中不等于合格；报告只新建不覆盖；不为清零 WARN 删必要保护或编造解释。

## 命令抽取与本地实测隔离

- **只读抽取命令块**：`python scripts/extract_blocks.py /abs/note.md --language bash [--language sql]`，输出 JSON，不执行命令。
- **本地 `.temp` 目录与缓存隔离**：作者侧实测笔记代码与命令统一放在项目根目录 `.temp/`，启动前将进程临时目录与工具缓存全部指向 `.temp/`（Windows：`TEMP`/`TMP`，类 Unix：`TMPDIR`；uv：`UV_CACHE_DIR`、`UV_PYTHON_INSTALL_DIR`；npm：`npm_config_cache`）。
- **实验与结果比对要点**：
  - Redis 独立进程示例：`redis-server --bind 127.0.0.1 --port 6399 --save "" --appendonly no`；TTL 倒计时用合理误差并单独核对 `-1`/`-2`（负数状态不纳入误差范围）。
  - 同一编号或名称在不同配置/切分模式下指向不同内容时，正文引用须带模式标签（如「`naive` 模式的 `[C09]`」）。
  - 配置格式偏好：Spring Boot 优先 `application.yml`，FastAPI 优先 `.env` + `pydantic-settings`；评估篇幅按 Unicode 字符并拆分正文与代码块。
  - **可复用历史实测，但代码/环境变更须重跑受影响范围**；无记录且无法实测的改条件说法或列为未验证项。
- **npm 与跨平台命令闸门**：
  - `CMD201` (ERROR)：正文与主线禁 `npm.cmd`。仅在排错小节（标题含排错/排查/故障/常见问题/报错/`troubleshoot`）紧邻围栏上方可单块豁免：`<!-- formal-docs: npm-cmd-troubleshooting reason="..." -->`。
  - `CMD202` (WARN)：主线终端围栏出现 `Set-Clipboard`/`pbcopy`/`xclip`/`Invoke-RestMethod`/`Get-Content` 等单系统专属命令时提示改跨平台命令。

## 项目配置 `.formal-docs.json`

放项目根目录（脚本自动向上查找，或用 `--config` 指定）：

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

- `person_style`：`neutral`（默认，查 `[你我您]`）/ `instructional`（允许「你」「我们」，仍提示「我」）/ `preserve`（不查人称）；`allow_line_patterns` 仅豁免人称检查，不豁免禁用词或代码闸门。
- `python_api_versions`、`python_complexity`、`doc_complexity`、`reading_burden`、`allow_details`、`document_kind`、`notes_globs` 等扩展配置见 [gates-reference.md](gates-reference.md) 与 [acceptance-reports.md](acceptance-reports.md)。
- 文风扫描覆盖正文与 `markdown`/`md` 围栏，跳过代码围栏与 `text`/`txt`/`output`；`EVD101`–`EVD103` 为证据边界 WARN（开头故障无前提、假设中绝对词、无来源群体带入/量化夸大）。

## 交付前核对与 2 分钟主编扫读清单

- 交付前逐句删掉不影响理解、操作或判断结果的废话；含配图/表格/终端截图时由主控直接目检渲染观感。
- 停下等待作者确认（提交、打标签或发布前）时，除精简核验回执（实质改动、实际验证、外审处置与未验证项）外，主动附**「2 分钟主编扫读清单」**：
  1. **开篇定调**：首段是否符合系列「上一节 → 本节目标」口吻与节奏；
  2. **渲染观感**：图文、表格、代码与终端截图是否清晰无丑折行；
  3. **风险收口**：外审逐条处置与未验证项是否可接受。
