"""Unit tests for A3.2 ProposalAgent."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from papermind.agents.proposal_agent import ProposalAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_gap_files(tmp_path: Path) -> Tuple[Path, Path]:
    gap_path = tmp_path / "gap_analysis.md"
    gap_path.write_text("# 知识缺口\n\n发现年龄与结局关联的研究缺口。\n", encoding="utf-8")

    matrix_path = tmp_path / "comparison_matrix.csv"
    df = pd.DataFrame({
        "question_id": ["Q1", "Q2"],
        "question_cn": ["年龄是否影响结局？", "BMI 是否预测结局？"],
        "outcome": ["outcome", "outcome"],
        "exposure": ["age", "bmi"],
        "paper_title": ["Age study", "BMI study"],
        "relevance_score": [3, 2],
    })
    df.to_csv(matrix_path, index=False, encoding="utf-8")
    return gap_path, matrix_path


class TestProposalParsing:
    def test_parse_json_array(self) -> None:
        text = '[{"research_question": "Q1", "novelty_score": 7, "feasibility_score": 8}]'
        proposals = ProposalAgent._parse_proposals(text)
        assert len(proposals) == 1
        assert proposals[0]["research_question"] == "Q1"
        assert proposals[0]["novelty_score"] == 7

    def test_parse_markdown_block(self) -> None:
        text = "```json\n[{\"research_question\": \"Q1\", \"novelty_score\": 7, \"feasibility_score\": 8}]\n```"
        proposals = ProposalAgent._parse_proposals(text)
        assert len(proposals) == 1


class TestTemplateProposals:
    def test_template_from_matrix(self, sample_gap_files) -> None:
        _, matrix_path = sample_gap_files
        df = pd.read_csv(matrix_path)
        agent = ProposalAgent()
        proposals = agent._template_proposals(df, max_proposals=2)
        assert len(proposals) == 2
        assert "年龄" in proposals[0]["research_question"]


class TestAgentExecute:
    def test_success(self, sample_gap_files, tmp_path: Path) -> None:
        gap_path, matrix_path = sample_gap_files
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = ProposalAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A3.2",
            inputs={
                "gap_analysis.md": str(gap_path),
                "comparison_matrix.csv": str(matrix_path),
                "llm_config": {"provider": "mock"},
            },
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "proposal_list.md" in result.outputs
        content = Path(result.outputs["proposal_list.md"]).read_text(encoding="utf-8")
        assert "# Candidate Proposal List" in content

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = ProposalAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A3.2",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
