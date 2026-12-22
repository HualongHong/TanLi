from __future__ import annotations

import json
import math
import os
import platform
import shutil
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import hash_input_path, now_iso, sha256_file, to_jsonable, with_self_hash, write_json
from .schemas_util import validate_schema


class PluginError(RuntimeError):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass
class PluginContext:
    preset_id: str
    run_id: str
    plan_id: str
    plan_sha256: str
    inputs: Dict[str, str]
    params: Dict[str, Any]
    out_dir: Path
    work_dir: Path
    runner_config: Dict[str, Any]
    runner_root: Path
    executed_steps: List[str] = field(default_factory=list)
    commands_log: List[Dict[str, Any]] = field(default_factory=list)
    artifacts_extra: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def r_dir(self) -> Path:
        return self.runner_root / "r"

    @property
    def rulepacks_dir(self) -> Path:
        return self.runner_root / "rulepacks"

    def log_step(self, text: str) -> None:
        self.executed_steps.append(text)

    def record_artifact(self, path: str | Path, name: str, semantic_type: str = "", **extra) -> Dict[str, Any]:
        p = Path(path)
        entry = {
            "name": name,
            "path": str(p.resolve()),
            "sha256": sha256_file(p),
            "size_bytes": p.stat().st_size,
        }
        if semantic_type:
            entry["semantic_type"] = semantic_type
        entry.update(extra)
        self.artifacts_extra.append(entry)
        return entry

    def add_qza(self, qza_path: str | Path, name: str, role: str = "artifact") -> Dict[str, Any]:
        from .qiime_bridge import inspect_qza_zip
        qp = Path(qza_path)
        info = inspect_qza_zip(str(qp))
        rec = {
            "name": name,
            "path": str(qp.resolve()),
            "uuid": info["uuid"],
            "semantic_type": info.get("type", ""),
            "format": info.get("format", ""),
            "sha256": sha256_file(qp),
            "is_qzv": info.get("is_qzv", qp.suffix.lower() == ".qzv"),
            "actions": info.get("actions", [])[:20],
            "role": role,
        }
        self.artifacts_extra.append(rec)
        return rec


class BasePlugin:
    plugin_id: str = ""
    requires_qiime: bool = False

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        return []

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        raise NotImplementedError

    def postcheck(self, ctx: PluginContext, exec_out: Dict[str, Any]) -> List[Dict[str, Any]]:
        return list(exec_out.get("postchecks") or [])


def _default_diagnostics(ctx: PluginContext, exec_out: Dict[str, Any], started: str, finished: str, versions: Dict[str, str]) -> Dict[str, Any]:
    diag = dict(exec_out.get("diagnostics") or {})
    diag.setdefault("assumptions", {"passed": [], "failed": [], "not_evaluable": ["assumptions_not_reported_by_plugin"]})
    diag.setdefault("postchecks", exec_out.get("postchecks") or [{"code": "execution_completed", "status": "PASS", "message_zh": "插件计算流程完成"}])
    diag.setdefault("effects", [])
    diag.setdefault("stress_tests", diag.get("sensitivity_runs", []))
    mf = dict(diag.get("method_facts") or {})
    sv = dict(mf.get("software_versions") or {})
    sv.setdefault("python_runner", platform.python_version())
    sv.setdefault("runner_package", "tanli-preset-runner 0.1.0")
    sv.update(versions)
    mf["software_versions"] = sv
    mf["executed_steps"] = list(ctx.executed_steps) + list(mf.get("executed_steps") or [])
    mf.setdefault("exclusions", {})
    diag["method_facts"] = mf
    diag["started_at"] = started
    diag["finished_at"] = finished
    diag["executed_steps"] = mf["executed_steps"]
    if ctx.commands_log:
        diag["commands_log"] = ctx.commands_log
    if "n_observations" not in diag:
        diag["n_observations"] = exec_out.get("n_observations")
    if "n_experimental_units" not in diag:
        diag["n_experimental_units"] = exec_out.get("n_experimental_units")
    return to_jsonable(diag)


