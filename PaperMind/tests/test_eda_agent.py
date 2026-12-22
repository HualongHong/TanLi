"""Unit tests for A4.1 EDAAgent."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papermind.agents.eda_agent import EDAAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_data(tmp_path: Path) -> Path:
    rng = np.random.RandomState(42)
    n = 100
    df = pd.DataFrame(
        {
            "age": rng.normal(50, 10, n).round(1),
            "gender": rng.choice(["M", "F"], n),
            "bmi": rng.normal(25, 4, n).round(2),
            "income": np.where(rng.rand(n) < 0.2, np.nan, rng.lognormal(10, 0.5, n)).round(2),
            "outcome": rng.choice([0, 1], n),
        }
    )
    path = tmp_path / "data.csv"
    df.to_csv(path, index=False)
    return path


class TestDescriptiveStatistics:
    def test_numeric_stats(self) -> None:
        agent = EDAAgent()
        df = pd.DataFrame({"x": [1.0, 2.0, 3.0, np.nan], "y": ["a", "b", "a", "b"]})
        stats = agent._descriptive_statistics(df, "y")
        assert stats["x"]["type"] == "numeric"
        assert stats["x"]["n"] == 3
        assert stats["y"]["type"] == "categorical"


class TestBivariateAnalysis:
    def test_numeric_correlation(self) -> None:
        agent = EDAAgent()
        df = pd.DataFrame({"x": [1, 2, 3, 4, 5], "outcome": [2, 4, 6, 8, 10]})
        results = agent._bivariate_analysis(df, "outcome")
        assert len(results) == 1
        assert results[0]["variable"] == "x"
        assert results[0]["correlation"] == pytest.approx(1.0, abs=0.01)

    def test_categorical_chi2(self) -> None:
        agent = EDAAgent()
        df = pd.DataFrame({"g": ["A", "A", "B", "B"], "outcome": [0, 1, 0, 1]})
        results = agent._bivariate_analysis(df, "outcome")
        assert len(results) == 1
        assert results[0]["type"] == "categorical"
        assert "chi2_pvalue" in results[0]


class TestVariableSelection:
    def test_default_selection(self) -> None:
        agent = EDAAgent()
        df = pd.DataFrame({
            "id": range(100),
            "age": np.random.rand(100),
            "name": [f"p{i}" for i in range(100)],
            "outcome": np.random.rand(100),
        })
        selected = agent._select_variables(df, "outcome", [])
        assert "age" in selected
        assert "id" not in selected
        assert "name" not in selected

    def test_explicit_features(self) -> None:
        agent = EDAAgent()
        df = pd.DataFrame({"a": [1, 2], "b": [3, 4], "outcome": [0, 1]})
        selected = agent._select_variables(df, "outcome", ["a"])
        assert selected == ["a"]


class TestAgentExecute:
    def test_success(self, sample_data: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = EDAAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A4.1",
            inputs={
                "data_path": str(sample_data),
                "target_variable": "outcome",
                "feature_variables": ["age", "bmi"],
            },
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "eda_report.html" in result.outputs
        assert "eda_findings.md" in result.outputs
        for path in result.outputs.values():
            assert Path(path).exists()

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = EDAAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A4.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED

    def test_target_not_found(self, sample_data: Path, tmp_path: Path) -> None:
        agent = EDAAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A4.1",
            inputs={"data_path": str(sample_data), "target_variable": "missing"},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
