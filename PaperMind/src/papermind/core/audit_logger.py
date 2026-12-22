"""Audit trail logger for workflow events."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AuditLogger:
    """将工作流事件以 JSONL 形式写入审计日志。

    默认日志文件为 ``{log_dir}/audit_trail.jsonl``。
    """

    LOG_FILE = "audit_trail.jsonl"

    def __init__(self, log_dir: str | Path) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_dir / self.LOG_FILE

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    def log(
        self,
        stage: int,
        agent_id: str,
        event: str,
        status: str,
        input_hash: str | None = None,
        output_files: list[str] | None = None,
        duration_sec: float | None = None,
        environment: str | None = None,
        human_decision: dict[str, Any] | None = None,
        git_tag: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """记录一条审计事件。"""
        record: dict[str, Any] = {
            "timestamp": self._now(),
            "stage": stage,
            "agent_id": agent_id,
            "event": event,
            "status": status,
        }
        if input_hash:
            record["input_hash"] = input_hash
        if output_files:
            record["output_files"] = output_files
        if duration_sec is not None:
            record["duration_sec"] = duration_sec
        if environment:
            record["environment"] = environment
        if human_decision:
            record["human_decision"] = human_decision
        if git_tag:
            record["git_tag"] = git_tag
        if metadata:
            record["metadata"] = metadata

        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def read(self) -> list[dict[str, Any]]:
        """读取全部审计记录。"""
        if not self.log_path.exists():
            return []
        with self.log_path.open("r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
