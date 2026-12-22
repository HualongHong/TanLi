from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import write_json
from .plugin_base import PluginContext, PluginError


class RBridge:
    def __init__(self, runner_config: Dict[str, Any]):
        self.cfg = runner_config

    def r_entry_for(self, script_name: str, role: Optional[str] = None) -> Dict[str, str]:
        rmap = self.cfg.get("r_env_map") or {}
        by_script = rmap.get("by_script") or {}
        rkey = role or by_script.get(script_name) or "stats"
        entry = rmap.get(rkey)
        if entry is None:
            for k in ("stats", "ms", "qiime"):
                if k in rmap:
                    entry = rmap[k]
                    break
        if not entry:
            raise PluginError("R_ENV_MAP_MISSING", f"no R environment mapped for script {script_name} (key={rkey})")
        rscript = entry["rscript"]
        if not Path(rscript).is_file():
            raise PluginError("RSCRIPT_NOT_FOUND", f"Rscript not found: {rscript}")
        return {"rscript": rscript, "prefix": entry.get("prefix") or str(Path(rscript).resolve().parents[1]), "role_key": rkey}

    def run_script(self, ctx: PluginContext, script_name: str, payload: Dict[str, Any],
                   work_subdir: str, timeout_s: int = 1800, role: Optional[str] = None,
                   script_path_override: Optional[str] = None) -> Dict[str, Any]:
        script_path = Path(script_path_override) if script_path_override else (ctx.r_dir / script_name)
        if not script_path.is_file():
            raise PluginError("R_SCRIPT_FILE_MISSING", f"R script not found: {script_path}")

        entry = self.r_entry_for(script_name, role=role)
        prefix = Path(entry["prefix"])
        rscript = entry["rscript"]

        job_dir = ctx.work_dir / work_subdir
        job_dir.mkdir(parents=True, exist_ok=True)
        req_path = job_dir / "r-request.json"
        write_json(payload, req_path)

        env = {k: v for k, v in os.environ.items() if not any(t in k.upper() for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")) and not k.startswith("PYTHON")}
        env.update({
            "PATH": f"{prefix}/bin:/usr/bin:/bin",
            "CONDA_PREFIX": str(prefix),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "OMP_NUM_THREADS": "4",
            "OPENBLAS_NUM_THREADS": "4",
            "MKL_NUM_THREADS": "4",
            "MPLBACKEND": "Agg",
            "HOME": str(Path.home()),
        })

        out_log = job_dir / "r.stdout.log"
        err_log = job_dir / "r.stderr.log"
        argv = [rscript, "--vanilla", str(script_path.resolve()), str(req_path.resolve()), str(job_dir.resolve())]
        t0 = time.monotonic()
        timed_out = False
        with out_log.open("wb") as of, err_log.open("wb") as ef:
            proc = subprocess.Popen(argv, env=env, cwd=str(job_dir), shell=False, start_new_session=True, stdout=of, stderr=ef)
            try:
                rc = proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    pass
                rc = proc.returncode if proc.returncode is not None else -9
        dur = time.monotonic() - t0

        ctx.commands_log.append({
            "kind": "rscript",
            "script": script_name,
            "rscript_path": rscript,
            "r_env_role": entry["role_key"],
            "argv": argv,
            "returncode": rc if rc is not None else -1,
            "timed_out": timed_out,
            "duration_s": round(dur, 3),
            "work_dir": str(job_dir),
        })

        if timed_out:
            raise PluginError("R_SCRIPT_TIMEOUT", f"R script {script_name} timed out after {timeout_s}s and process group killed")

        r_res_path = job_dir / "r_result.json"
        stderr_tail = err_log.read_text(encoding="utf-8", errors="replace")[-3000:]
        stdout_tail = out_log.read_text(encoding="utf-8", errors="replace")[-1500:]
        if not r_res_path.is_file():
            raise PluginError("R_SCRIPT_NO_JSON_RESULT",
                              f"R script {script_name} exited rc={rc} without writing r_result.json",
                              {"returncode": rc, "stderr_tail": stderr_tail, "stdout_tail": stdout_tail, "work_dir": str(job_dir)})
        res = json.loads(r_res_path.read_text(encoding="utf-8"))
        if rc not in (0, None) and res.get("r_status") == "ok":
            raise PluginError("R_SCRIPT_NONZERO_EXIT", f"R script {script_name} exited rc={rc}", {"stderr_tail": stderr_tail})
        if res.get("r_status") != "ok":
            raise PluginError(
                res.get("error_code") or "R_EXECUTION_ERROR",
                f"R script {script_name} reported error: {res.get('error_message', 'unknown R error')}",
                {"stderr_tail": stderr_tail, "work_dir": str(job_dir), "r_session_info": res.get("session_info"), "error_calls": res.get("error_calls")},
            )
        res["_r_work_dir"] = str(job_dir)
        res["_r_stderr_tail"] = stderr_tail[-600:]
        return res
