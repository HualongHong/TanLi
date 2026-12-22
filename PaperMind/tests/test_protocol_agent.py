"""Unit tests for A5.0 ProtocolAgent."""

from __future__ import annotations

from pathlib import Path

import pytest

from papermind.agents.protocol_agent import ProtocolAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_proposal(tmp_path: Path) -> Path:
    content = """# Candidate Proposal List

## Proposal 1 （综合得分: 48）

**研究问题**: 年龄是否影响结局？

**假设**: 年龄越大，结局风险越高。

**分析方法**: 逻辑回归

**预期发现**: 年龄与结局显著正相关

**创新性**: 6 / 10 | **可行性**: 8 / 10
"""
    path = tmp_path / "proposal_list.md"
    path.write_text(content, encoding="utf-8")
    return path


class TestExtractProposal:
    def test_extract_first(self, sample_proposal: Path) -> None:
        text = sample_proposal.read_text(encoding="utf-8")
        proposal = ProtocolAgent._extract_selected_proposal(text, 0)
        assert proposal is not None
        assert "年龄" in proposal["research_question"]
        assert proposal["analysis_method"] == "逻辑回归"


class TestAgentExecute:
    def test_success(self, sample_proposal: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = ProtocolAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A5.0",
            inputs={
                "proposal_list.md": str(sample_proposal),
                "llm_config": {"provider": "mock"},
            },
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "final_study_protocol.md" in result.outputs
        content = Path(result.outputs["final_study_protocol.md"]).read_text(encoding="utf-8")
        assert "# 研究方案预注册" in content

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = ProtocolAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A5.0",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
