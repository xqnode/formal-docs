"""Antigravity run_workflow: formal-docs 独立复审与代码同步体检（只读硬流水线）.

用法示例（通过 run_workflow 工具调用）：
    ScriptPath: "C:/Users/Administrator/.agents/skills/formal-docs/workflows/review_doc.py"
    Args: {
        "doc_path": "D:/path/to/lesson.md",
        "code_dir": "D:/path/to/lesson-src",          # 可选：配套源码目录
        "questions_path": "D:/path/to/questions-only.json",  # 可选：闭卷题面（严禁传答案文件）
        "enable_reader_review": false,                 # 可选：是否开启闭卷读者与中文顺句盲审
        "enable_visual_review": true,                  # 可选：有图/代码块时自动开启遮 alt 图解与注释专检
        "model": "inherit",                            # 可选：inherit / flash / pro
        "output_path": "D:/path/to/.tmp/review.json"   # 可选：保存聚合后的完整 JSON 报告
    }

设计约束：
- 全程只读，不修改目标文档或源码，不自动提交/发布。
- 规则单一归属：所有细则通过绝对路径指向 references/*.md，不在本脚本复制规则条文。
- 物理隔离：每个审查 Agent 零写作历史启动（隔离作者辩护）；技术硬审必须加载配套源码与一手资料核验事实，严禁脱源盲审；图解专检剥离 Markdown alt 做视觉直观核查并对照源码核对技术语义；闭卷读者顺句审物理隔离源码与答案。
"""
import json
import sys
from pathlib import Path

SKILL_ROOT = (
    Path(args["skill_root"]).resolve()
    if args.get("skill_root")
    else (
        Path(__file__).resolve().parent.parent
        if "__file__" in globals()
        else Path(r"C:\Users\Administrator\.agents\skills\formal-docs")
    )
)
SCRIPTS_DIR = SKILL_ROOT / "scripts"
REFS_DIR = SKILL_ROOT / "references"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from review_preflight import aggregate_review_report, run_preflight  # noqa: E402

# ── 参数校验 ──────────────────────────────────────────────────────────────────
if not args.get("doc_path"):
    raise ValueError("缺少必填参数 args['doc_path']（待复审 Markdown 文档绝对路径）")

doc_path = Path(args["doc_path"]).resolve()
if not doc_path.is_file():
    raise FileNotFoundError(f"目标文档不存在：{doc_path}")

code_dir = Path(args["code_dir"]).resolve() if args.get("code_dir") else None
questions_path = Path(args["questions_path"]).resolve() if args.get("questions_path") else None
draft_before = Path(args["draft_before"]).resolve() if args.get("draft_before") else None
assets_manifest = Path(args["assets_manifest"]).resolve() if args.get("assets_manifest") else None
config_path = Path(args["config"]).resolve() if args.get("config") else None
output_path = Path(args["output_path"]).resolve() if args.get("output_path") else None

review_model = args.get("model") or "inherit"
reviewer_type = args.get("reviewer_type") or "research"
enable_reader_review = bool(args.get("enable_reader_review", False)) or (questions_path is not None)
enable_visual_review = bool(args.get("enable_visual_review", True))

# ── JSON Schemas（强制收口） ──────────────────────────────────────────────────
ISSUE_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "board": {
            "type": "string",
            "enum": ["代码相关", "文本表达", "图解与截图", "交付与合规"],
        },
        "severity": {
            "type": "string",
            "enum": ["P0_必改", "P1_高优", "P2_建议"],
        },
        "file": {"type": "string"},
        "line": {"type": "integer"},
        "title": {"type": "string"},
        "evidence": {"type": "string"},
        "impact": {"type": "string"},
        "suggested_fix": {"type": "string"},
    },
    "required": ["board", "severity", "file", "line", "title", "evidence", "impact", "suggested_fix"],
}

ISSUE_REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "issues": {"type": "array", "items": ISSUE_ITEM_SCHEMA},
        "unverified": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "issues", "unverified"],
}

READER_REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "qa_results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question_id": {"type": "string"},
                    "answer": {"type": "string"},
                    "evidence_quote": {"type": "string"},
                    "sufficient_material": {"type": "boolean"},
                },
                "required": ["question_id", "answer", "evidence_quote", "sufficient_material"],
            },
        },
        "issues": {"type": "array", "items": ISSUE_ITEM_SCHEMA},
        "unverified": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "qa_results", "issues", "unverified"],
}

