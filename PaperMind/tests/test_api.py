"""Tests for PaperMind FastAPI."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from papermind.api.main import PROJECTS, app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def sample_data(tmp_path: Path) -> Path:
    path = tmp_path / "data.csv"
    pd.DataFrame({
        "age": [30, 40, 50, 60],
        "gender": ["M", "F", "M", "F"],
        "outcome": [0, 1, 0, 1],
    }).to_csv(path, index=False)
    return path


class TestProjectInit:
    def test_init_project(self, client: TestClient, sample_data: Path) -> None:
        response = client.post("/v1/project/init", json={
            "data_path": str(sample_data),
            "project_name": "api_test",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "initialized"
        assert "project_id" in data
        assert "project_dir" in data


class TestStageRun:
    def test_run_a11(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        response = client.post(f"/v1/project/{project_id}/stage/1/run", json={
            "agent_id": "A1.1",
            "agent_params": {"input_data_path": str(sample_data)},
        })
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "data_quality_report.html" in data["output_files"]

    def test_unknown_agent(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        response = client.post(f"/v1/project/{project_id}/stage/1/run", json={
            "agent_id": "A99.9",
            "agent_params": {},
        })
        assert response.status_code == 400

    def test_stage_mismatch(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        response = client.post(f"/v1/project/{project_id}/stage/5/run", json={
            "agent_id": "A1.1",
            "agent_params": {},
        })
        assert response.status_code == 400


class TestStatusAndOutput:
    def test_status(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        status = client.get(f"/v1/project/{project_id}/status")
        assert status.status_code == 200
        data = status.json()
        assert data["current_state"] == "S0_IDLE"
        assert "audit_log" in data

    def test_output(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        client.post(f"/v1/project/{project_id}/stage/1/run", json={
            "agent_id": "A1.1",
            "agent_params": {"input_data_path": str(sample_data)},
        })

        response = client.get(f"/v1/project/{project_id}/output/data_profile.json")
        assert response.status_code == 200


class TestHumanDecisionAndAbort:
    def test_human_decision(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        response = client.post(f"/v1/project/{project_id}/human-decision", json={
            "decision_point": "H2",
            "decision": {"selected_proposal": 0},
            "feedback": "Looks good",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "PASS"
        assert data["decision_point"] == "H2"

    def test_abort(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]

        response = client.post(f"/v1/project/{project_id}/abort", json={"reason": "test"})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "aborted"

    def test_run_after_abort(self, client: TestClient, sample_data: Path) -> None:
        init = client.post("/v1/project/init", json={"data_path": str(sample_data)})
        project_id = init.json()["project_id"]
        client.post(f"/v1/project/{project_id}/abort", json={"reason": "test"})

        response = client.post(f"/v1/project/{project_id}/stage/1/run", json={
            "agent_id": "A1.1",
            "agent_params": {"input_data_path": str(sample_data)},
        })
        assert response.status_code == 410
