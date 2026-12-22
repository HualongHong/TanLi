from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import runner_client
from runner_client import (
    RunnerExecutionError,
    clean_subprocess_env,
    execute_plan_via_runner,
    load_runner_config,
)


def _write_cfg(tmp_path: Path, **over) -> str:
    cfg = {"python_venv": sys.executable, "qiime_prefix": str(tmp_path / "qiime"), "gnupg_home": str(tmp_path / "gnupg")}
    cfg.update(over)
    p = tmp_path / "runner_config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return str(p)


def _minimal_plan(tmp_path: Path) -> dict:
    data = tmp_path / "input.csv"
    data.write_text("a,b\n1,2\n", encoding="utf-8")
    return {
        "schema_version": "run-plan/v1",
        "run_id": "run-test-1",
        "plan_id": "plan-test-1",
        "plan_sha256": "0" * 64,
        "preset_id": "demo.echo",
        "preset_version": "1.0.0",
        "inputs": {"data": str(data)},
        "resolved_params": {},
        "input_hashes": {},
        "created_at": "2026-01-01T00:00:00Z",
    }


def test_config_missing_file(tmp_path):
    with pytest.raises(RunnerExecutionError) as ei:
        load_runner_config(str(tmp_path / "nope.json"))
    assert ei.value.code == "RUNNER_CONFIG_NOT_FOUND"


def test_config_invalid_json(tmp_path):
    p = tmp_path / "runner_config.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(RunnerExecutionError) as ei:
        load_runner_config(str(p))
    assert ei.value.code == "RUNNER_CONFIG_INVALID"


def test_config_non_object_json(tmp_path):
    p = tmp_path / "runner_config.json"
    p.write_text("[1,2,3]", encoding="utf-8")
    with pytest.raises(RunnerExecutionError) as ei:
        load_runner_config(str(p))
    assert ei.value.code == "RUNNER_CONFIG_INVALID"


def test_config_missing_python_venv(tmp_path):
    cfg_path = _write_cfg(tmp_path, python_venv=None)
    with pytest.raises(RunnerExecutionError) as ei:
        load_runner_config(cfg_path)
    assert ei.value.code == "RUNNER_CONFIG_INVALID"
    assert "python_venv" in str(ei.value)


def test_config_python_venv_not_executable(tmp_path):
    fake = tmp_path / "not-a-python"
    fake.write_text("junk", encoding="utf-8")
    fake.chmod(0o644)
    cfg_path = _write_cfg(tmp_path, python_venv=str(fake))
    with pytest.raises(RunnerExecutionError) as ei:
        load_runner_config(cfg_path)
    assert ei.value.code == "RUNNER_CONFIG_INVALID"


@pytest.mark.parametrize("bad_timeout", [0, -5, True, "60", float("nan"), float("inf")])
def test_execute_plan_rejects_invalid_timeout(tmp_path, bad_timeout):
    cfg_path = _write_cfg(tmp_path)
    plan = _minimal_plan(tmp_path)
    with pytest.raises(RunnerExecutionError) as ei:
        execute_plan_via_runner(plan, str(tmp_path / "plan.json"), str(tmp_path / "work"),
                                runner_config_path=cfg_path, timeout_s=bad_timeout)
    assert ei.value.code == "RUNNER_INVALID_TIMEOUT"
    # 校验失败必须发生在任何落盘副作用之前
    assert not (tmp_path / "work").exists()


def test_spawn_failure_mapped_to_runner_spawn_failed(tmp_path):
    fake = tmp_path / "not-a-python"
    fake.write_text("junk-not-an-elf", encoding="utf-8")
    fake.chmod(0o755)
    cfg_path = _write_cfg(tmp_path, python_venv=str(fake))
    plan = _minimal_plan(tmp_path)
    with pytest.raises(RunnerExecutionError) as ei:
        execute_plan_via_runner(plan, str(tmp_path / "plan.json"), str(tmp_path / "work"),
                                runner_config_path=cfg_path, timeout_s=30)
    assert ei.value.code == "RUNNER_SPAWN_FAILED"
    assert ei.value.details.get("argv0") == str(fake)


def test_spawn_failure_at_low_level(tmp_path):
    with pytest.raises(RunnerExecutionError) as ei:
        runner_client._run_process_group(["/nonexistent/tanli-runner"], str(tmp_path), {}, 30,
                                         str(tmp_path / "o.log"), str(tmp_path / "e.log"))
    assert ei.value.code == "RUNNER_SPAWN_FAILED"


def test_process_group_timeout_kills_children(tmp_path):
    t0 = time.monotonic()
    stats = runner_client._run_process_group(
        [sys.executable, "-c", "import time; time.sleep(60)"], str(tmp_path), {}, 1,
        str(tmp_path / "o.log"), str(tmp_path / "e.log"))
    dt = time.monotonic() - t0
    assert stats["timed_out"] is True
    assert dt < 20
    assert (tmp_path / "o.log").is_file() and (tmp_path / "e.log").is_file()


def test_execute_plan_happy_path_attaches_stats(tmp_path, monkeypatch):
    cfg_path = _write_cfg(tmp_path)
    plan = _minimal_plan(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    def fake_pgrp(argv, cwd, env, timeout_s, stdout_log, stderr_log):
        out_dir = Path(stdout_log).parent
        # PYTHON* 必须被清洗；PYTHONPATH 只允许出现受信的 runner src
        assert "PYTHONSTARTUP" not in env and "PYTHONHOME" not in env
        assert "API_KEY_X" not in env
        assert env["PYTHONPATH"].endswith(str(Path("preset-runner") / "src"))
        (out_dir / "run-result.json").write_text(json.dumps(
            {"status": "succeeded", "exit_code": 0, "run_id": plan["run_id"]}), encoding="utf-8")
        return {"returncode": 0, "timed_out": False, "duration_s": 0.01, "pid": 4242}

    monkeypatch.setattr(runner_client, "_run_process_group", fake_pgrp)
    rr = execute_plan_via_runner(plan, str(plan_path), str(tmp_path / "work"),
                                 runner_config_path=cfg_path, timeout_s=30)
    assert rr["status"] == "succeeded"
    assert rr["_runner_exec_stats"]["pid"] == 4242
    run_dir = tmp_path / "work" / "runs" / plan["run_id"]
    assert (run_dir / "run-request.json").is_file()


def test_clean_subprocess_env_scrubs_secrets_python_and_proxies(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("PYTHONPATH", "/tmp/evil")
    monkeypatch.setenv("PYTHONSTARTUP", "/tmp/evil.py")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:3128")
    monkeypatch.delenv("OMP_NUM_THREADS", raising=False)
    env = clean_subprocess_env("/repo/preset-runner", offline_env=True, extra={"CUSTOM": "1"})
    assert "OPENAI_API_KEY" not in env
    assert "PYTHONSTARTUP" not in env
    assert "PYTHONDONTWRITEBYTECODE" in env
    assert env["HTTPS_PROXY"] == "http://127.0.0.1:9"
    assert env["HTTP_PROXY"] == "http://127.0.0.1:9"
    assert env["PYTHONPATH"] == str(Path("/repo/preset-runner") / "src")
    assert env["OMP_NUM_THREADS"] == "4"
    assert env["CUSTOM"] == "1"
    assert env["LANG"] == "C.UTF-8"


def test_clean_subprocess_env_offline_can_be_disabled(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:3128")
    env = clean_subprocess_env(None, offline_env=False)
    assert env["HTTPS_PROXY"] == "http://proxy.corp:3128"
