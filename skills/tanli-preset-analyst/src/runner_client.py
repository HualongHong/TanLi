from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from contracts import ContractError
from plan_builder import default_runner_config_path


class RunnerExecutionError(RuntimeError):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def load_runner_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(config_path) if config_path else default_runner_config_path()
    if not p.is_file():
        raise RunnerExecutionError("RUNNER_CONFIG_NOT_FOUND",
                                   "runner_config.json not found at %s (run preset-runner/scripts/setup_envs.py setup stages first)" % p)
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RunnerExecutionError("RUNNER_CONFIG_INVALID", "runner_config.json is not valid JSON: %s" % exc)
    if not isinstance(cfg, dict):
        raise RunnerExecutionError("RUNNER_CONFIG_INVALID", "runner_config.json top level must be a JSON object")
    venv_py = cfg.get("python_venv")
    if not isinstance(venv_py, str) or not venv_py.strip():
        raise RunnerExecutionError("RUNNER_CONFIG_INVALID", "runner_config.json missing non-empty string field 'python_venv'")
    if not Path(venv_py).is_file() or not os.access(venv_py, os.X_OK):
        raise RunnerExecutionError("RUNNER_CONFIG_INVALID", "python_venv %r is not an executable file" % venv_py)
    return cfg


def _validate_timeout(timeout_s: Any) -> float:
    if (isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s) or timeout_s <= 0):
        raise RunnerExecutionError("RUNNER_INVALID_TIMEOUT",
                                   "timeout_s must be a positive finite number of seconds, got %r" % (timeout_s,))
    return float(timeout_s)


