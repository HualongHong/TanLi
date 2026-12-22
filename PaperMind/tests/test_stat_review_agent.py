"""Unit tests for A7.1 StatReviewAgent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from papermind.agents.stat_review_agent import StatReviewAgent
from papermind.core.agent_input import AgentInput, AgentStatus, NextAction


@pytest.fixture
def good_results(tmp_path: Path) -> Path:
    results = {
        "model_info": {"n_obs": 300, "pseudo_r_squared": 0.15},
        "coefficients": {"Intercept": -1.2, "age": 0.03, "bmi": 0.05},
        "odds_ratios": {"Intercept": 0.3, "age": 1.03, "bmi": 1.05},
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
def bad_results(tmp_path: Path) -> Path:
    results = {
        "model_info": {"n_obs": 20},
        "coefficients": {"Intercept": float("inf"), "age": 0.03},
        "pvalues": {"Intercept": 0.001, "age": 0.02},
    }
    path = tmp_path / "model_results.json"
    path.write_text(json.dumps(results), encoding="utf-8")
    return path


class TestChecks:
    def test_pass_checks(self, good_results: Path) -> None:
        agent = StatReviewAgent()
        results = json.loads(good_results.read_text(encoding="utf-8"))
        checks = agent._run_checks(results, n_obs=300, alpha=0.05)
        assert all(c["status"] != "FAIL" for c in checks)

    def test_fail_convergence(self, bad_results: Path) -> None:
        agent = StatReviewAgent()
        results = json.loads(bad_results.read_text(encoding="utf-8"))
        checks = agent._run_checks(results, n_obs=20, alpha=0.05)
        statuses = {c["item"]: c["status"] for c in checks}
        assert statuses["模型收敛"] == "FAIL"


class TestOutcome:
    def test_pass_outcome(self) -> None:
        agent = StatReviewAgent()
        checks = [{"status": "PASS"}, {"status": "PASS"}]
        assert agent._determine_outcome(checks) == "PASS"

    def test_rework_outcome(self) -> None:
        agent = StatReviewAgent()
        checks = [{"status": "PASS"}, {"status": "FAIL"}]
        assert agent._determine_outcome(checks) == "NEEDS_REWORK"


class TestAgentExecute:
    def test_success_pass(self, good_results: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = StatReviewAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A7.1",
            inputs={"model_results.json": str(good_results)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "stat_review.md" in result.outputs
        assert Path(result.outputs["stat_review.md"]).exists()
        assert result.next_recommendation == NextAction.PROCEED

    def test_success_rework(self, bad_results: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = StatReviewAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A7.1",
            inputs={"model_results.json": str(bad_results)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert result.metadata["outcome"] == "NEEDS_REWORK"
        assert result.next_recommendation == NextAction.REWORK

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = StatReviewAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A7.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
