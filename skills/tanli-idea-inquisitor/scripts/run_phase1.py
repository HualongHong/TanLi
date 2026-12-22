#!/usr/bin/env python3
"""手动评测：阶段一（苏格拉底式审问）。"""
from __future__ import annotations

import argparse
from pathlib import Path

import manual_common as mc


def build_messages(paper: Path, journal: str, max_chars: int) -> tuple[str, str]:
    system = mc.load_prompts("system-prompt.md", "phase1-socratic.md")
    excerpt = mc.read_required_text(paper)[:max_chars]
    user = (
        f"目标期刊：{journal}\n\n"
        "请对以下论文进行阶段一审查（苏格拉底式审问）。先输出初步理解摘要，然后以批判角色进行质询。\n\n---\n\n"
        f"{excerpt}\n\n---\n\n"
        '如果文本被截断，请基于已有内容进行分析，并在初步判断中注明"基于部分文本"。\n'
    )
    return system, user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper", type=Path, default=mc.DEFAULT_PAPER, help="本地脱敏论文 txt 路径")
    parser.add_argument("--journal", default="Water Research")
    parser.add_argument("--max-chars", type=int, default=12000)
    parser.add_argument("--output", type=Path, default=None, help="输出 md 路径（默认技能内 outputs/manual/）")
    parser.add_argument("--dry-run", action="store_true", help="只组装并检查输入，不读密钥、不调 API")
    args = parser.parse_args(argv)
    if args.max_chars <= 0:
        parser.error("--max-chars 必须为正整数")
    try:
        system, user = build_messages(args.paper, args.journal, args.max_chars)
        if args.dry_run:
            return mc.report_dry_run("phase1", system, user)
        output = mc.chat_completion(system, user, max_tokens=4000)
    except (FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
        return 2
    out = mc.write_output(mc.resolve_output(args.output, "phase1_output.md"), output)
    print(f"已保存输出：{out}（{len(output)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