# ── Phase 1: 纯 Python 机械基线与源码同步预检（0 Token，同进程直调） ────────────
phase("Phase 1: 机械基线与源码同步预检")

preflight = run_preflight(
    doc_path,
    code_dir=code_dir,
    questions_path=questions_path,
    draft_before=draft_before,
    assets_manifest=assets_manifest,
    config=config_path,
    person_style=str(args["person_style"]) if args.get("person_style") else None,
)
vd = preflight["verify_draft"]
images = preflight["images"]
code_summary = preflight["code_summary"]
comp = preflight.get("companion_source")

log(
    f"机械基线: exit={vd['exit_code']} | ERROR={vd['summary']['ERROR']} | "
    f"高危WARN={len(vd['high_risk_warnings'])} | 裸图={len(images)} | 代码块={code_summary['total_blocks']}"
)
if comp and not comp.get("error"):
    log(f"配套源码: {comp['source_files_count']} 文件 | 增量标记残留={len(comp['incremental_tag_leaks'])}")

# ── Phase 2: 物理隔离并行独立审查 ──────────────────────────────────────────────
phase("Phase 2: 物理隔离并行独立审查")

mechanical_brief = json.dumps(
    {
        "verify_draft_summary": vd["summary"],
        "errors": vd["errors"][:30],
        "high_risk_warnings": vd["high_risk_warnings"][:30],
        "code_summary": {
            "total_blocks": code_summary["total_blocks"],
            "by_language": code_summary["by_language"],
            "incremental_tag_blocks": code_summary["incremental_tag_blocks"],
        },
        "companion_source_summary": (
            {
                "code_dir": comp.get("code_dir"),
                "incremental_tag_leaks": comp.get("incremental_tag_leaks", [])[:20],
                "code_comments": comp.get("code_comments"),
                "code_complexity_exit": (comp.get("code_complexity") or {}).get("exit_code"),
            }
            if comp and not comp.get("error")
            else comp
        ),
        "lesson_gate": preflight.get("lesson_gate"),
    },
    ensure_ascii=False,
    indent=2,
)

review_tasks = []

# 1) 真相源技术、代码与教学硬审（始终执行；只隔离作者辩护，严禁脱源盲审）
tech_prompt = f"""你是独立的「真相源技术、代码与教学硬审」只读审稿人（零写作历史、隔离作者辩护，不得修改任何文件；严禁脱源盲审，必须读取真实源码与本地一手资料交叉核验）。

审查目标：
- 文档路径：{doc_path}
- 配套源码：{code_dir if code_dir else "未提供（请先定位正文引用的本地源码/测试/数据文件；确实无本地真相源的项写入 unverified，严禁凭印象放行）"}

必读细则（按需查阅，不凭印象猜规则）：
- {REFS_DIR / "code-review.md"}
- {REFS_DIR / "minimal-implementation.md"}
- {REFS_DIR / "concurrency-security.md"}
- {REFS_DIR / "beginner-reasoning.md"}
- {REFS_DIR / "review-loop.md"}（重点看「直观核查与真相源事实核验分层」「四大板块审核总清单」与「技术与教学审查」）

Phase 1 机械预检结果（供定位线索，不替代人工判断）：
```json
{mechanical_brief}
```

要求：
1. 按「业务目标与方案适合度 → 反例验证 → 实现正确性 → 教学推导与一致性」逐项审查；
2. 凡涉及代码/SQL 片段（含节选 CTE、变量与导入完整度）、并发与状态机、接口参数与返回值、实测/评测数字与归因、测试断言口径，必须实际读取配套源码与本地一手资料交叉核验，严禁脱源猜对错；
3. 输出前尝试反驳自己的候选问题，剔除误报，不凑数量（无实质问题可返回空 `issues`）；
4. 涉及外部库/工具行为或实跑结果但当前只读沙箱无法联网/实跑验证的项，必须写入 `unverified` 交主控补验，绝不猜测或虚构运行结果。
"""
review_tasks.append(("技术与代码硬审", tech_prompt, ISSUE_REVIEW_SCHEMA))

