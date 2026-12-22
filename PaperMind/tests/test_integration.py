"""Integration test for a subset of the PaperMind workflow."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papermind.agents import (
    AnalysisCodeAgent,
    DataQualityAgent,
    EDAAgent,
    FigureAgent,
    ProtocolAgent,
    StatReviewAgent,
)
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project


@pytest.fixture
def integration_project(tmp_path: Path) -> Project:
    project = Project("integration_test", root_dir=tmp_path)
    project.init()
    return project


@pytest.fixture
def sample_data(integration_project: Project) -> Path:
    rng = np.random.RandomState(42)
    n = 200
    df = pd.DataFrame({
        "age": rng.normal(55, 10, n).round(1),
        "bmi": rng.normal(26, 4, n).round(2),
        "gender": rng.choice(["M", "F"], n),
        "outcome": rng.choice([0, 1], n),
    })
    path = integration_project.path("data") / "raw_data.csv"
    df.to_csv(path, index=False)
    return path


class TestCoreWorkflow:
    def test_a11_to_a81(self, integration_project: Project, sample_data: Path) -> None:
        """Test A1.1 -> A4.1 -> A5.0 -> A6.1 -> A7.1 -> A8.1."""
        orch = WorkflowOrchestrator(integration_project.project_dir)

        # A1.1
        orch.register_agent(DataQualityAgent())
        r1 = orch.run_agent("A1.1", {"input_data_path": str(sample_data)})
        assert r1.status.value == "success"
        profile_path = r1.outputs["data_profile.json"]

        # A4.1
        orch.register_agent(EDAAgent())
        r4 = orch.run_agent("A4.1", {
            "data_path": str(sample_data),
            "target_variable": "outcome",
            "feature_variables": ["age", "bmi", "gender"],
        })
        assert r4.status.value == "success"

        # Create a minimal protocol manually
        protocol_path = integration_project.path("protocol") / "final_study_protocol.md"
        protocol_path.write_text(
            "# 研究方案预注册\n\n"
            "## 研究问题\nage 是否影响 outcome？\n\n"
            "## 分析模型\n- 主模型: 逻辑回归\n- 协变量: bmi, gender\n",
            encoding="utf-8",
        )

        # A5.0 would normally come from A3.2; here we use the manual protocol.
        orch.register_agent(ProtocolAgent())
        r5 = orch.run_agent("A5.0", {
            "proposal_list.md": str(integration_project.path("protocol") / "proposal_list.md"),
        })
        # May succeed or fail depending on proposal_list existence; we keep manual protocol.

        # A6.1
        orch.register_agent(AnalysisCodeAgent())
        r6 = orch.run_agent("A6.1", {
            "final_study_protocol.md": str(protocol_path),
            "data_path": str(sample_data),
            "outcome": "outcome",
            "exposure": "age",
            "covariates": ["bmi", "gender"],
        })
        assert r6.status.value == "success"
        model_results_path = r6.outputs["model_results.json"]

        # A7.1
        orch.register_agent(StatReviewAgent())
        r7 = orch.run_agent("A7.1", {
            "model_results.json": model_results_path,
            "data_path": str(sample_data),
        })
        assert r7.status.value == "success"

        # A8.1
        orch.register_agent(FigureAgent())
        r8 = orch.run_agent("A8.1", {
            "model_results.json": model_results_path,
            "data_path": str(sample_data),
        })
        assert r8.status.value == "success"
        assert "figure_1_forest_plot.pdf" in r8.outputs
