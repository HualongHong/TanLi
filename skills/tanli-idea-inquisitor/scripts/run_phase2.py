#!/usr/bin/env python3
"""手动评测：阶段二（文献独创性验证检索式）。"""
from __future__ import annotations

import argparse
from pathlib import Path

import manual_common as mc


def build_messages(innovation_file: Path, journal: str) -> tuple[str, str]:
    system = mc.load_prompts("system-prompt.md", "phase2-literature.md")
    innovation = mc.read_required_text(innovation_file).strip()
    user = (
        f"目标期刊：{journal}\n\n阶段一凝练的创新点陈述：\n{innovation}\n\n"
        "请进入阶段二：文献独创性验证。基于上述创新点，生成 WOS 检索式并解释领域逻辑。"
        "本次不执行实际 WOS 检索。\n"
    )
    return system, user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--innovation-file", type=Path, default=mc.DEFAULT_INNOVATION, help="本地创新点陈述文件")
    parser.add_argument("--journal", default="Water Research")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        system, user = build_messages(args.innovation_file, args.journal)
        if args.dry_run:
            return mc.report_dry_run("phase2", system, user)
        output = mc.chat_completion(system, user, max_tokens=4000)
    except (FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
        return 2
    out = mc.write_output(mc.resolve_output(args.output, "phase2_output.md"), output)
    print(f"已保存输出：{out}（{len(output)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
