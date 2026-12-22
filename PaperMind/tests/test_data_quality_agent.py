"""Unit tests for A1.1 DataQualityAgent."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papermind.agents.data_quality_agent import DataQualityAgent
from papermind.core.agent_input import AgentInput
from papermind.core.agent_input import AgentStatus


@pytest.fixture
def sample_dataframe() -> pd.DataFrame:
    rng = np.random.RandomState(42)
    n = 100
    return pd.DataFrame(
        {
            "age": rng.normal(50, 12, n).round(1),
            "gender": rng.choice(["M", "F"], n),
            "bmi": rng.normal(25, 4, n).round(2),
            "weight": rng.normal(70, 15, n).round(2),
            "income": np.where(
                rng.rand(n) < 0.2, np.nan, rng.lognormal(10, 0.8, n)
            ).round(2),
            "id": range(n),
        }
    )


@pytest.fixture
def agent() -> DataQualityAgent:
    return DataQualityAgent()


class TestTypeInference:
    def test_continuous(self, agent: DataQualityAgent) -> None:
        s = pd.Series([1.0, 2.0, 3.0, 4.0])
        assert agent._infer_type(s) == "continuous"

    def test_discrete(self, agent: DataQualityAgent) -> None:
        s = pd.Series([1, 2, 3, 4, 5], dtype="int64")
        assert agent._infer_type(s) == "discrete"

    def test_binary(self, agent: DataQualityAgent) -> None:
        s = pd.Series([True, False, True, True])
        assert agent._infer_type(s) == "binary"

    def test_categorical(self, agent: DataQualityAgent) -> None:
        s = pd.Series(["A", "B", "A", "C"] * 5)
        assert agent._infer_type(s) == "categorical"

    def test_datetime(self, agent: DataQualityAgent) -> None:
        s = pd.to_datetime(pd.Series(["2020-01-01", "2020-02-01", "2020-03-01"]))
        assert agent._infer_type(s) == "datetime"


class TestOutlierDetection:
    def test_iqr_outliers(self, agent: DataQualityAgent) -> None:
        s = pd.Series([1, 2, 3, 4, 5, 100])
        assert agent._count_iqr_outliers(s) == 1

    def test_zscore_outliers(self, agent: DataQualityAgent) -> None:
        s = pd.Series([0] * 20 + [100])
        assert agent._count_zscore_outliers(s) == 1

    def test_zscore_no_outliers(self, agent: DataQualityAgent) -> None:
        s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
        assert agent._count_zscore_outliers(s) == 0


class TestDataReading:
    def test_read_csv(self, agent: DataQualityAgent, tmp_path: Path) -> None:
        path = tmp_path / "data.csv"
        pd.DataFrame({"a": [1, 2], "b": [3, 4]}).to_csv(path, index=False)
        df = agent._read_data(path)
        assert df.shape == (2, 2)

    def test_read_xlsx(self, agent: DataQualityAgent, tmp_path: Path) -> None:
        path = tmp_path / "data.xlsx"
        pd.DataFrame({"a": [1, 2], "b": [3, 4]}).to_excel(path, index=False)
        df = agent._read_data(path)
        assert df.shape == (2, 2)

    def test_unsupported_extension(self, agent: DataQualityAgent, tmp_path: Path) -> None:
        path = tmp_path / "data.xyz"
        path.write_text("foo")
        with pytest.raises(ValueError, match="不支持的文件格式"):
            agent._read_data(path)


class TestExecute:
    def test_success(self, agent: DataQualityAgent, sample_dataframe: pd.DataFrame, tmp_path: Path) -> None:
        data_path = tmp_path / "raw_data.csv"
        sample_dataframe.to_csv(data_path, index=False)
        project_dir = tmp_path / "proj"
        project_dir.mkdir()

        inputs = AgentInput(
            task_id="t1",
            agent_id="A1.1",
            inputs={"input_data_path": str(data_path)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)

        assert result.status == AgentStatus.SUCCESS
        assert "data_quality_report.html" in result.outputs
        assert "data_profile.json" in result.outputs

        html_path = Path(result.outputs["data_quality_report.html"])
        json_path = Path(result.outputs["data_profile.json"])
        assert html_path.exists()
        assert json_path.exists()

        profile = json.loads(json_path.read_text(encoding="utf-8"))
        assert profile["dataset_info"]["n_rows"] == len(sample_dataframe)
        assert profile["dataset_info"]["n_cols"] == len(sample_dataframe.columns)
        assert len(profile["variables"]) == len(sample_dataframe.columns)

    def test_missing_input(self, agent: DataQualityAgent, tmp_path: Path) -> None:
        inputs = AgentInput(
            task_id="t2",
            agent_id="A1.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
        assert "input_data_path" in (result.error or "")

    def test_file_not_found(self, agent: DataQualityAgent, tmp_path: Path) -> None:
        inputs = AgentInput(
            task_id="t3",
            agent_id="A1.1",
            inputs={"input_data_path": str(tmp_path / "nonexistent.csv")},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
        assert "不存在" in (result.error or "")


class TestProfile:
    def test_income_recommendation(self, agent: DataQualityAgent, tmp_path: Path) -> None:
        df = pd.DataFrame(
            {
                "x": range(50),
                "income": np.concatenate([np.full(20, np.nan), np.random.rand(30)]),
            }
        )
        data_path = tmp_path / "data.csv"
        df.to_csv(data_path, index=False)
        project_dir = tmp_path / "proj"
        project_dir.mkdir()

        inputs = AgentInput(
            task_id="t4",
            agent_id="A1.1",
            inputs={"input_data_path": str(data_path)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        profile = json.loads(
            Path(result.outputs["data_profile.json"]).read_text(encoding="utf-8")
        )
        recs = {r["var"]: r for r in profile["preprocessing_recommendations"]}
        assert "income" in recs
        assert recs["income"]["priority"] == "high"
