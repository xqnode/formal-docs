#!/usr/bin/env python3
"""formal-docs 统一验收编排入口：汇总调用 check_notes.py 与 check_teaching.py。

只负责编排命令与汇总退出码，不替代或放宽任何底层检查闸门。

用法：
    # 草稿级（局部修改 / 写作中途）
    python scripts/verify_doc.py /abs/note.md --draft

    # 验收级扫描（一次性生成待复核报告目录，拒绝覆盖已有文件）
    python scripts/verify_doc.py /abs/note.md --scan-only --report-dir /abs/reports/v1 [--teaching]

    # 改稿后一键迁移旧报告目录
    python scripts/verify_doc.py /abs/note.md --scan-only --report-dir /abs/reports/v2 --carry-dir /abs/reports/v1 [--teaching]

    # 验收级校验（一次性校验目录下全部报告）
    python scripts/verify_doc.py /abs/note.md --review-dir /abs/reports/v1 [--teaching]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
CHECK_NOTES = SCRIPTS_DIR / "check_notes.py"
CHECK_TEACHING = SCRIPTS_DIR / "check_teaching.py"

READING_NAME = "reading-review.json"
MINIMAL_NAME = "minimal-review.json"
TEACHING_NAME = "teaching-review.json"


def _run_step(label: str, cmd: list[str]) -> int:
    print(f"\n>>> [{label}]")
    result = subprocess.run(cmd, check=False)
    return result.returncode


def _build_notes_common(args: argparse.Namespace) -> list[str]:
    cmd = [sys.executable, str(CHECK_NOTES), str(args.file)]
    if args.config:
        cmd.extend(["--config", str(args.config)])
    if args.space is True:
        cmd.append("--space")
    elif args.space is False:
        cmd.append("--no-space")
    if args.person_style:
        cmd.extend(["--person-style", args.person_style])
    return cmd


def _build_teaching_common(args: argparse.Namespace) -> list[str]:
    cmd = [sys.executable, str(CHECK_TEACHING), str(args.file)]
    if args.previous_lesson:
        cmd.extend(["--previous-lesson", str(args.previous_lesson)])
    if args.next_lesson:
        cmd.extend(["--next-lesson", str(args.next_lesson)])
    if args.outline:
        cmd.extend(["--outline", str(args.outline)])
    if args.standalone:
        cmd.append("--standalone")
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="统一编排 formal-docs 的文档与教学检查（不放宽任何底层闸门）"
    )
    parser.add_argument("file", type=Path, help="待检查的 Markdown 文档绝对路径")

    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--draft", action="store_true", help="草稿级机械检查（仅执行 check_notes.py --draft）")
    mode.add_argument("--scan-only", action="store_true", help="生成待复核报告模板到 --report-dir（不覆盖已有文件）")
    mode.add_argument("--review-dir", type=Path, help="按验收级校验指定目录下的复核报告")

    parser.add_argument("--report-dir", type=Path, help="配合 --scan-only 使用，存放新生成报告的目录")
    parser.add_argument("--carry-dir", type=Path, help="配合 --scan-only 使用，从旧报告目录迁移有效判断")
    parser.add_argument("--teaching", action="store_true", help="同时执行新手教程教学与跨课节检查（check_teaching.py）")

    # 透传给 check_notes.py 的常用选项
    parser.add_argument("--config", type=Path, help="透传给 check_notes.py 的配置文件路径")
    space_group = parser.add_mutually_exclusive_group()
    space_group.add_argument("--space", dest="space", action="store_true", default=None, help="强制开启中英文空格检查")
    space_group.add_argument("--no-space", dest="space", action="store_false", help="强制关闭中英文空格检查")
    parser.add_argument("--person-style", help="透传给 check_notes.py 的人称风格设置")

    # 透传给 check_teaching.py 的选项
    parser.add_argument("--previous-lesson", type=Path, help="透传给 check_teaching.py 的前节材料")
    parser.add_argument("--next-lesson", type=Path, help="透传给 check_teaching.py 的后节材料")
    parser.add_argument("--outline", type=Path, help="透传给 check_teaching.py 的大纲路径")
    parser.add_argument("--standalone", action="store_true", help="透传给 check_teaching.py 的独立文章标记")

    args = parser.parse_args(argv)

    teaching_only_flags = any([args.previous_lesson, args.next_lesson, args.outline, args.standalone])
    if teaching_only_flags and not args.teaching:
        parser.error("--previous-lesson / --next-lesson / --outline / --standalone 必须配合 --teaching 使用")

    if args.scan_only and not args.report_dir:
        parser.error("--scan-only 必须同时指定 --report-dir")
    if args.report_dir and not args.scan_only:
        parser.error("--report-dir 仅配合 --scan-only 使用")
    if args.carry_dir and not args.scan_only:
        parser.error("--carry-dir 仅配合 --scan-only 使用")

    results: list[tuple[str, int]] = []

    if args.draft:
        notes_cmd = _build_notes_common(args) + ["--draft"]
        results.append(("check_notes (草稿级)", _run_step("check_notes (草稿级)", notes_cmd)))
    elif args.scan_only:
        report_dir = args.report_dir
        report_dir.mkdir(parents=True, exist_ok=True)
        reading_out = report_dir / READING_NAME
        minimal_out = report_dir / MINIMAL_NAME

        notes_cmd = _build_notes_common(args) + [
            "--scan-only",
            "--reading-report", str(reading_out),
            "--minimal-report", str(minimal_out),
        ]
        if args.carry_dir:
            old_reading = args.carry_dir / READING_NAME
            old_minimal = args.carry_dir / MINIMAL_NAME
            missing = [p for p in (old_reading, old_minimal) if not p.is_file()]
            if args.teaching:
                old_teaching = args.carry_dir / TEACHING_NAME
                if not old_teaching.is_file():
                    missing.append(old_teaching)
            if missing:
                for p in missing:
                    print(f"[error] 迁移源报告不存在：{p}", file=sys.stderr)
                return 1
            notes_cmd.extend([
                "--reading-carry-from", str(old_reading),
                "--minimal-carry-from", str(old_minimal),
            ])

        results.append(("check_notes (扫描生成报告)", _run_step("check_notes (扫描生成报告)", notes_cmd)))

        if args.teaching:
            teaching_out = report_dir / TEACHING_NAME
            teaching_cmd = _build_teaching_common(args) + ["--scan-only", "--report", str(teaching_out)]
            if args.carry_dir:
                teaching_cmd.extend(["--carry-from", str(args.carry_dir / TEACHING_NAME)])
            results.append(("check_teaching (扫描生成报告)", _run_step("check_teaching (扫描生成报告)", teaching_cmd)))
    else:
        review_dir = args.review_dir
        reading_in = review_dir / READING_NAME
        minimal_in = review_dir / MINIMAL_NAME
        notes_cmd = _build_notes_common(args) + [
            "--reading-review", str(reading_in),
            "--minimal-review", str(minimal_in),
        ]
        results.append(("check_notes (验收级)", _run_step("check_notes (验收级)", notes_cmd)))

        if args.teaching:
            teaching_in = review_dir / TEACHING_NAME
            teaching_cmd = _build_teaching_common(args) + ["--review", str(teaching_in)]
            results.append(("check_teaching (验收级)", _run_step("check_teaching (验收级)", teaching_cmd)))

    print("\n=== verify_doc 汇总 ===")
    failed = False
    for label, code in results:
        status = "PASS" if code == 0 else f"FAIL (exit={code})"
        print(f"  - {label}: {status}")
        if code != 0:
            failed = True

    if args.scan_only and not failed:
        teaching_flag = " --teaching" if args.teaching else ""
        print(f"  下一步：完成人工判断并填写 {args.report_dir} 中的报告后，运行：")
        print(f"    python scripts/verify_doc.py {args.file} --review-dir {args.report_dir}{teaching_flag}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
