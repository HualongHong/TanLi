#!/usr/bin/env python3
"""手动评测：最终评审报告（输入本地前四阶段汇总文件）。"""
from __future__ import annotations

import argparse
from pathlib import Path

import manual_common as mc


def build_messages(inputs_file: Path, journal: str) -> tuple[str, str]:
    system = mc.load_prompts("system-prompt.md", "final-report.md")
    prior_outputs = mc.read_required_text(inputs_file).strip()
    user = (
        f"目标期刊：{journal}\n\n以下是前四阶段的汇总结果，请输出最终评审报告"
        "（含 1-5 分评级、综合建议、优先修改清单）。\n\n---\n\n"
        f"{prior_outputs}\n\n---\n\n请严格按 final-report.md 的输出格式生成报告。\n"
    )
    return system, user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs-file", type=Path, default=mc.DEFAULT_FINAL_INPUTS, help="本地前四阶段汇总文件")
    parser.add_argument("--journal", default="Water Research")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        system, user = build_messages(args.inputs_file, args.journal)
        if args.dry_run:
            return mc.report_dry_run("final-report", system, user)
        output = mc.chat_completion(system, user, max_tokens=4000)
    except (FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
        return 2
    out = mc.write_output(mc.resolve_output(args.output, "final_output.md"), output)
    print(f"已保存输出：{out}（{len(output)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
