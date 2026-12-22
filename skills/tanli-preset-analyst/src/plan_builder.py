from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from canonical import canonical_sha256, new_id, sha256_hex_bytes, utc_now_iso
from contracts import SKILL_ROOT, assert_valid, load_manifest, load_schema
from decisions import compute_plan_hash
from fingerprint import hash_input_path, is_secret_filename
from preflight import run_preflight


def default_runner_config_path() -> Path:
    env_cfg = os.environ.get("TANLI_RUNNER_CONFIG")
    if env_cfg:
        return Path(env_cfg)
    return Path.home() / ".local/share/tanli-preset-analyst/config/runner_config.json"


def compute_environment_lock_bindings(runner_config_path: Optional[str] = None,
                                      runner_repo_root: Optional[str] = None) -> Dict[str, Any]:
    """Hash external lock files + runner config so plan approval is bound to exact runtime locks."""
    from fingerprint import sha256_file

    bindings: Dict[str, Any] = {}
    cfg_p = Path(runner_config_path) if runner_config_path else default_runner_config_path()
    cfg: Dict[str, Any] = {}
    if cfg_p.is_file():
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        bindings["runner_config.json"] = sha256_file(str(cfg_p))

    repo_root = Path(runner_repo_root or cfg.get("repo_root") or (SKILL_ROOT.parents[1]))
    env_dir = repo_root / "preset-runner" / "envs"
    if env_dir.is_dir():
        for lf in sorted(env_dir.glob("*.lock.json")):
            bindings["envs/" + lf.name] = sha256_file(str(lf))
        mf = env_dir / "environment_manifest.json"
        if mf.is_file():
            bindings["envs/" + mf.name] = sha256_file(str(mf))
    if (repo_root / "preset-runner" / "uv.lock").is_file():
        bindings["uv.lock"] = sha256_file(str(repo_root / "preset-runner" / "uv.lock"))
    return bindings


def _build_dag(manifest: Dict[str, Any]) -> List[Dict[str, Any]]:
    dag = manifest.get("dag") or {}
    steps = dag.get("steps") if isinstance(dag, dict) else None
    if isinstance(steps, list) and steps:
        out = []
        for i, s in enumerate(steps):
            if isinstance(s, dict):
                out.append({"id": str(s.get("id") or ("step_%d" % (i + 1))),
                            "depends_on": list(s.get("depends_on") or []),
                            "kind": str(s.get("kind", "plugin_step"))})
        return out
    return [{"id": "step_1_%s" % manifest["id"].replace(".", "_"), "depends_on": [], "kind": "plugin_step"}]


def build_run_plan(request: Dict[str, Any], work_dir: Optional[str] = None,
                   runner_config_path: Optional[str] = None, check_inputs_exist: bool = True) -> Dict[str, Any]:
    preset_id = request["preset_id"]
    manifest = load_manifest(preset_id)
    inputs = dict(request.get("inputs") or {})
    parameters = dict(request.get("parameters") or {})
    metadata_files = list(request.get("metadata_files") or [])

    if manifest["status"] == "planned":
        from contracts import ContractError
        raise ContractError("PRESET_NOT_IMPLEMENTED", "preset %s is planned (not implemented); run/plan refuses to fabricate execution" % preset_id)

    pf = run_preflight(preset_id, inputs, parameters, metadata_files)
    if not pf["ok"]:
        from contracts import ContractError
        raise ContractError("PREFLIGHT_BLOCKED", "preflight blocked plan creation: %s" % "; ".join(b["code"] for b in pf["blocks"][:5]),
                            {"preflight_report": pf})

    input_hashes: Dict[str, str] = {}
    for port, p in sorted(inputs.items()):
        if is_secret_filename(Path(p).name):
            raise ValueError("refusing to include secret file %s in run plan" % p)
        if check_inputs_exist:
            input_hashes[port] = hash_input_path(p)
        else:
            input_hashes[port] = hash_input_path(p) if Path(p).exists() else ("missing:%s" % p)
    for mf in metadata_files:
        key = "metadata_extra:" + Path(mf).name
        if is_secret_filename(Path(mf).name):
            continue
        input_hashes[key] = hash_input_path(mf) if Path(mf).exists() else ("missing:%s" % mf)

    resolved_params = dict(pf["resolved_params"])
    for k in parameters:
        if k in manifest.get("certified_parameters", []):
            resolved_params[k] = parameters[k]

    now = utc_now_iso()
    plan_id = new_id("plan")
    run_id = request.get("run_id") or new_id("run")
    env_locks = compute_environment_lock_bindings(runner_config_path)

    decisions_list = request.get("decisions") or []
    provenance_policy = {
        "qiime_native_provenance": manifest.get("runtime", {}).get("engine") in ("qiime2-cli", "mixed") or preset_id.startswith("seq.amplicon"),
        "export_boundary_policy": "provenance_dropped_export marked with parent .qza UUID and SHA-256",
        "retain_qza_qzv": True,
        "no_semantic_type_laundering": True,
        "no_rarefied_table_for_da": True,
    }

    plan = {
        "schema_version": "run-plan/v1",
        "plan_id": plan_id,
        "run_id": run_id,
        "preset_id": preset_id,
        "preset_version": manifest.get("version", "0.1.0"),
        "created_at": now,
        "inputs": inputs,
        "parameters": parameters,
        "resolved_params": resolved_params,
        "environment_locks": env_locks,
        "dag": _build_dag(manifest),
        "human_gates_required": sorted(pf["human_gates_required"], key=lambda g: {"G1": 1, "G2": 2, "G3": 3}.get(g, 9)),
        "decisions": decisions_list,
        "input_hashes": input_hashes,
        "preflight_report": {
            "grade": pf["grade"], "warnings": pf["warnings"], "not_evaluable_hints": pf["not_evaluable_hints"],
            "preflight_report_sha256": canonical_sha256(pf),
        },
        "provenance_policy": provenance_policy,
    }
    plan["plan_sha256"] = compute_plan_hash(plan)
    assert_valid(plan, load_schema("run-plan-v1"), "run-plan-v1")

    if work_dir:
        pdir = Path(work_dir) / "plans" / plan_id
        pdir.mkdir(parents=True, exist_ok=True)
        ppath = pdir / "run-plan.json"
        ppath.write_text(json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return plan
