"""Unit tests for A10.1-A10.3 FinalizeAgents."""

from __future__ import annotations

from pathlib import Path

import pytest

from papermind.agents.finalize_agent import AbstractAgent, KeywordsAgent, TitleAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_sections(tmp_path: Path) -> list[Path]:
    paths = []
    for name, content in [
        ("introduction.md", "# Introduction\n\nBackground and gap."),
        ("methods.md", "# Methods\n\nLogistic regression."),
        ("results.md", "# Results\n\nAge was associated with outcome (OR 1.03)."),
    ]:
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        paths.append(path)
    return paths


class TestAbstractAgent:
    def test_success(self, sample_sections, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = AbstractAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A10.1",
            inputs={"sections": [str(p) for p in sample_sections], "llm_config": {"provider": "mock"}},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "abstract.md" in result.outputs

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = AbstractAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A10.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED


class TestKeywordsAgent:
    def test_success(self, sample_sections, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = KeywordsAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A10.2",
            inputs={"sections": [str(p) for p in sample_sections], "top_k": 5},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "keywords.md" in result.outputs
        assert len(result.metadata["keywords"]) <= 5


class TestTitleAgent:
    def test_success(self, sample_sections, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = TitleAgent()
        inputs = AgentInput(
            task_id="t4",
            agent_id="A10.3",
            inputs={"sections": [str(p) for p in sample_sections], "llm_config": {"provider": "mock"}},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "title.md" in result.outputs
