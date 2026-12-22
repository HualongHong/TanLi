"""
Trail-Blazer 动态探索日志管理模块。

提供创建、追加、读取、压缩探索日志的功能。
日志记录数据指纹（行数、列数、列名、哈希）与人类关键决策，
**不记录任何原始数据**，符合 TANLI 套件隐私约定。
"""
from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _atomic_write_text(path: Path, text: str) -> None:
    """同目录临时文件 + os.replace 原子落盘，避免初始化/压缩中途崩溃留下半截日志。"""
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class TrailLog:
    """管理单个数据集的动态探索日志。"""

    def __init__(self, log_path: str | Path, dataset_id: str | None = None):
        self.log_path = Path(log_path)
        self.dataset_id = dataset_id or self.log_path.stem.replace("trail-log-", "")

    def _now(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def init(
        self,
        fingerprint: dict[str, Any],
        domain: str | None = None,
        constraints: str | None = None,
    ) -> None:
        """初始化日志文件。若文件已存在则不做任何操作。"""
        if self.log_path.exists():
            return

        fp_lines = "\n".join(f"- **{k}**: {v}" for k, v in fingerprint.items())
        content = f"""# Trail-Blazer 探索日志

> 数据集标识：{self.dataset_id}  
> 领域背景：{domain or "未提供"}  
> 约束条件：{constraints or "无"}  
> 创建时间：{self._now()}

## 数据指纹

{fp_lines or "- 无"}

---

## 探索运行记录

"""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(self.log_path, content)

    def append_run(
        self,
        run_id: str,
        quality_grade: str,
        g1_decision: str | None = None,
        phase_outputs: dict[str, str] | None = None,
        proposal_ratings: dict[str, dict[str, int]] | None = None,
        human_decisions: list[str] | None = None,
        plan_version: str | None = None,
        notes: str | None = None,
    ) -> None:
        """追加一次探索运行记录。

        proposal_ratings 格式：{"P1": {"问题价值": 3, "数据支撑": 3, "新颖性潜力": 2, "可行性": 3}, ...}
        """
        if not self.log_path.exists():
            raise FileNotFoundError(f"日志文件不存在：{self.log_path}，请先调用 init()")

        phase_outputs = phase_outputs or {}
        human_decisions = human_decisions or []

        section = f"""### 运行 {run_id}

- **时间戳**：{self._now()}
- **数据质量分级**：{quality_grade}
- **G1 决策**：{g1_decision or "无（🟢 直接进入）"}
- **计划书版本**：{plan_version or "未生成"}
- **备注**：{notes or "无"}

#### 阶段产出摘要

"""
        for phase, output in phase_outputs.items():
            summary = output.strip().replace("\n\n", "\n")[:500]
            if len(output) > 500:
                summary += "\n...（已截断）"
            section += f"""##### {phase}
{summary}

"""

        if proposal_ratings:
            section += "#### Proposal 分项评级\n\n| 路径 | 问题价值 | 数据支撑 | 新颖性潜力 | 可行性 |\n|------|----------|----------|------------|--------|\n"
            for name, dims in proposal_ratings.items():
                section += (f"| {name} | {dims.get('问题价值', '-')}/5 | {dims.get('数据支撑', '-')}/5 "
                            f"| {dims.get('新颖性潜力', '-')}/5 | {dims.get('可行性', '-')}/5 |\n")
            section += "\n"

        section += f"""#### 人类关键决策

{chr(10).join(f'- {d}' for d in human_decisions) or '- 无'}

---

"""
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(section)

    def read(self) -> str:
        """读取完整日志内容。"""
        if not self.log_path.exists():
            raise FileNotFoundError(f"日志文件不存在：{self.log_path}")
        return self.log_path.read_text(encoding="utf-8")

    def get_run_ids(self) -> list[str]:
        """提取日志中所有运行 ID。"""
        text = self.read()
        return re.findall(r"^### 运行 (.+)$", text, re.MULTILINE)

    def compress(self, max_runs: int = 5) -> None:
        """
        压缩日志，保留最近 max_runs 次完整运行记录，
        更早的运行仅保留时间戳、质量分级、关键决策与评级摘要。
        """
        text = self.read()
        runs = re.split(r"(?=^### 运行 )", text, flags=re.MULTILINE)
        header = runs[0]
        run_sections = runs[1:]

        if len(run_sections) <= max_runs:
            return

        compressed_runs = run_sections[-max_runs:]
        archived_runs = run_sections[:-max_runs]

        archive_summary = "## 历史运行摘要（已压缩）\n\n"
        for run in archived_runs:
            run_id = (re.search(r"^### 运行 (.+)$", run, re.MULTILINE) or [None, "未知"])[1]
            ts = re.search(r"- \*\*时间戳\*\*：(.+)", run)
            grade = re.search(r"- \*\*数据质量分级\*\*：(.+)", run)
            plan = re.search(r"- \*\*计划书版本\*\*：(.+)", run)
            ratings = re.search(r"#### Proposal 分项评级\n\n(.+?)(?=\n#### |\n\n---|\Z)", run, re.DOTALL)

            def _grp(m: re.Match | None) -> str:
                return m.group(1).strip() if m else "无"

            archive_summary += f"""### 运行 {run_id}
- **时间戳**：{_grp(ts)}
- **质量分级**：{_grp(grade)}
- **计划书版本**：{_grp(plan)}
- **评级摘要**：
{_grp(ratings) or "无"}

"""

        new_content = header + archive_summary + "\n---\n\n## 探索运行记录\n\n" + "".join(compressed_runs)
        _atomic_write_text(self.log_path, new_content)

    def get_latest_ratings(self, proposal: str) -> dict[str, int] | None:
        """提取最近一次运行中指定 proposal 的分项评级。"""
        text = self.read()
        matches = list(re.finditer(
            r"\| (P\d+) \| (\d)/5 \| (\d)/5 \| (\d)/5 \| (\d)/5 \|", text))
        ratings = {}
        for m in matches:
            if m.group(1) == proposal:
                ratings = {
                    "问题价值": int(m.group(2)),
                    "数据支撑": int(m.group(3)),
                    "新颖性潜力": int(m.group(4)),
                    "可行性": int(m.group(5)),
                }
        return ratings or None

    def compare_proposal_versions(self, proposal: str) -> list[str]:
        """对比指定 proposal 在全部运行中的可行性评级变化。"""
        text = self.read()
        # 按运行分块解析
        blocks = re.split(r"(?=^### 运行 )", text, flags=re.MULTILINE)[1:]
        timeline: list[tuple[str, int]] = []
        for block in blocks:
            run_id_m = re.search(r"^### 运行 (.+)$", block, re.MULTILINE)
            run_id = run_id_m.group(1) if run_id_m else "未知"
            for row in re.finditer(r"\| (P\d+) \| (\d)/5 \| (\d)/5 \| (\d)/5 \| (\d)/5 \|", block):
                if row.group(1) == proposal:
                    timeline.append((run_id, int(row.group(5))))
        if len(timeline) < 2:
            return [f"路径 {proposal} 历史运行不足两次，无法对比评级变化。"]
        summary = []
        for (prev_run, prev), (curr_run, curr) in zip(timeline, timeline[1:]):
            if curr > prev:
                summary.append(f"- {proposal}: {prev}/5 → {curr}/5（提升，{prev_run} → {curr_run}）")
            elif curr < prev:
                summary.append(f"- {proposal}: {prev}/5 → {curr}/5（下降，{prev_run} → {curr_run}）")
            else:
                summary.append(f"- {proposal}: 保持 {curr}/5（{curr_run}）")
        return summary
