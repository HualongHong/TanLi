"""Unit tests for A9.3 GroundedTheoryAgent."""

from __future__ import annotations

from pathlib import Path

import pytest

from papermind.agents.grounded_theory_agent import GroundedTheoryAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_eda_findings(tmp_path: Path) -> Path:
    path = tmp_path / "eda_findings.md"
    path.write_text(
        "# EDA Findings\n\n"
        "年龄与结局显著相关（p < 0.05）。\n"
        "BMI 较高的个体结局风险更高。\n"
        "性别之间无显著差异。\n",
        encoding="utf-8",
    )
    return path


class TestCoding:
    def test_open_coding(self, sample_eda_findings: Path) -> None:
        agent = GroundedTheoryAgent()
        text = sample_eda_findings.read_text(encoding="utf-8")
        codes = agent._open_coding(text)
        assert len(codes) > 0
        assert any("年龄" in c["raw_statement"] for c in codes)

    def test_axial_coding(self, sample_eda_findings: Path) -> None:
        agent = GroundedTheoryAgent()
        text = sample_eda_findings.read_text(encoding="utf-8")
        open_codes = agent._open_coding(text)
        axial = agent._axial_coding(open_codes)
        assert len(axial) > 0
        categories = {c["category"] for c in axial}
        assert "人口学特征" in categories or "统计关联" in categories


class TestAgentExecute:
    def test_success(self, sample_eda_findings: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = GroundedTheoryAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A9.3",
            inputs={"eda_findings.md": str(sample_eda_findings), "llm_config": {"provider": "mock"}},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "open_codes.csv" in result.outputs
        assert "axial_codes.csv" in result.outputs
        assert "grounded_theory_framework.md" in result.outputs

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = GroundedTheoryAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A9.3",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
