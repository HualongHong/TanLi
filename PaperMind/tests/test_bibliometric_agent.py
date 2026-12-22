"""Unit tests for A2.2 BibliometricAgent."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from papermind.agents.bibliometric_agent import BibliometricAgent, clean_keywords
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_corpus(tmp_path: Path) -> Path:
    """生成一个示例文献语料 JSONL。"""
    path = tmp_path / "literature_corpus.jsonl"
    records = [
        {
            "uid": "WOS:0001",
            "title": "Machine learning in healthcare",
            "abstract": "Abstract 1",
            "authors": ["Smith, J", "Doe, A"],
            "year": 2023,
            "keywords": ["machine learning", "healthcare", "ai"],
            "cited_references_count": 45,
            "doi": "10.1/ml",
            "journal": "Journal of AI",
            "wos_categories": ["Computer Science"],
            "source_file": "test",
        },
        {
            "uid": "WOS:0002",
            "title": "Deep learning for images",
            "abstract": "Abstract 2",
            "authors": ["Zhang, Y", "Smith, J"],
            "year": 2022,
            "keywords": ["deep learning", "image analysis", "ai"],
            "cited_references_count": 80,
            "doi": "10.1/dl",
            "journal": "Nature",
            "wos_categories": ["Computer Science"],
            "source_file": "test",
        },
        {
            "uid": "WOS:0003",
            "title": "Healthcare analytics",
            "abstract": "Abstract 3",
            "authors": ["Doe, A"],
            "year": 2023,
            "keywords": ["healthcare", "analytics", "machine learning"],
            "cited_references_count": 12,
            "doi": "10.1/ha",
            "journal": "Journal of AI",
            "wos_categories": ["Medicine"],
            "source_file": "test",
        },
    ]
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


class TestKeywordCleaning:
    def test_basic_cleaning(self) -> None:
        assert clean_keywords(["  Machine Learning ", "AI", "the", "a", ""]) == [
            "machine learning",
            "ai",
        ]

    def test_deduplication(self) -> None:
        assert clean_keywords(["AI", "ai", " Ai "]) == ["ai"]


class TestCooccurrence:
    def test_build_cooccurrence(self, sample_corpus: Path) -> None:
        agent = BibliometricAgent()
        records = agent._read_corpus(sample_corpus)
        df = agent._build_cooccurrence(records)
        assert not df.empty
        assert {"keyword_1", "keyword_2", "cooccurrence"}.issubset(set(df.columns))
        # ai 与 machine learning 共现 1 次（文献 1）
        row = df[(df["keyword_1"] == "ai") & (df["keyword_2"] == "machine learning")]
        if row.empty:
            row = df[(df["keyword_1"] == "machine learning") & (df["keyword_2"] == "ai")]
        assert not row.empty
        assert row.iloc[0]["cooccurrence"] == 1


class TestTopicClustering:
    def test_build_topics(self, sample_corpus: Path) -> None:
        agent = BibliometricAgent()
        records = agent._read_corpus(sample_corpus)
        cooc_df = agent._build_cooccurrence(records)
        topic_df = agent._build_topics(cooc_df, records)
        assert not topic_df.empty
        assert {"cluster_id", "topic_label", "keyword"}.issubset(set(topic_df.columns))


class TestReport:
    def test_build_report(self, sample_corpus: Path) -> None:
        agent = BibliometricAgent()
        records = agent._read_corpus(sample_corpus)
        cooc_df = agent._build_cooccurrence(records)
        topic_df = agent._build_topics(cooc_df, records)
        report = agent._build_report(records, cooc_df, topic_df)
        assert "# 文献计量分析报告" in report
        assert "文献总数: 3" in report
        assert "核心作者" in report
        assert "核心期刊" in report


class TestAgentExecute:
    def test_success(self, sample_corpus: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = BibliometricAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A2.2",
            inputs={"literature_corpus.jsonl": str(sample_corpus)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "bibliometric_report.md" in result.outputs
        assert "topic_clusters.csv" in result.outputs
        assert "cooccurrence_matrix.csv" in result.outputs

        for path in result.outputs.values():
            assert Path(path).exists()

        report = Path(result.outputs["bibliometric_report.md"]).read_text(encoding="utf-8")
        assert "# 文献计量分析报告" in report

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = BibliometricAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A2.2",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED

    def test_empty_corpus(self, tmp_path: Path) -> None:
        empty_path = tmp_path / "empty.jsonl"
        empty_path.write_text("", encoding="utf-8")
        agent = BibliometricAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A2.2",
            inputs={"literature_corpus.jsonl": str(empty_path)},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
