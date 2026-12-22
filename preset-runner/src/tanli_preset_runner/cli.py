from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

from .common import compute_plan_hash, hash_input_path, now_iso, sha256_file, with_self_hash, write_json
from .plugin_base import PluginError, run_plugin
from .schemas_util import validate_schema
from . import get_plugin_registry


def _load_json(p: str | Path) -> Any:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _runner_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _write_simple_failure(plan: Dict[str, Any], out_dir: Path, status: str, exit_code: int, code: str, message: str,
                          cfg: Dict[str, Any]) -> Dict[str, Any]:
    rr = with_self_hash({
        "schema_version": "run-result/v1",
        "run_id": plan["run_id"],
        "plan_id": plan["plan_id"],
        "plan_sha256": plan["plan_sha256"],
        "preset_id": plan["preset_id"],
        "status": status,
        "started_at": now_iso(),
        "finished_at": now_iso(),
        "exit_code": exit_code,
        "outputs": [],
        "metrics": [],
        "diagnostics": {
            "assumptions": {"passed": [], "failed": [], "not_evaluable": [code]},
            "postchecks": [{"code": code, "status": "FAIL", "message_zh": message}],
            "method_facts": {"software_versions": {"runner": "0.1.0"}, "executed_steps": [message], "exclusions": {}},
        },
        "provenance_ref": "provenance.json",
        "error": {"code": code, "message": message},
    }, "result_sha256")
    try:
        validate_schema(rr, "run-result-v1", cfg)
    except Exception as exc:
        # 失败记录本身必须落盘：schema/配置异常不能阻止机器可读的失败结果产出
        sys.stderr.write(f"[run-step] run-result schema validation warning: {type(exc).__name__}: {exc}\n")
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(rr, out_dir / "run-result.json")
    rm = with_self_hash({
        "schema_version": "run-manifest/v1",
        "run_id": plan["run_id"], "plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"],
        "input_hashes": dict(plan.get("input_hashes") or {}),
        "files": [{"rel_path": "run-result.json", "sha256": sha256_file(out_dir / "run-result.json"), "size_bytes": (out_dir / "run-result.json").stat().st_size}],
        "created_at": now_iso(), "exit_code": exit_code,
    }, "manifest_sha256")
    write_json(rm, out_dir / "run-manifest.json")
    return rr


def _lookup_preset_status(preset_id: str, cfg: Dict[str, Any]) -> str:
    skill_root = cfg.get("skill_root")
    cand = Path(skill_root) / "presets" / f"{preset_id}.json" if skill_root else None
    if cand and cand.is_file():
        return str(_load_json(cand).get("status", "planned"))
    return "implemented"


def cmd_run_step(args: argparse.Namespace) -> int:
    plan = _load_json(args.plan)
    cfg = _load_json(args.runner_config)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    reg = get_plugin_registry()

    preset_id = plan["preset_id"]
    status_manifest = _lookup_preset_status(preset_id, cfg)
    if preset_id not in reg or status_manifest == "planned":
        _write_simple_failure(plan, out_dir, "planned_not_implemented", 3, "PRESET_NOT_IMPLEMENTED",
                              f"preset {preset_id} is not implemented in this runner (status={status_manifest})", cfg)
        return 3

    plugin = reg[preset_id]
    rr = run_plugin(plugin, plan, out_dir, cfg, _runner_root())
    return 0 if rr["status"] == "succeeded" and rr["exit_code"] == 0 else (3 if rr["status"] == "planned_not_implemented" else 2)


def _resolve_bundle_path(bundle_dir: Path, val: str) -> Path:
    p = Path(val)
    if p.is_absolute():
        # Keep portability: bundle executable plan stores relative paths; absolute only if already valid
        if p.exists():
            return p.resolve()
    return (bundle_dir / val).resolve()