def run_plugin(plugin: BasePlugin, plan: Dict[str, Any], out_dir: str | Path,
               runner_config: Dict[str, Any], runner_root: str | Path) -> Dict[str, Any]:
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    work_path = out_path / "work"
    work_path.mkdir(parents=True, exist_ok=True)
    r_root = Path(runner_root)

    inputs_abs: Dict[str, str] = {}
    for k, v in plan.get("inputs", {}).items():
        pv = Path(v)
        if not pv.is_absolute():
            pv = (Path.cwd() / pv).resolve()
        inputs_abs[k] = str(pv.resolve())

    ctx = PluginContext(
        preset_id=plan["preset_id"],
        run_id=plan["run_id"],
        plan_id=plan["plan_id"],
        plan_sha256=plan["plan_sha256"],
        inputs=inputs_abs,
        params=dict(plan.get("resolved_params") or {}),
        out_dir=out_path.resolve(),
        work_dir=work_path.resolve(),
        runner_config=runner_config,
        runner_root=r_root.resolve(),
    )

    started = now_iso()
    t0 = time.monotonic()
    status = "succeeded"
    exit_code = 0
    error_obj = None
    exec_out: Dict[str, Any] = {}
    versions: Dict[str, str] = {}
    outputs: List[Dict[str, Any]] = []
    qza_validation: List[Dict[str, Any]] = []
    qza_artifacts: List[Dict[str, Any]] = []
    replay_info: Dict[str, Any] = {}

    try:
        input_hashes_now = {}
        missing_inputs = []
        for port, p in ctx.inputs.items():
            try:
                input_hashes_now[port] = hash_input_path(p)
            except FileNotFoundError:
                missing_inputs.append(port)
        if missing_inputs:
            raise PluginError("INPUT_MISSING_AT_RUN",
                              "input port(s) missing at execution: %s" % ", ".join(sorted(missing_inputs)),
                              {"missing_ports": sorted(missing_inputs)})
        expected_hashes = plan.get("input_hashes") or {}
        for k in expected_hashes:
            if k not in input_hashes_now and not k.startswith("metadata_extra:"):
                raise PluginError("INPUT_MISSING_AT_RUN", f"input port {k} missing at execution")
        mismatches = {k: (expected_hashes.get(k), input_hashes_now.get(k)) for k in expected_hashes if not k.startswith("metadata_extra:") and expected_hashes.get(k) != input_hashes_now.get(k)}
        if mismatches:
            raise PluginError("INPUT_CONTENT_CHANGED", "input content hashes differ from RunPlan at runner execution time", {"mismatches": mismatches})

        pf_errors = plugin.preflight(ctx) or []
        if pf_errors:
            first = pf_errors[0]
            code = first.get("code", "PREFLIGHT_BLOCKED")
            msg = first.get("message_zh", "plugin preflight blocked execution")
            err = PluginError(code, msg, {"blocks": pf_errors})
            raise err

        ctx.log_step(f"加载预设插件 {plugin.plugin_id} 并执行计算")
        exec_out = plugin.execute(ctx) or {}
        status = exec_out.get("status", "succeeded")
        exit_code = int(exec_out.get("exit_code", 0 if status == "succeeded" else 1))
        versions.update(exec_out.get("software_versions") or {})

        raw_outputs = list(ctx.artifacts_extra) + list(exec_out.get("outputs") or [])
        staged_dir = out_path / "files"
        staged_dir.mkdir(parents=True, exist_ok=True)
        staged_outputs = []
        seen_o = set()
        for i, o in enumerate(raw_outputs):
            src = Path(o["path"])
            if not src.is_file():
                continue
            key = (o.get("name"), str(src.resolve()))
            if key in seen_o:
                continue
            seen_o.add(key)
            dst = staged_dir / ("%03d_%s" % (len(staged_outputs), src.name))
            if src.resolve() != dst.resolve():
                # 优先硬链接（同分区零拷贝，重型产物省一次全量读写），跨分区/不支持时回退复制
                try:
                    os.link(str(src), str(dst))
                except OSError:
                    shutil.copyfile(str(src), str(dst))
            rel_p = dst.relative_to(out_path).as_posix()
            rec = {"name": str(o.get("name") or src.name), "path": rel_p, "sha256": sha256_file(dst), "size_bytes": dst.stat().st_size}
            for k in ("semantic_type", "provenance_dropped_export", "parent_qza_uuid"):
                if k in o and o[k] is not None:
                    rec[k] = o[k]
            staged_outputs.append(rec)
        outputs = staged_outputs

        seen_q = set()
        qza_artifacts = []
        for a in ctx.artifacts_extra:
            p_a = str(a.get("path", ""))
            if p_a.endswith((".qza", ".qzv")) and p_a not in seen_q:
                seen_q.add(p_a)
                qza_artifacts.append(a)
        if plugin.requires_qiime or qza_artifacts:
            from .qiime_bridge import QBridge
            qb = QBridge(runner_config, work_dir=ctx.work_dir)
            qzas = [a["path"] for a in qza_artifacts if a["path"].endswith((".qza", ".qzv"))]
            if exec_out.get("validate_qzas_paths"):
                qzas = sorted(set(qzas + list(exec_out["validate_qzas_paths"])))
            from .qiime_bridge import validate_qzas_parallel
            qza_validation.extend(validate_qzas_parallel(qb, qzas, max_workers=6))
        if exec_out.get("qza_validation_extra"):
            qza_validation.extend(exec_out["qza_validation_extra"])
        if exec_out.get("qiime_artifacts_extra"):
            qza_artifacts.extend(exec_out["qiime_artifacts_extra"])
        if exec_out.get("replay_provenance"):
            replay_info = exec_out["replay_provenance"]
        if exec_out.get("postchecks") is not None:
            exec_out["postchecks"] = exec_out["postchecks"]

    except PluginError as exc:
        status = "failed"
        exit_code = 2 if exc.code in (
            "UNSUPPORTED_PARAMETER", "PRESET_NOT_IMPLEMENTED", "PREFLIGHT_BLOCKED",
            "PLUGIN_CONTRACT_MISMATCH", "INPUT_CONTENT_CHANGED", "INPUT_MISSING_AT_RUN",
            "RAREFIED_TABLE_FOR_DA", "DECONTAM_CONTROL_MISSING", "BATCH_GROUP_CONFOUNDED",
        ) else 1
        error_obj = {"code": exc.code, "message": exc.message, "details": to_jsonable(exc.details)}
        ctx.log_step(f"插件因 {exc.code} 终止")
    except Exception as exc:
        status = "failed"
        exit_code = 1
        error_obj = {"code": type(exc).__name__, "message": str(exc)[:1000], "traceback_tail": traceback.format_exc()[-2000:]}
        ctx.log_step(f"插件发生未预期异常 {type(exc).__name__}")

    finished = now_iso()
    duration = round(time.monotonic() - t0, 3)

    if not exec_out.get("postchecks") and status != "succeeded":
        exec_out["postchecks"] = [{"code": "run_failed", "status": "FAIL", "message_zh": (error_obj or {}).get("message", "运行失败")}]
    elif not exec_out.get("postchecks") and status == "succeeded":
        exec_out["postchecks"] = [{"code": "execution_completed", "status": "PASS", "message_zh": "插件执行完成并产出声明文件"}]

    diagnostics = _default_diagnostics(ctx, exec_out, started, finished, versions)
    diagnostics["duration_s"] = duration
    diagnostics["postchecks"] = to_jsonable(exec_out["postchecks"])

    if plugin.requires_qiime and not replay_info and status == "succeeded":
        from .qiime_bridge import QBridge
        qzas_ok = [q["path"] for q in qza_validation if q.get("passed") and str(q.get("path", "")).endswith(".qza")] if qza_validation else []
        if qzas_ok:
            qb = QBridge(runner_config, work_dir=work_path)
            replay_info = qb.replay_provenance(qzas_ok[:3], work_path / "replay_provenance")

    rr = {
        "schema_version": "run-result/v1",
        "run_id": ctx.run_id,
        "plan_id": ctx.plan_id,
        "plan_sha256": ctx.plan_sha256,
        "preset_id": ctx.preset_id,
        "status": status,
        "started_at": started,
        "finished_at": finished,
        "exit_code": exit_code,
        "outputs": to_jsonable(outputs),
        "metrics": to_jsonable(exec_out.get("metrics") or []),
        "diagnostics": diagnostics,
        "provenance_ref": "provenance.json",
    }
    if qza_artifacts:
        rr["qiime_artifacts"] = to_jsonable(qza_artifacts)
    if qza_validation:
        rr["qza_validation"] = to_jsonable(qza_validation)
        rr["replay_provenance"] = to_jsonable(replay_info or {"note_zh": "未运行 replay-provenance"})
    if exec_out.get("claim_summary_zh"):
        rr["claim_summary_zh"] = str(exec_out["claim_summary_zh"])
    if exec_out.get("sensitivity_consistency") is not None:
        rr["sensitivity_consistency"] = exec_out["sensitivity_consistency"]
    if error_obj is not None:
        rr["error"] = to_jsonable(error_obj)

    rr = with_self_hash(rr, "result_sha256")
    try:
        validate_schema(rr, "run-result-v1", runner_config)
    except Exception as exc:
        # 失败记录本身必须落盘：schema/配置异常不能阻止机器可读的失败结果产出
        sys.stderr.write(f"[run_plugin] run-result schema validation warning: {type(exc).__name__}: {exc}\n")
    write_json(rr, out_path / "run-result.json")

    manifest_files = {
        "run-result.json": {
            "rel_path": "run-result.json",
            "sha256": sha256_file(out_path / "run-result.json"),
            "size_bytes": (out_path / "run-result.json").stat().st_size,
        }
    }
    for o in rr["outputs"]:
        rel_norm = o["path"]
        rp = out_path / rel_norm
        manifest_files[rel_norm] = {"rel_path": rel_norm, "sha256": o["sha256"], "size_bytes": rp.stat().st_size}

    rm = with_self_hash({
        "schema_version": "run-manifest/v1",
        "run_id": ctx.run_id,
        "plan_id": ctx.plan_id,
        "plan_sha256": ctx.plan_sha256,
        "input_hashes": dict(plan.get("input_hashes") or {}),
        "files": sorted(manifest_files.values(), key=lambda x: x["rel_path"]),
        "created_at": finished,
        "exit_code": exit_code,
    }, "manifest_sha256")
    write_json(rm, out_path / "run-manifest.json")
    return rr