def clean_subprocess_env(runner_root: Optional[str] = None, offline_env: bool = True,
                         extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env: Dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if any(t in ku for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            continue
        if ku.startswith("PYTHON"):
            continue
        env[k] = v
    env["LANG"] = "C.UTF-8"
    env["LC_ALL"] = "C.UTF-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if runner_root:
        env["PYTHONPATH"] = str(Path(runner_root) / "src")
    if offline_env:
        for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            env[pk] = "http://127.0.0.1:9"
        for nk in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
            env[nk] = ""
    env["OMP_NUM_THREADS"] = env.get("OMP_NUM_THREADS", "4")
    env["OPENBLAS_NUM_THREADS"] = env.get("OPENBLAS_NUM_THREADS", "4")
    env["MPLBACKEND"] = "Agg"
    if extra:
        env.update(extra)
    return env


def _run_process_group(argv: List[str], cwd: str, env: Dict[str, str], timeout_s: int,
                       stdout_log: str, stderr_log: str) -> Dict[str, Any]:
    t0 = time.monotonic()
    with open(stdout_log, "wb") as out_f, open(stderr_log, "wb") as err_f:
        try:
            proc = subprocess.Popen(
                [str(a) for a in argv], cwd=cwd, env=env, shell=False,
                start_new_session=True, stdout=out_f, stderr=err_f,
            )
        except OSError as exc:
            raise RunnerExecutionError(
                "RUNNER_SPAWN_FAILED",
                "failed to spawn runner process %r: %s" % (argv[0], exc),
                {"argv0": str(argv[0]), "errno": exc.errno, "strerror": exc.strerror or str(exc)},
            )
        timed_out = False
        try:
            rc = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
            rc = proc.returncode if proc.returncode is not None else -9
    dt = time.monotonic() - t0
    return {"returncode": rc, "timed_out": timed_out, "duration_s": round(dt, 3), "pid": proc.pid}


def execute_plan_via_runner(plan: Dict[str, Any], plan_path: str, work_dir: str,
                            runner_config_path: Optional[str] = None,
                            timeout_s: int = 3600) -> Dict[str, Any]:
    timeout_s = _validate_timeout(timeout_s)
    cfg = load_runner_config(runner_config_path)
    out_dir = Path(work_dir) / "runs" / plan["run_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    req_payload = {
        "schema_version": "run-request/v1",
        "request_id": plan["plan_id"],
        "preset_id": plan["preset_id"],
        "preset_version": plan["preset_version"],
        "inputs": plan["inputs"],
        "parameters": plan["resolved_params"],
        "created_at": plan["created_at"],
    }
    req_path = out_dir / "run-request.json"
    req_path.write_text(json.dumps(req_payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    runner_root = Path(__file__).resolve().parents[3] / "preset-runner"
    if not (runner_root / "src" / "tanli_preset_runner").is_dir():
        runner_root = Path(plan.get("runner_root_override") or runner_root)

    venv_py = cfg["python_venv"]
    cfg_file = str(Path(runner_config_path).resolve() if runner_config_path else default_runner_config_path())
    argv = [
        venv_py, "-B", "-m", "tanli_preset_runner", "run-step",
        "--plan", str(Path(plan_path).resolve()),
        "--request", str(req_path),
        "--output", str(out_dir),
        "--runner-config", cfg_file,
    ]
    env = clean_subprocess_env(str(runner_root), offline_env=True, extra={
        "TANLI_RUNNER_CONFIG": cfg_file,
        "GNUPGHOME": cfg.get("gnupg_home", env_default_gnupg()),
    })
    stats = _run_process_group(argv, str(out_dir), env, timeout_s,
                               str(out_dir / "stdout.log"), str(out_dir / "stderr.log"))
    rr_path = out_dir / "run-result.json"
    if stats["timed_out"]:
        raise RunnerExecutionError("RUNNER_TIMEOUT", "runner subprocess exceeded timeout %ds and process group killed" % timeout_s,
                                   {"stats": stats, "stderr_tail": _tail_text(out_dir / "stderr.log")})
    if not rr_path.is_file():
        raise RunnerExecutionError("RUNNER_NO_RESULT_FILE",
                                   "runner exited rc=%s without producing run-result.json" % stats["returncode"],
                                   {"stats": stats, "stderr_tail": _tail_text(out_dir / "stderr.log"),
                                    "stdout_tail": _tail_text(out_dir / "stdout.log")})
    rr = json.loads(rr_path.read_text(encoding="utf-8"))
    rr["_runner_exec_stats"] = stats
    return rr


def env_default_gnupg() -> str:
    return str(Path.home() / ".local/share/tanli-preset-analyst/gnupg-silva")


def _tail_text(p: Path, n: int = 3000) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")[-n:]
    except OSError:
        return ""


def execute_bundle_in_isolated_dir(bundle_dir: str, isolated_dir: str, runner_config_path: Optional[str] = None,
                                   timeout_s: int = 7200) -> Dict[str, Any]:
    timeout_s = _validate_timeout(timeout_s)
    cfg = load_runner_config(runner_config_path)
    iso = Path(isolated_dir)
    iso.mkdir(parents=True, exist_ok=True)
    cfg_file = str(Path(runner_config_path).resolve() if runner_config_path else default_runner_config_path())
    # Use bundle's embedded runner code copy exclusively (simulate foreign machine with no source checkout)
    bundle_py_src = Path(bundle_dir).resolve() / "runtime_bundle" / "src"
    if not (bundle_py_src / "tanli_preset_runner").is_dir():
        raise RunnerExecutionError("BUNDLE_MISSING_RUNTIME_SRC", "bundle missing runtime_bundle/src/tanli_preset_runner")

    argv = [
        cfg["python_venv"], "-B", "-m", "tanli_preset_runner", "run-bundle",
        "--bundle", str(Path(bundle_dir).resolve()),
        "--output", str(iso / "run_output"),
        "--runner-config", cfg_file,
        "--work-dir", str(iso / "work"),
    ]
    env = clean_subprocess_env(None, offline_env=True, extra={
        "PYTHONPATH": str(bundle_py_src),
        "TANLI_RUNNER_CONFIG": cfg_file,
        "GNUPGHOME": cfg.get("gnupg_home", env_default_gnupg()),
    })
    # Ensure PYTHONPATH does not include main repo preset-runner
    env["PYTHONPATH"] = str(bundle_py_src)
    stats = _run_process_group(argv, str(iso), env, timeout_s, str(iso / "stdout.log"), str(iso / "stderr.log"))
    rr_path = iso / "run_output" / "run-result.json"
    if stats["timed_out"] or not rr_path.is_file():
        raise RunnerExecutionError("BUNDLE_RUN_FAILED", "isolated bundle execution failed (timed_out=%s)" % stats["timed_out"],
                                   {"stats": stats, "stderr_tail": _tail_text(iso / "stderr.log")})
    rr = json.loads(rr_path.read_text(encoding="utf-8"))
    rr["_runner_exec_stats"] = stats
    return rr
