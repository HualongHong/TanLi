"""Unit tests for A8.1 FigureAgent."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papermind.agents.figure_agent import FigureAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_results(tmp_path: Path) -> Path:
    results = {
        "model_info": {"n_obs": 300},
        "coefficients": {"Intercept": -1.0, "age": 0.03, "bmi": 0.05},
        "odds_ratios": {"Intercept": 0.37, "age": 1.03, "bmi": 1.05},
        "or_conf_int_95": {
            "age": [1.01, 1.05],
            "bmi": [1.02, 1.08],
            "Intercept": [0.2, 0.5],
        },
        "pvalues": {"Intercept": 0.001, "age": 0.02, "bmi": 0.03},
    }
    path = tmp_path / "model_results.json"
    path.write_text(json.dumps(results), encoding="utf-8")
    return path


@pytest.fixture
def sample_data(tmp_path: Path) -> Path:
    df = pd.DataFrame({
        "age": np.random.normal(50, 10, 100),
        "bmi": np.random.normal(25, 4, 100),
        "outcome": np.random.choice([0, 1], 100),
    })
    path = tmp_path / "data.csv"
    df.to_csv(path, index=False)
    return path


class TestForestPlot:
    def test_generate_forest_plot(self, sample_results: Path, tmp_path: Path) -> None:
        agent = FigureAgent()
        results = json.loads(sample_results.read_text(encoding="utf-8"))
        paths = agent._generate_forest_plot(results, tmp_path / "figs", tmp_path / "data")
        assert "figure_1_forest_plot.pdf" in paths
        assert "figure_1_data.csv" in paths
        assert Path(paths["figure_1_forest_plot.pdf"]).exists()


class TestDescriptiveFigures:
    def test_generate_descriptive(self, sample_data: Path, tmp_path: Path) -> None:
        agent = FigureAgent()
        paths = agent._generate_descriptive_figures(sample_data, tmp_path / "figs", tmp_path / "data")
        assert "figure_2_distributions.pdf" in paths


class TestAgentExecute:
    def test_success(self, sample_results: Path, sample_data: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = FigureAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A8.1",
            inputs={"model_results.json": str(sample_results), "data_path": str(sample_data)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "figure_1_forest_plot.pdf" in result.outputs
        assert "figure_stats_mapping.json" in result.outputs

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = FigureAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A8.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
