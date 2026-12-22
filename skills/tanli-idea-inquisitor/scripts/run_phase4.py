#!/usr/bin/env python3
"""手动评测：阶段四（语言精准度审查）。"""
from __future__ import annotations

import argparse
from pathlib import Path

import manual_common as mc


def build_messages(paper: Path, journal: str, max_chars: int) -> tuple[str, str]:
    system = mc.load_prompts("system-prompt.md", "phase4-language.md")
    excerpt = mc.read_required_text(paper)[:max_chars]
    user = (
        f"目标期刊：{journal}\n\n"
        "请对以下论文进行阶段四审查（语言精准度审查）。逐段检查学术性、精准性、简洁性问题，"
        "仅标注问题并给出修改方向，不要改写原文。\n\n---\n\n"
        f"{excerpt}\n\n---\n\n如果文本被截断，请基于已有内容进行分析。\n"
    )
    return system, user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper", type=Path, default=mc.DEFAULT_PAPER)
    parser.add_argument("--journal", default="Water Research")
    parser.add_argument("--max-chars", type=int, default=8000)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.max_chars <= 0:
        parser.error("--max-chars 必须为正整数")
    try:
        system, user = build_messages(args.paper, args.journal, args.max_chars)
        if args.dry_run:
            return mc.report_dry_run("phase4", system, user)
        output = mc.chat_completion(system, user, max_tokens=4000)
    except (FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
        return 2
    out = mc.write_output(mc.resolve_output(args.output, "phase4_output.md"), output)
    print(f"已保存输出：{out}（{len(output)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
