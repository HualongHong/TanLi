#!/usr/bin/env python3
"""手动评测：端到端五阶段串联与追加式评审日志（会产生付费 API 调用）。"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import manual_common as mc


def build_dry_run_inputs(paper: Path) -> tuple[str, str]:
    system = mc.load_prompts(
        "system-prompt.md", "phase1-socratic.md", "phase2-literature.md",
        "phase3-structure.md", "phase4-language.md", "final-report.md",
    )
    return system, mc.read_required_text(paper)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper", type=Path, default=mc.DEFAULT_PAPER)
    parser.add_argument("--journal", default="Water Research")
    parser.add_argument("--max-chars", type=int, default=10000)
    parser.add_argument("--output", type=Path, default=None, help="最终报告输出路径")
    parser.add_argument("--log", type=Path, default=None, help="追加式评审日志路径（默认 outputs/manual/review-log.md）")
    parser.add_argument("--run-id", default=None, help="本次运行 ID（默认 UTC 时间戳）")
    parser.add_argument("--dry-run", action="store_true", help="只校验本地文件与提示词，不调 API")
    args = parser.parse_args(argv)
    if args.max_chars <= 0:
        parser.error("--max-chars 必须为正整数")

    try:
        system_all, paper_text = build_dry_run_inputs(args.paper)
    except FileNotFoundError as exc:
        parser.error(str(exc))
    if args.dry_run:
        return mc.report_dry_run(
            "end-to-end", system_all, paper_text[:args.max_chars],
            extra="规划 5 次模型调用 + 本地日志记录",
        )

    try:
        client, model = mc.make_client_and_model()
    except RuntimeError as exc:
        parser.error(str(exc))
        return 2

    def call_llm(system: str, user: str, max_tokens: int = 3000) -> str:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.3,
            max_tokens=max_tokens,
        )
        return resp.choices[0].message.content or ""

    paper_excerpt = paper_text[:args.max_chars]
    journal = args.journal

    print("[1/6] Phase 1...")
    phase1 = call_llm(
        mc.load_prompts("system-prompt.md", "phase1-socratic.md"),
        f"目标期刊：{journal}\n\n请进行阶段一审查。本次端到端评测仅输出：\n1. 初步理解摘要\n2. 凝练后的创新点陈述（1-3 句话）\n不要进入多轮质询。\n\n---\n\n{paper_excerpt}\n",
        max_tokens=3000,
    )
    print("[2/6] Phase 2...")
    phase2 = call_llm(
        mc.load_prompts("system-prompt.md", "phase2-literature.md"),
        f"目标期刊：{journal}\n\n阶段一输出：\n{phase1}\n\n请进入阶段二，生成 WOS 检索式与领域逻辑解释（不执行实际检索）。",
        max_tokens=3000,
    )
    print("[3/6] Phase 3...")
    phase3 = call_llm(
        mc.load_prompts("system-prompt.md", "phase3-structure.md"),
        f"目标期刊：{journal}\n\n请进行阶段三审查。\n\n---\n\n{paper_excerpt}\n",
        max_tokens=3000,
    )
    print("[4/6] Phase 4...")
    phase4 = call_llm(
        mc.load_prompts("system-prompt.md", "phase4-language.md"),
        f"目标期刊：{journal}\n\n请对以下论文片段进行语言审查。\n\n---\n\n{paper_text[:min(args.max_chars, 8000)]}\n",
        max_tokens=3000,
    )
    print("[5/6] Final report...")
    final_prompt = mc.load_prompts("system-prompt.md", "final-report.md")
    final_user = (
        f"目标期刊：{journal}\n\n请汇总以下前四阶段输出生成最终评审报告。\n\n---\n\n"
        f"## 阶段一\n{phase1}\n\n## 阶段二\n{phase2}\n\n## 阶段三\n{phase3}\n\n## 阶段四\n{phase4}\n"
    )
    final_output = call_llm(final_prompt, final_user, max_tokens=4000)

    print("[6/6] 记录评审日志...")
    sys.path.insert(0, str(mc.SKILL_ROOT / "src"))
    from review_log import ReviewLog

    log_path = args.log or (mc.OUTPUT_DIR / "review-log.md")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    run_id = args.run_id or datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ")
    log = ReviewLog(log_path, paper_id="local-evaluation")
    log.init(paper_title="Local private manuscript evaluation", target_journal=journal)
    ratings = {
        m.group(1): int(m.group(2))
        for line in final_output.splitlines()
        if (m := re.search(r"\| (立题评估|创新性评估|行文结构评估|语言使用评估) \| (\d)/5", line))
    }
    log.append_run(
        run_id=run_id,
        phase_outputs={
            "阶段一：苏格拉底式审问": phase1,
            "阶段二：文献独创性验证": phase2,
            "阶段三：行文结构审查": phase3,
            "阶段四：语言精准度审查": phase4,
        },
        human_decisions=["本脚本为手动付费评测，无宿主交互式人工决策记录"],
        final_report=final_output,
        ratings=ratings,
        notes=f"model={model}；日志位于本地忽略目录。",
    )
    final_path = mc.write_output(mc.resolve_output(args.output, "end_to_end_output.md"), final_output)
    print(f"最终报告：{final_path}")
    print(f"评审日志：{log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