# 2) 遮 alt 图解（视觉直观 + 源码语义）与代码注释专检（有图或有代码块时触发）
should_run_visual = enable_visual_review and (bool(images) or code_summary["total_blocks"] > 0)
if should_run_visual:
    # 物理剥离 Markdown alt，只传递裸图路径
    bare_images_json = json.dumps(images, ensure_ascii=False, indent=2)
    blocks_json = json.dumps(code_summary.get("blocks", [])[:50], ensure_ascii=False, indent=2)
    visual_prompt = f"""你是独立的「遮 alt 图解与代码注释专检」只读审稿人（零写作历史，不得修改任何文件）。

审查目标：
- 文档路径：{doc_path}
- 配套源码：{code_dir if code_dir else "未提供（涉及图解技术语义与源码对照且本地不可得时写入 unverified）"}
- 裸图清单（已物理剥离 Markdown alt 文本，请直接用 read_file 读图并先做视觉直观核查，再结合源码核对技术语义）：
```json
{bare_images_json}
```
- 正文代码块清单：
```json
{blocks_json}
```

必读细则：
- {REFS_DIR / "diagrams.md"}（5 秒可读密度红线、图型匹配、渲染交付、图文语义核对）
- {REFS_DIR / "structure-template.md"}（搜索「条件分支的教学注释」与「代码呈现与注释闸门」）

要求：
1. 对每张存在的本地图片直接用 read_file 目检并拆清两层：① 视觉直观核查（文字溢出、压线、遮挡、信息过密、跨节撞脸）；② 技术语义核验（对照配套源码核对节点名、箭头方向、合法/异常/防环分叉与状态机语义，严禁脱源猜图）；无法读取或不存在的图片写入 `unverified` 或报 P0；
2. 审查文档中的非平凡代码块（条件分支、边界处理、异常/清理路径、非显然常量）是否缺少必要业务注释，或是否存在刷屏无效注释；
3. 严禁凑数，所有问题必须附精确文件/行号或图片路径及实据。
"""
    review_tasks.append(("遮alt图解与注释专检", visual_prompt, ISSUE_REVIEW_SCHEMA))

# 3) 闭卷读者与中文顺句盲审（按需开启；物理隔离源码与答案）
if enable_reader_review:
    fluency_json = json.dumps(vd.get("fluency_warnings", [])[:30], ensure_ascii=False, indent=2)
    qa_instruction = (
        f"- 闭卷题面文件：{questions_path}（请仅凭本文档内容与图片闭卷作答，并在 qa_results 逐题填入答案与原文依据；若原文找不到依据，将 sufficient_material 设为 false）"
        if questions_path
        else "- 未提供闭卷题面，qa_results 返回空数组即可。"
    )
    reader_prompt = f"""你是独立的「闭卷新手读者与中文顺句盲审」只读审稿人（零写作历史，物理隔离后端源码与标准答案，不得修改任何文件）。

审查目标：
- 文档路径：{doc_path}
{qa_instruction}

Phase 1 中文顺句/口播词相关 WARN（不因 exit=0 放行，须逐条核对）：
```json
{fluency_json}
```

必读细则：
- {REFS_DIR / "chinese-fluency.md"}（仅读「人工自查清单」）
- {REFS_DIR / "structure-template.md"}（仅读「通读与可读性复核」）

要求：
1. 代入目标读者从头到尾通读，定位术语跳步、压缩词（如原子替换/落盘/透传等未解释直出）、AI 味/口播腔、砖头长段与首次出现未解释；
2. 不得虚构源码细节；仅基于文档自身判断可读性与闭卷可答性；
3. 每条问题给出精确行号、原句片段与可直接落地的顺句建议。
"""
    review_tasks.append(("闭卷读者与中文顺句盲审", reader_prompt, READER_REVIEW_SCHEMA))

log(f"启动 {len(review_tasks)} 路零写作历史并行独立审查: {[t[0] for t in review_tasks]}")

raw_results = await parallel(
    review_tasks,
    lambda item: agent(
        item[1],
        schema=item[2],
        role=item[0],
        type_name=reviewer_type,
        model=review_model,
    ),
)

reviews_by_role = {
    task[0]: res for task, res in zip(review_tasks, raw_results)
}

# ── Phase 3: 确定性聚合与扫读清单 ─────────────────────────────────────────────
phase("Phase 3: 确定性聚合与扫读清单")

aggregated = aggregate_review_report(preflight, reviews_by_role)
counts = aggregated["counts"]
log(
    f"聚合完成: 机械ERROR={counts['mechanical_errors']} | 高危WARN={counts['high_risk_warnings']} | "
    f"源码标签残留={counts['companion_tag_leaks']} | 独立审查问题={counts['blind_review_issues']} (P0={counts['p0_issues']})"
)

if output_path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            {
                "preflight": preflight,
                "reviews": reviews_by_role,
                "aggregated": aggregated,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    log(f"完整 JSON 报告已落盘: {output_path}")

print(aggregated["markdown"])
