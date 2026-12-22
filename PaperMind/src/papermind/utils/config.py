"""Configuration loading with Pydantic and environment overrides."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, SecretStr


class LLMConfig(BaseModel):
    provider: str = "kimi"
    model: str = "moonshot-v1-128k"
    base_url: str = "https://api.moonshot.cn/v1"
    api_key: SecretStr = Field(default=SecretStr(""))
    temperature: float = 0.3
    max_tokens: int = 4096
    mock: bool = False

    def get_api_key(self) -> str:
        """Return the raw API key string (use with care)."""
        return self.api_key.get_secret_value() if self.api_key else ""


class EmbeddingConfig(BaseModel):
    provider: str = "sentence-transformers"
    model: str = "BAAI/bge-m3"
    mock: bool = False


class RAGConfig(BaseModel):
    vector_store: str = "chroma"
    persist_directory: str = "./chroma_db"
    chunk_size: int = 1000
    chunk_overlap: int = 200
    top_k: int = 10


class AnalysisConfig(BaseModel):
    default_language: str = "python"
    r: dict[str, Any] = Field(default_factory=dict)
    docker: dict[str, Any] = Field(default_factory=dict)


class WorkflowConfig(BaseModel):
    max_rework: int = 3
    auto_advance_human_points: bool = False
    human_point_timeout_hours: int = 72


class ProjectConfig(BaseModel):
    name: str = "papermind"
    output_root: str = "./outputs"
    log_level: str = "INFO"


class CapabilitiesConfig(BaseModel):
    registry_dir: str = "./config/capabilities/skills"
    auto_load: bool = True


class SuiteConfig(BaseModel):
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    rag: RAGConfig = Field(default_factory=RAGConfig)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    workflow: WorkflowConfig = Field(default_factory=WorkflowConfig)
    capabilities: CapabilitiesConfig = Field(default_factory=CapabilitiesConfig)


def load_config(config_path: str | Path | None = None) -> SuiteConfig:
    """加载 YAML 配置文件，并允许通过环境变量覆盖部分字段。

    环境变量覆盖规则（示例）：
    - ``PAPERMIND_LLM_API_KEY`` → ``llm.api_key``
    - ``PAPERMIND_LLM_MODEL`` → ``llm.model``
    - ``PAPERMIND_OUTPUT_ROOT`` → ``project.output_root``
    """
    if config_path is None:
        config_path = Path(__file__).resolve().parents[3] / "config" / "default_config.yaml"

    path = Path(config_path)
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    # Environment overrides
    if os.getenv("PAPERMIND_LLM_API_KEY"):
        raw.setdefault("llm", {})["api_key"] = os.environ["PAPERMIND_LLM_API_KEY"]
    if os.getenv("PAPERMIND_LLM_MODEL"):
        raw.setdefault("llm", {})["model"] = os.environ["PAPERMIND_LLM_MODEL"]
    if os.getenv("PAPERMIND_OUTPUT_ROOT"):
        raw.setdefault("project", {})["output_root"] = os.environ["PAPERMIND_OUTPUT_ROOT"]

    return SuiteConfig.model_validate(raw)
