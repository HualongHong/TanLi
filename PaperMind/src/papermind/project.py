"""Project initialization and directory layout."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .utils.config import SuiteConfig


class Project:
    """表示一个 PaperMind 项目，负责目录创建与路径管理。"""

    DIRECTORIES = [
        "logs",
        "scripts",
        "figures",
        "figure_data",
        "manuscript",
        "data",
        "literature",
        "protocol",
    ]

    def __init__(self, name: str, root_dir: str | Path, config: SuiteConfig | None = None) -> None:
        self.name = name
        self.root_dir = Path(root_dir)
        self.project_dir = self.root_dir / name
        self.config = config or SuiteConfig()

    def init(self) -> dict[str, Path]:
        """创建项目目录结构并返回路径映射。"""
        created: dict[str, Path] = {}
        for subdir in self.DIRECTORIES:
            path = self.project_dir / subdir
            path.mkdir(parents=True, exist_ok=True)
            created[subdir] = path
        return created

    def path(self, subdir: str) -> Path:
        """返回项目下某个子目录的路径。"""
        return self.project_dir / subdir

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "project_dir": str(self.project_dir),
            "config": self.config.model_dump(),
        }
