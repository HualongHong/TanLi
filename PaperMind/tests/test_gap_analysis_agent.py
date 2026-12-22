"""Unit tests for A3.1 GapAnalysisAgent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from papermind.agents.gap_analysis_agent import GapAnalysisAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_profile(tmp_path: Path) -> Path:
    profile = {
        "dataset_info": {"n_rows": 300, "n_cols": 5},
        "variables": [
            {"name": "age", "type_inferred": "continuous"},
            {"name": "bmi", "type_inferred": "continuous"},
            {"name": "gender", "type_inferred": "categorical"},
            {"name": "outcome", "type_inferred": "binary"},
        ],
    }
    path = tmp_path / "data_profile.json"
    path.write_text(json.dumps(profile), encoding="utf-8")
    return path


@pytest.fixture
def sample_corpus(tmp_path: Path) -> Path:
    records = [
        {
            "uid": "WOS:0001",
            "title": "Age and outcome association",
            "abstract": "We study age and outcome.",
            "authors": ["Smith"],
            "year": 2022,
            "keywords": ["age", "outcome"],
            "journal": "J1",
        },
        {
            "uid": "WOS:0002",
            "title": "BMI prediction model",
            "abstract": "Predicting outcome with BMI.",
            "authors": ["Doe"],
            "year": 2023,
            "keywords": ["bmi", "prediction"],
            "journal": "J2",
        },
    ]
    path = tmp_path / "literature_corpus.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


class TestCandidateGeneration:
    def test_generate_candidates(self, sample_profile: Path) -> None:
        agent = GapAnalysisAgent()
        profile = json.loads(sample_profile.read_text(encoding="utf-8"))
        candidates = agent._generate_candidates(profile)
        assert len(candidates) > 0
        assert all("question_id" in c and "question_cn" in c for c in candidates)


class TestLiteratureRetrieval:
    def test_keyword_retrieval(self, sample_corpus: Path) -> None:
        agent = GapAnalysisAgent()
        literature = agent._read_corpus(sample_corpus)
        results = agent._retrieve_literature("age and outcome", literature, None, top_k=5)
        assert len(results) >= 1
        assert any("age" in r.get("title", "").lower() for r in results)


class TestComparisonMatrix:
    def test_build_matrix(self, sample_profile: Path, sample_corpus: Path) -> None:
        agent = GapAnalysisAgent()
        profile = json.loads(sample_profile.read_text(encoding="utf-8"))
        candidates = agent._generate_candidates(profile)
        literature = agent._read_corpus(sample_corpus)
        matrix = agent._build_comparison_matrix(candidates, literature, None)
        assert not matrix.empty
        assert {"question_id", "question_cn", "paper_title", "relevance_score"}.issubset(set(matrix.columns))


class TestAgentExecute:
    def test_success(self, sample_profile: Path, sample_corpus: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = GapAnalysisAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A3.1",
            inputs={
                "data_profile.json": str(sample_profile),
                "literature_corpus.jsonl": str(sample_corpus),
            },
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "gap_analysis.md" in result.outputs
        assert "comparison_matrix.csv" in result.outputs
        for path in result.outputs.values():
            assert Path(path).exists()

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = GapAnalysisAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A3.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED

    def test_profile_not_found(self, tmp_path: Path) -> None:
        agent = GapAnalysisAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A3.1",
            inputs={"data_profile.json": str(tmp_path / "none.json")},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