def cmd_run_bundle(args: argparse.Namespace) -> int:
    bundle_dir = Path(args.bundle).resolve()
    out_dir = Path(args.output).resolve()
    work_dir = Path(args.work_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    cfg = _load_json(args.runner_config)

    bmanifest = _load_json(bundle_dir / "bundle_manifest.json")
    orig_plan = _load_json(bundle_dir / "run-plan.json")
    exec_plan = _load_json(bundle_dir / "executable-plan.json")

    if compute_plan_hash(exec_plan) != exec_plan.get("plan_sha256") or exec_plan["plan_sha256"] != bmanifest.get("plan_sha256") or orig_plan.get("plan_sha256") != bmanifest.get("plan_sha256"):
        _write_simple_failure(exec_plan, out_dir, "failed", 2, "PLAN_HASH_MISMATCH", "bundle plan_sha256 mismatch between manifest and plans", cfg)
        return 3

    # Verify embedded environment lock files match plan hashes
    expected_locks = exec_plan.get("environment_locks") or {}
    rt_root = bundle_dir / "runtime_bundle"
    lock_mismatches = []
    for key, exp_sha in expected_locks.items():
        if key == "runner_config.json":
            got_sha = sha256_file(args.runner_config)
        elif key == "uv.lock":
            lp = rt_root / "uv.lock"
            got_sha = sha256_file(lp) if lp.is_file() else "missing"
        elif key.startswith("envs/"):
            lp = rt_root / key
            got_sha = sha256_file(lp) if lp.is_file() else "missing"
        else:
            continue
        if got_sha != exp_sha:
            lock_mismatches.append({"lock": key, "expected": exp_sha, "got": got_sha})
    if lock_mismatches:
        _write_simple_failure(exec_plan, out_dir, "failed", 2, "ENV_LOCK_CHANGED", "bundle environment locks do not match plan environment_locks", cfg)
        return 3

    # Rebind input paths to absolute paths inside bundle and verify content hashes
    rebound = dict(exec_plan)
    new_inputs: Dict[str, str] = {}
    for port, rel_val in exec_plan.get("inputs", {}).items():
        abs_p = _resolve_bundle_path(bundle_dir, rel_val)
        if not abs_p.exists():
            _write_simple_failure(exec_plan, out_dir, "failed", 2, "BUNDLE_INPUT_MISSING", f"bundle input for port {port} missing: {abs_p}", cfg)
            return 3
        got_h = hash_input_path(abs_p)
        exp_h = (exec_plan.get("input_hashes") or {}).get(port)
        if exp_h and got_h != exp_h:
            _write_simple_failure(exec_plan, out_dir, "failed", 2, "INPUT_CONTENT_CHANGED", f"bundle input hash mismatch for port {port}", cfg)
            return 3
        new_inputs[port] = str(abs_p)
    rebound["inputs"] = new_inputs
    rebound_plan_path = work_dir / "rebound-plan.json"
    write_json(rebound, rebound_plan_path)

    reg = get_plugin_registry()
    preset_id = rebound["preset_id"]
    if preset_id not in reg:
        _write_simple_failure(rebound, out_dir, "planned_not_implemented", 3, "PRESET_NOT_IMPLEMENTED", f"preset {preset_id} not implemented", cfg)
        return 3
    # run_plugin validates input hashes by resolving plan["inputs"] (already absolute) and comparing to input_hashes
    rr = run_plugin(reg[preset_id], rebound, out_dir, cfg, rt_root)
    # Record isolated execution metadata into run-result diagnostics honestly? run-result hash is self-contained; record via stdout
    sys.stderr.write(f"[run-bundle] executed preset {preset_id} from bundle runtime_root={rt_root} plan_sha256={rr['plan_sha256']}\n")
    return 0 if rr["status"] == "succeeded" and rr["exit_code"] == 0 else 2


def cmd_healthcheck(args: argparse.Namespace) -> int:
    reg = get_plugin_registry()
    out = {"ok": True, "implemented_plugins": len(reg), "plugin_ids": sorted(reg.keys())}
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_verify_locks(args: argparse.Namespace) -> int:
    cfg = _load_json(args.runner_config)
    envs_dir = _runner_root() / "envs"
    repo_envs = Path(cfg.get("repo_root", "")) / "preset-runner" / "envs"
    use_envs = envs_dir if (envs_dir / "environment_manifest.json").is_file() else repo_envs
    manifest = _load_json(use_envs / "environment_manifest.json")
    results = {}
    prefix_map: Dict[str, Path] = {"qiime2": Path(cfg["qiime_prefix"])}
    for k, pth in (manifest.get("r_env_layout") or cfg.get("r_env_layout") or {}).get("prefixes", {}).items():
        prefix_map[k] = Path(pth)
    all_ok = True
    fields_check = ("version", "build", "subdir", "url", "sha256", "md5")
    for key, info in manifest.get("conda_locks", {}).items():
        lock_name = Path(info["lock_file"]).name
        lock_data = _load_json(use_envs / lock_name)
        prefix = prefix_map[key]
        cur = {}
        for jf in (prefix / "conda-meta").glob("*.json"):
            if jf.name == "history":
                continue
            rec = _load_json(jf)
            cur[rec["name"]] = rec
        exp = {pkg["name"]: pkg for pkg in lock_data["packages"]}
        missing = sorted(set(exp) - set(cur))
        extra = sorted(set(cur) - set(exp))
        changed = []
        for k in exp:
            if k in cur and any(exp[k].get(f) != cur[k].get(f) for f in fields_check):
                changed.append(k)
        changed.sort()
        missing_hash_fields = sorted(k for k, pkg in exp.items() if not pkg.get("sha256") or not pkg.get("md5"))
        ok = (not missing and not extra and not changed and not missing_hash_fields and len(exp) == len(cur))
        all_ok = all_ok and ok
        results[key] = {
            "prefix": str(prefix), "ok": ok, "expected_packages": len(exp), "current_packages": len(cur),
            "verified_fields": ["name"] + list(fields_check), "missing": missing[:5], "extra": extra[:5],
            "changed": changed[:5], "missing_sha256_or_md5": missing_hash_fields[:5],
            "lock_sha256": sha256_file(use_envs / lock_name),
        }
    print(json.dumps({"ok": all_ok, "results": results}, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="tanli_preset_runner")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("run-step")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--request")
    sp.add_argument("--output", required=True)
    sp.add_argument("--runner-config", required=True)
    sp.set_defaults(func=cmd_run_step)

    sp = sub.add_parser("run-bundle")
    sp.add_argument("--bundle", required=True)
    sp.add_argument("--output", required=True)
    sp.add_argument("--runner-config", required=True)
    sp.add_argument("--work-dir", required=True)
    sp.set_defaults(func=cmd_run_bundle)

    sp = sub.add_parser("healthcheck")
    sp.add_argument("--runner-config")
    sp.set_defaults(func=cmd_healthcheck)

    sp = sub.add_parser("verify-locks")
    sp.add_argument("--runner-config", required=True)
    sp.set_defaults(func=cmd_verify_locks)

    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
