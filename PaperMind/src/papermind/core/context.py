"""Shared context manager for agent outputs and workflow state."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class ContextManager:
    """管理项目级别的共享上下文与阶段产物引用。

    所有 Agent 的产出以 ``{agent_id}_{output_name}.{ext}`` 的形式登记到上下文中，
    并持久化到项目目录下的 ``context.json``。
    """

    CONTEXT_FILE = "context.json"

    def __init__(self, project_dir: str | Path) -> None:
        self.project_dir = Path(project_dir)
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self._context: dict[str, Any] = {}
        self._load()

    @property
    def context_path(self) -> Path:
        return self.project_dir / self.CONTEXT_FILE

    def _load(self) -> None:
        if self.context_path.exists():
            try:
                with self.context_path.open("r", encoding="utf-8") as f:
                    self._context = json.load(f)
            except json.JSONDecodeError:
                self._context = {}
        else:
            self._context = {}

    def save(self) -> None:
        """将当前上下文写入磁盘。"""
        with self.context_path.open("w", encoding="utf-8") as f:
            json.dump(self._context, f, ensure_ascii=False, indent=2)

    def get(self, key: str, default: Any = None) -> Any:
        """获取上下文中的值。"""
        return self._context.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """设置上下文中的值并立即持久化。"""
        self._context[key] = value
        self.save()

    def update(self, values: dict[str, Any]) -> None:
        """批量更新上下文并立即持久化。"""
        self._context.update(values)
        self.save()

    def register_output(
        self, stage: int, agent_id: str, output_name: str, file_path: str | Path
    ) -> Path:
        """登记 Agent 输出文件到上下文。

        Returns:
            规范化后的绝对路径。
        """
        path = Path(file_path).resolve()
        key = f"stage_{stage}"
        stage_outputs: dict[str, dict[str, str]] = self._context.setdefault(key, {})
        agent_outputs = stage_outputs.setdefault(agent_id, {})
        agent_outputs[output_name] = str(path)
        self.save()
        return path

    def get_output(self, stage: int, agent_id: str, output_name: str) -> Path | None:
        """根据 stage、agent_id、output_name 获取产物路径。"""
        key = f"stage_{stage}"
        stage_outputs = self._context.get(key, {})
        path = stage_outputs.get(agent_id, {}).get(output_name)
        return Path(path) if path else None

    def all_outputs(self) -> dict[str, Any]:
        """返回全部上下文的副本。"""
        return dict(self._context)
