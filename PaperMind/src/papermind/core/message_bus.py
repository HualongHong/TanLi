"""Lightweight filesystem-based message bus for agent events."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


class MessageBus:
    """基于文件系统的轻量级发布/订阅消息总线。

    所有事件以 JSONL 形式追加到 ``{bus_dir}/events.jsonl``，订阅者通过回调函数处理。
    """

    EVENTS_FILE = "events.jsonl"

    def __init__(self, bus_dir: str | Path) -> None:
        self.bus_dir = Path(bus_dir)
        self.bus_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.bus_dir / self.EVENTS_FILE
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    def publish(
        self,
        event_type: str,
        agent_id: str,
        stage: int,
        status: str,
        output_files: list[str] | None = None,
        next_action: str = "proceed",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """发布一条事件并返回事件对象。"""
        event: dict[str, Any] = {
            "event_type": event_type,
            "agent_id": agent_id,
            "stage": stage,
            "status": status,
            "next_action": next_action,
            "timestamp": self._now(),
        }
        if output_files:
            event["output_files"] = output_files
        if metadata:
            event["metadata"] = metadata

        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

        for subscriber in self._subscribers:
            subscriber(event)

        return event

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """注册事件订阅回调。"""
        self._subscribers.append(callback)

    def read(self) -> list[dict[str, Any]]:
        """读取全部事件。"""
        if not self.events_path.exists():
            return []
        with self.events_path.open("r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
