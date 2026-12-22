"""Unit tests for A9.1-A9.5 ManuscriptAgents."""

from __future__ import annotations

from pathlib import Path

import pytest

from papermind.agents.manuscript_agent import (
    DiscussionAgent,
    IntroductionAgent,
    ManuscriptAgent,
    MethodsAgent,
    ResultsAgent,
)
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_protocol(tmp_path: Path) -> Path:
    path = tmp_path / "final_study_protocol.md"
    path.write_text("# 研究方案预注册\n\n## 研究问题\nage 是否影响 outcome？\n", encoding="utf-8")
    return path


class TestManuscriptAgent:
    def test_methods_agent(self, sample_protocol: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = MethodsAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A9.1",
            inputs={"final_study_protocol.md": str(sample_protocol), "llm_config": {"provider": "mock"}},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert Path(result.outputs["manuscript.md"]).exists()

    def test_results_agent(self, sample_protocol: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = ResultsAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A9.2",
            inputs={"final_study_protocol.md": str(sample_protocol), "llm_config": {"provider": "mock"}},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS

    def test_generic_section(self, sample_protocol: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = ManuscriptAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A9.x",
            inputs={
                "section": "discussion",
                "final_study_protocol.md": str(sample_protocol),
                "llm_config": {"provider": "mock"},
            },
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = MethodsAgent()
        inputs = AgentInput(
            task_id="t4",
            agent_id="A9.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
