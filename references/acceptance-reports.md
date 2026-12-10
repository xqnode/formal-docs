# 验收级 JSON 复核报告手册（旗舰归档专用）

> **按需查阅**：写作期与日常 `--draft` 交付**禁止预读本文件**；仅在旗舰大课终版归档或用户显式要求完整 JSON 证据链时加载。

## 1. 统一命令与改稿迁移

```bash
# 扫描生成模板（新手完整教程加 --teaching；改稿迁移旧判断加 --carry-dir /abs/reports-v1）
python scripts/verify_doc.py /abs/note.md --scan-only --report-dir /abs/reports-v1 --teaching
# 填写后校验
python scripts/verify_doc.py /abs/note.md --review-dir /abs/reports-v1 --teaching
```

底层脚本亦可分别调用 `check_notes.py`（`--reading-report`/`--reading-review`/`--reading-carry-from`、`--minimal-report`/`--minimal-review`/`--minimal-carry-from`）、`check_minimal.py` 与 `check_teaching.py`（`--report`/`--review`/`--carry-from`）。原文、相邻材料、大纲、规则版本或灵敏度变化后旧记录失效，须重扫或迁移。

## 2. 阅读与开头复核报告（`check_notes.py`）

- **适用边界**：完整教程必录 `opening`（缺录报 `OPG001`）与全部阅读候选（缺录报 `RDG001`）；无教学信号且无候选的 README/索引页自动跳过开头项，可通过 `.formal-docs.json` 设 `document_kind: "reference"|"tutorial"|"auto"`；`reading_burden` 灵敏度默认 `prose_run_chars: 600`、`prose_run_paragraphs: 4`、`code_lines: 28`（不支持 `enabled: false`）。
- **`documents[].opening.review` 必填结构**（`status` 为 `reviewed` 才通过；`revise`/`defer` 阻断；`evidence` 须取 `evidence_lines`/`transition_lines` 内完整原句，不可复用空泛理由）：

```json
{
  "status": "reviewed",
  "reader": "目标读者基础",
  "reader_task": "本篇要理解或完成的任务",
  "entry": { "rationale": "读者入口依据", "evidence": { "line": 1, "quote": "完整原句" } },
  "prerequisites": { "rationale": "概念前置依据", "evidence": { "line": 3, "quote": "完整原句" } },
  "transition": { "rationale": "正文承接依据", "evidence": { "line": 5, "quote": "完整原句" } }
}
```

- **阅读候选 `review`**：保留写 `status: "retain"` + 具体 `reader_task`、`rationale` 与候选范围内完整原句 `evidence`（修改后重扫消失则无需保留）。
- **阻断码**：`RDG001` 缺录或未闭环；`RDG002` 结构/理由/证据不合法；`RDG003` 原文或规则版本失效；`OPG001` 缺开头复核；`OPG002` 开头字段空泛/重复/定位不符。

## 3. 最小实现候选报告（`check_minimal.py`）

扫描本次有关文件（不扫历史全仓）：`MIN101`（重复 `validate`）、`MIN102`（JS 请求序号）、`MIN103`（宽泛 `except` 返空）、`MIN104`（预留未来表述）。`review[id]` 结构：

```json
{
  "decision": "retain",
  "purpose": "当前真实调用方与职责",
  "simpler_option": "为何更简单方案不可行",
  "reason": "具体覆盖范围与不可删理由"
}
```

*(未落实取舍保持 `pending`；确需删除先在授权内删除再重扫，不得把未删项标 `removed`。)*

## 4. 教学推导与跨课节分配报告（`check_teaching.py`）

- **固定八维**：`learning_purpose`、`scanability`、已有基础、具体输入输出、过程演练、`design_bridge`（含目录与分包职责）、`naming_readability`（承接 `NAM101` 候选：≥12 字符且 ≥4 次自定义名）、`naming_semantics`（含短名/低频名）。另自动定位 Mermaid 与 Python 结构化类（`TypedDict`/`BaseModel`/`dataclass`）所在小节，跨小节引用推导须填 `association`。
- **系列自动发现与显式绑定**：两位/三位数字前缀自动绑定紧邻前后节（不静默跳过缺失编号）；一位数字不自动识别系列；纯独立文章仅编号误触时双向传 `--standalone`（有相邻节/大纲/正文系列词时拒用）。未编号或跨目录时显式传 `--previous-lesson` / `--next-lesson` / `--outline`（验证与扫描参数须一致）。
- **`course_balance.review` 核心字段**：
  - `status`：系列课 `reviewed`，独立文 `not_applicable`（配 `applicability` 理由与证据）；
  - `evidence_index`：可选公共证据表，键映射 `{"document": "current|previous|next|outline", "line": 12, "quote": "完整原句"}`，整体引用须覆盖全部已绑定材料；
  - `dimensions`：五维（`learning_goals`/`new_concepts`/`coding_work`/`environment_steps`/`result_checks`）各填具体理由；
  - `boundaries`：缺失前/后节时说明大纲依据与边界；
  - `lesson_design`：三项硬闸门（`independent_outcome`/`overlap`/`merge_tradeoff`），`decision` 为 `keep` 或已实际写入材料的 `adjusted`（三项理由不互抄，证据须含当前稿 + 至少一相邻稿/大纲）；
  - `independent_topics`：逐项填 `topic`/`decision`（`retain`/`redistributed`/`none_added`；`none_added` 须为唯一记录）；
  - `allocation.decision`：仅 `balanced` 或 `resolved` 通过（未确认/待处理保持 `awaiting_author` 阻断）。
- **测量与阻断码**：相邻原稿正文/代码达 2 倍差异触发 `BAL101` 线索；版本要求 `course-balance/2` 与 `beginner-reasoning/6`；阻断码 `CBG001`–`CBG011`（缺记录、失效、独立文缺理由、五维/三闸门/新增知识点/整体分配未闭环或理由重复）。
