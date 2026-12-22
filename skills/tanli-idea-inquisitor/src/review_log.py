"""
Idea-Inquisitor 动态评审日志管理模块。

提供创建、追加、读取、压缩评审日志的功能。
日志格式为 Markdown，便于人工阅读和版本控制。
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


class ReviewLog:
    """管理单篇论文的动态评审日志。"""

    def __init__(self, log_path: str | Path, paper_id: str | None = None):
        self.log_path = Path(log_path)
        self.paper_id = paper_id or self.log_path.stem.replace("review-log-", "")

    def _now(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def init(self, paper_title: str, target_journal: str, metadata: dict[str, Any] | None = None) -> None:
        """初始化日志文件。若文件已存在则不做任何操作。"""
        if self.log_path.exists():
            return

        metadata = metadata or {}
        meta_lines = "\n".join(f"- **{k}**: {v}" for k, v in metadata.items())

        content = f"""# Idea-Inquisitor 评审日志

> 论文标识：{self.paper_id}  
> 论文标题：{paper_title}  
> 目标期刊：{target_journal}  
> 创建时间：{self._now()}

## 元数据

{meta_lines or "- 无额外元数据"}

---

## 评审运行记录

"""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(self.log_path, content)

    def append_run(
        self,
        run_id: str,
        phase_outputs: dict[str, str],
        human_decisions: list[str],
        final_report: str | None = None,
        ratings: dict[str, int] | None = None,
        notes: str | None = None,
    ) -> None:
        """追加一次评审运行记录。"""
        if not self.log_path.exists():
            raise FileNotFoundError(f"日志文件不存在：{self.log_path}，请先调用 init()")

        ratings = ratings or {}
        rating_lines = "\n".join(
            f"- {dimension}: {score}/5" for dimension, score in ratings.items()
        ) or "- 无评级"

        section = f"""### 运行 {run_id}

- **时间戳**：{self._now()}
- **备注**：{notes or "无"}

#### 阶段产出摘要

"""
        for phase, output in phase_outputs.items():
            # 对每阶段产出做摘要：取前 500 字符，去除多余空行
            summary = output.strip().replace("\n\n", "\n")[:500]
            if len(output) > 500:
                summary += "\n...（已截断）"
            section += f"""##### {phase}
{summary}

"""

        section += f"""#### 人类关键决策

{chr(10).join(f'- {d}' for d in human_decisions) or '- 无'}

#### 最终报告版本

{final_report or "_本次运行未生成最终报告_"}

#### 分项评级

{rating_lines}

---

"""

        # 追加模式写入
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
        更早的运行仅保留时间戳、关键决策和评级变化摘要。
        """
        text = self.read()
        runs = re.split(r"(?=^### 运行 )", text, flags=re.MULTILINE)
        # 第一个元素是日志头部
        header = runs[0]
        run_sections = runs[1:]

        if len(run_sections) <= max_runs:
            return

        compressed_runs = run_sections[-max_runs:]
        archived_runs = run_sections[:-max_runs]

        archive_summary = "## 历史运行摘要（已压缩）\n\n"
        for run in archived_runs:
            run_id_match = re.search(r"^### 运行 (.+)$", run, re.MULTILINE)
            run_id = run_id_match.group(1) if run_id_match else "未知"
            timestamp_match = re.search(r"- \*\*时间戳\*\*：(.+)", run)
            timestamp = timestamp_match.group(1).strip() if timestamp_match else "未知"
            rating_match = re.search(r"#### 分项评级\n\n(.+?)(?=\n\n---|\Z)", run, re.DOTALL)
            ratings = rating_match.group(1).strip() if rating_match else "无"

            archive_summary += f"""### 运行 {run_id}
- **时间戳**：{timestamp}
- **评级变化**：
{ratings}

"""

        new_content = header + archive_summary + "\n---\n\n## 评审运行记录\n\n" + "".join(compressed_runs)
        _atomic_write_text(self.log_path, new_content)

    def get_latest_ratings(self) -> dict[str, int] | None:
        """提取最近一次运行的评级。"""
        text = self.read()
        matches = list(re.finditer(r"#### 分项评级\n\n(.+?)(?=\n\n---|\Z)", text, re.DOTALL))
        if not matches:
            return None
        latest = matches[-1].group(1)
        ratings = {}
        for line in latest.strip().splitlines():
            m = re.match(r"- (.+?): (\d)/5", line)
            if m:
                ratings[m.group(1)] = int(m.group(2))
        return ratings

    def compare_versions(self) -> list[str]:
        """对比最近两次运行的评级变化，返回变化摘要。"""
        text = self.read()
        matches = list(re.finditer(r"#### 分项评级\n\n(.+?)(?=\n\n---|\Z)", text, re.DOTALL))
        if len(matches) < 2:
            return ["历史运行不足两次，无法对比评级变化。"]

        def parse_ratings(block: str) -> dict[str, int]:
            ratings = {}
            for line in block.strip().splitlines():
                m = re.match(r"- (.+?): (\d)/5", line)
                if m:
                    ratings[m.group(1)] = int(m.group(2))
            return ratings

        prev = parse_ratings(matches[-2].group(1))
        curr = parse_ratings(matches[-1].group(1))
        summary = []
        for dim in set(prev) | set(curr):
            p = prev.get(dim)
            c = curr.get(dim)
            if p is None or c is None:
                continue
            if c > p:
                summary.append(f"- {dim}: {p}/5 → {c}/5（提升）")
            elif c < p:
                summary.append(f"- {dim}: {p}/5 → {c}/5（下降）")
            else:
                summary.append(f"- {dim}: 保持 {c}/5")
        return summary
