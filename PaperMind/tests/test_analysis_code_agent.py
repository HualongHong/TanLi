"""Unit tests for A6.1 AnalysisCodeAgent."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papermind.agents.analysis_code_agent import AnalysisCodeAgent
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_data(tmp_path: Path) -> Path:
    rng = np.random.RandomState(42)
    n = 200
    df = pd.DataFrame({
        "age": rng.normal(50, 10, n).round(1),
        "bmi": rng.normal(25, 4, n).round(2),
        "gender": rng.choice(["M", "F"], n),
        "outcome": rng.choice([0, 1], n),
    })
    path = tmp_path / "data.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture
def sample_protocol(tmp_path: Path) -> Path:
    content = """# 研究方案预注册

## 研究问题
age 是否影响 outcome？

## 假设
H1: age 越大，outcome 风险越高。

## 分析模型
- 主模型: 逻辑回归
- 协变量: bmi, gender

## 假设检验标准
- α = 0.05
"""
    path = tmp_path / "final_study_protocol.md"
    path.write_text(content, encoding="utf-8")
    return path


class TestProtocolParsing:
    def test_parse_logistic_protocol(self, sample_protocol: Path) -> None:
        text = sample_protocol.read_text(encoding="utf-8")
        parsed = AnalysisCodeAgent._parse_protocol(text)
        assert parsed["analysis_method"] == "logistic"
        assert parsed["covariates"] == ["bmi", "gender"]


class TestScriptGeneration:
    def test_generate_logistic_script(self, sample_protocol: Path, sample_data: Path, tmp_path: Path) -> None:
        agent = AnalysisCodeAgent()
        parsed = agent._parse_protocol(sample_protocol.read_text(encoding="utf-8"))
        parsed["outcome"] = "outcome"
        parsed["exposure"] = "age"
        script = agent._generate_script(
            parsed, str(sample_data), str(tmp_path / "out"), sample_protocol.read_text(encoding="utf-8")
        )
        assert "logit" in script
        assert "outcome" in script
        assert "age" in script


class TestAgentExecute:
    def test_success(self, sample_protocol: Path, sample_data: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = AnalysisCodeAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A6.1",
            inputs={
                "final_study_protocol.md": str(sample_protocol),
                "data_path": str(sample_data),
            },
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "analysis_script.py" in result.outputs
        assert "model_results.json" in result.outputs
        assert Path(result.outputs["model_results.json"]).exists()

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = AnalysisCodeAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A6.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
