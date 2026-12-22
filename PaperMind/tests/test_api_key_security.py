"""Tests ensuring API keys are never leaked via config dumps, logs, or API responses."""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from papermind.agents import DataQualityAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.llm.client import LLMClientFactory
from papermind.project import Project
from papermind.utils.config import SuiteConfig, load_config

TEST_KEY = f"sk-test-{uuid.uuid4().hex}"


def _config_dump_contains(dump: dict, value: str) -> bool:
    """Recursively check whether a value appears in a dict/list dump."""
    stack = [dump]
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            for v in obj.values():
                stack.append(v)
        elif isinstance(obj, list):
            stack.extend(obj)
        elif isinstance(obj, str) and value in obj:
            return True
    return False


def test_config_dump_masks_api_key(tmp_path, monkeypatch):
    """SuiteConfig.model_dump() and Project.to_dict() must not expose the API key."""
    monkeypatch.setenv("PAPERMIND_LLM_API_KEY", TEST_KEY)
    config = load_config()

    assert config.llm.get_api_key() == TEST_KEY
    dump = config.model_dump()
    assert not _config_dump_contains(dump, TEST_KEY)

    project = Project("secret_test", root_dir=tmp_path, config=config)
    project_dict = project.to_dict()
    assert not _config_dump_contains(project_dict, TEST_KEY)


def test_deepseek_factory_reads_env_key(monkeypatch):
    """LLMClientFactory should read DEEPSEEK_API_KEY and route to OpenAI-compatible client."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", TEST_KEY)
    monkeypatch.delenv("PAPERMIND_LLM_API_KEY", raising=False)

    client = LLMClientFactory.from_config({
        "provider": "deepseek",
        "model": "deepseek-chat",
    })
    assert client.base_url == "https://api.deepseek.com/v1"
    assert client.api_key == TEST_KEY
    assert client.model == "deepseek-chat"


def test_deepseek_factory_prefers_provider_specific_key(monkeypatch):
    """Provider-specific env var should win over the universal fallback."""
    monkeypatch.setenv("PAPERMIND_LLM_API_KEY", "universal-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", TEST_KEY)

    client = LLMClientFactory.from_config({"provider": "deepseek"})
    assert client.api_key == TEST_KEY


def test_audit_log_does_not_leak_key_in_inputs(tmp_path, monkeypatch):
    """Running an agent with an api_key in inputs must not write the key to the audit log."""
    monkeypatch.setenv("PAPERMIND_LLM_API_KEY", TEST_KEY)

    project_dir = tmp_path / "audit_secret_test"
    project = Project("audit_secret_test", root_dir=tmp_path, config=load_config())
    project.init()

    orch = WorkflowOrchestrator(project.project_dir)
    orch.register_agent(DataQualityAgent())

    # Create a minimal CSV so the agent can run
    csv_path = project_dir / "data" / "raw.csv"
    csv_path.write_text("a,b\n1,2\n3,4\n", encoding="utf-8")

    orch.run_agent("A1.1", {
        "input_data_path": str(csv_path),
        "llm_config": {"provider": "mock", "api_key": TEST_KEY},
    })

    log_lines = orch.logger.read()
    log_text = json.dumps(log_lines, ensure_ascii=False)
    assert TEST_KEY not in log_text
