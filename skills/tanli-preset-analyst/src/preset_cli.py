#!/usr/bin/env python3
"""tanli-preset-analyst unified CLI (pure stdlib, offline by default, stdout is one JSON object).

Never prints non-JSON text to stdout. Diagnostics/tracebacks go to stderr only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

_SRC_DIR = str(Path(__file__).resolve().parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from canonical import canonical_dumps, new_id, utc_now_iso, with_self_hash  # noqa: E402
from connectors_impl import (  # noqa: E402
    ConnectorError, LOCAL_ADAPTER_IDS, REMOTE_CONNECTOR_IDS, RemoteConnector,
    all_connector_configs, load_connector_config, write_source_snapshot_bundle,
)
from contracts import ContractError, SKILL_ROOT, assert_valid, load_manifest, load_recipe, load_schema  # noqa: E402
from decisions import append_decision, compute_plan_hash, evaluate_gate_approvals, load_and_verify_chain  # noqa: E402
from fingerprint import hash_input_path  # noqa: E402
from http_transport import redact_url  # noqa: E402
from plan_builder import build_run_plan  # noqa: E402
from preflight import run_preflight  # noqa: E402


def _emit(obj: Dict[str, Any]) -> None:
    text = json.dumps(obj, ensure_ascii=False, allow_nan=False)
    sys.stdout.write(text + "\n")


def _err(code: str, message: str, details: Any = None) -> Dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message, "details": details or {}}}


def _parse_json_arg(val: str) -> Any:
    p = Path(val)
    if p.is_file() and not val.lstrip().startswith(("{", "[")):
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads(val)


def _positive_seconds(val: str) -> int:
    try:
        iv = int(val)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer number of seconds")
    if iv <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer number of seconds")
    return iv


def _default_ledger_for_plan(plan_path: str) -> str:
    return str(Path(plan_path).resolve().parent / "decisions.jsonl")


def _load_plan_file(path: str) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _cmd_catalog(args: argparse.Namespace) -> int:
    from contracts import load_catalog
    cat = load_catalog()
    presets = cat.get("presets", [])
    impl = sorted(p["id"] for p in presets if p.get("status") == "implemented" and p.get("kind", "atomic") == "atomic")
    plan = sorted(p["id"] for p in presets if p.get("status") == "planned" and p.get("kind", "atomic") == "atomic")
    out = {
        "ok": True,
        "skill_name": "tanli-preset-analyst",
        "version": "0.1.0",
        "counts": {"implemented": len(impl), "planned": len(plan), "total_atomic": len(presets), "recipes": len(cat.get("recipes", []))},
        "implemented_ids": impl,
        "planned_ids": plan,
        "presets": presets,
        "recipes": cat.get("recipes", []),
        "connectors": cat.get("connectors", []),
        "local_adapters": cat.get("local_adapters", []),
    }
    _emit(out)
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    m = load_manifest(args.preset)
    out = dict(m)
    out["ok"] = True
    _emit(out)
    return 0


def _cmd_preflight(args: argparse.Namespace) -> int:
    preset_id = args.preset
    inputs: Dict[str, str] = {}
    params: Dict[str, Any] = {}
    meta_files = []
    if args.request:
        req = _parse_json_arg(args.request)
        preset_id = preset_id or req.get("preset_id")
        inputs.update(req.get("inputs") or {})
        params.update(req.get("parameters") or {})
        meta_files = list(req.get("metadata_files") or [])
    if args.inputs:
        inputs.update(_parse_json_arg(args.inputs))
    if args.params:
        params.update(_parse_json_arg(args.params))
    if not preset_id:
        _emit(_err("PRESET_REQUIRED", "preflight requires --preset or preset_id in --request"))
        return 2
    rep = run_preflight(preset_id, inputs, params, meta_files)
    _emit(rep)
    if rep["preset_status"] == "planned":
        return 0
    return 0 if rep["ok"] else 2


def _cmd_plan(args: argparse.Namespace) -> int:
    req = _parse_json_arg(args.request)
    plan = build_run_plan(req, work_dir=args.work_dir, runner_config_path=args.runner_config)
    pdir = Path(args.work_dir) / "plans" / plan["plan_id"]
    ppath = str(pdir / "run-plan.json")
    ledger = str(pdir / "decisions.jsonl")
    _emit({
        "ok": True, "plan_id": plan["plan_id"], "run_id": plan["run_id"],
        "plan_sha256": plan["plan_sha256"], "plan_path": ppath,
        "human_gates_required": plan["human_gates_required"],
        "default_ledger": ledger,
        "environment_locks_keys": sorted(plan["environment_locks"].keys()),
    })
    return 0


def _cmd_approve(args: argparse.Namespace) -> int:
    plan = _load_plan_file(args.plan)
    actual_sha = compute_plan_hash(plan)
    if actual_sha != plan.get("plan_sha256"):
        _emit(_err("PLAN_SELF_HASH_INVALID", "plan_sha256 mismatch on disk; refusing to approve modified plan"))
        return 3
    ledger = args.ledger or _default_ledger_for_plan(args.plan)
    dec: Dict[str, Any] = {
        "gate": args.gate,
        "run_id": plan["run_id"],
        "plan_id": plan["plan_id"],
        "plan_sha256": plan["plan_sha256"],
        "actor_type": args.actor_type,
        "choice": args.choice,
        "selected_option_id": args.option_id,
        "rationale_zh": args.rationale or "审批 %s" % args.gate,
    }
    if args.decision_item_id:
        dec["decision_item_id"] = args.decision_item_id
    rec = append_decision(ledger, dec)
    assert_valid(rec, load_schema("human-decision-v1"), "human-decision-v1")
    _emit({"ok": True, "decision_id": rec["decision_id"], "record_sha256": rec["record_sha256"], "ledger": ledger, "gate": args.gate})
    return 0


def _verify_plan_ready_for_run(plan: Dict[str, Any], ledger_path: str) -> Dict[str, Any]:
    if compute_plan_hash(plan) != plan.get("plan_sha256"):
        return _err("PLAN_SELF_HASH_INVALID", "plan content modified after creation")
    cur_inputs: Dict[str, str] = {}
    for port, p in plan["inputs"].items():
        try:
            cur_inputs[port] = hash_input_path(p)
        except FileNotFoundError:
            cur_inputs[port] = "missing:%s" % p
    for k in plan.get("input_hashes", {}):
        if k.startswith("metadata_extra:") and k not in cur_inputs:
            cur_inputs[k] = plan["input_hashes"][k]
    if cur_inputs != plan.get("input_hashes"):
        return _err("INPUT_CONTENT_CHANGED", "input file content hashes changed since plan creation (TOCTOU guard)",
                    {"expected": plan.get("input_hashes"), "current": cur_inputs})

    from plan_builder import compute_environment_lock_bindings
    cur_env = compute_environment_lock_bindings()
    # Compare on subset of lock keys known at plan time (runner config path may be custom)
    for k, v in plan.get("environment_locks", {}).items():
        if cur_env.get(k) != v:
            return _err("ENV_LOCK_CHANGED", "environment lock file %s changed since plan approval; re-plan and re-approve" % k)

    records, chain_ok, chain_err = load_and_verify_chain(ledger_path)
    if not chain_ok:
        return _err("DECISION_LEDGER_TAMPERED", chain_err)
    gates = plan.get("human_gates_required") or []
    if gates:
        ev = evaluate_gate_approvals(records, plan["plan_sha256"], gates, run_id=plan["run_id"])
        if not ev["ok"]:
            return _err("HUMAN_APPROVAL_REQUIRED_OR_INVALID",
                        "run blocked by human gate policy: missing=%s unapproved=%s" % (ev["missing_gates"], ev["unapproved_gates"]),
                        {"ledger": ledger_path, "evaluation": ev})
    return {"ok": True, "approvals_checked": len(gates), "ledger_records": len(records)}


def _cmd_run(args: argparse.Namespace) -> int:
    preset_id_arg = args.preset
    if preset_id_arg:
        m = load_manifest(preset_id_arg)
        if m["status"] == "planned":
            _emit(_err("PRESET_NOT_IMPLEMENTED", "preset %s status is planned; execution refuses to fabricate outputs" % preset_id_arg,
                       {"preset_id": preset_id_arg, "status": "planned"}))
            return 2
    if not args.plan:
        if preset_id_arg:
            _emit(_err("APPROVED_PLAN_REQUIRED", "implemented preset execution requires --plan (approved RunPlan)"))
            return 2
        _emit(_err("PLAN_OR_PRESET_REQUIRED", "run requires --plan or --preset"))
        return 2

    plan = _load_plan_file(args.plan)
    m = load_manifest(plan["preset_id"])
    if m["status"] == "planned":
        _emit(_err("PRESET_NOT_IMPLEMENTED", "preset %s is planned" % plan["preset_id"]))
        return 2

    ledger = args.ledger or _default_ledger_for_plan(args.plan)
    check = _verify_plan_ready_for_run(plan, ledger)
    if not check["ok"]:
        _emit(check)
        return 4

    from runner_client import RunnerExecutionError, execute_plan_via_runner
    try:
        rr = execute_plan_via_runner(plan, args.plan, args.work_dir or str(Path(args.plan).resolve().parents[1]),
                                     runner_config_path=args.runner_config, timeout_s=args.timeout)
    except RunnerExecutionError as exc:
        _emit(_err(exc.code, str(exc), exc.details))
        return 5

    rdir = str(Path(args.work_dir or Path(args.plan).resolve().parents[1]) / "runs" / plan["run_id"])
    rr_clean = {k: v for k, v in rr.items() if not k.startswith("_")}
    if rr.get("status") != "succeeded" or rr.get("exit_code") != 0:
        ecode = (rr.get("error") or {}).get("code", "RUNNER_EXECUTION_FAILED")
        _emit(_err(ecode, (rr.get("error") or {}).get("message", "preset run failed"), {"run_result_path": str(Path(rdir) / "run-result.json"), "run_result": rr_clean}))
        return 5
    _emit({"ok": True, "run_id": plan["run_id"], "plan_sha256": plan["plan_sha256"], "status": "succeeded",
           "run_result_path": str(Path(rdir) / "run-result.json"), "result_dir": rdir, "run_result": rr_clean})
    return 0


def _cmd_bundle(args: argparse.Namespace) -> int:
    from bundles import create_portable_bundle
    plan = _load_plan_file(args.plan)
    res = create_portable_bundle(plan, args.plan, args.out, make_zip=not args.no_zip)
    _emit({"ok": True, **res})
    return 0


def _cmd_run_bundle(args: argparse.Namespace) -> int:
    from runner_client import execute_bundle_in_isolated_dir
    rr = execute_bundle_in_isolated_dir(args.bundle, args.isolated_dir, runner_config_path=args.runner_config, timeout_s=args.timeout)
    rr_clean = {k: v for k, v in rr.items() if not k.startswith("_")}
    _emit({"ok": rr.get("status") == "succeeded" and rr.get("exit_code") == 0, "run_result": rr_clean,
           "run_result_dir": str(Path(args.isolated_dir).resolve() / "run_output")})
    return 0 if rr.get("status") == "succeeded" else 5


def _cmd_import_results(args: argparse.Namespace) -> int:
    from result_importer import ImportRejection, import_results
    try:
        res = import_results(args.plan, args.result_dir, store_dir=args.store_dir, destination_dir=args.destination)
    except ImportRejection as exc:
        _emit(_err(exc.code, str(exc), exc.details))
        return 3
    _emit(res)
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    from review import review_run_result, write_review_report
    plan = _load_plan_file(args.plan)
    rr = json.loads(Path(args.run_result).read_text(encoding="utf-8"))
    rdir = args.result_dir or str(Path(args.run_result).resolve().parent)
    rep = review_run_result(plan, rr, rdir)
    paths = write_review_report(args.out_dir, rep)
    _emit({"ok": True, "outcome": rep["outcome"], "review_id": rep["review_id"], "summary_zh": rep["summary_zh"], **paths})
    return 0


def _cmd_export_evidence(args: argparse.Namespace) -> int:
    from evidence import EvidenceExportError, export_evidence
    plan = _load_plan_file(args.plan)
    rr = json.loads(Path(args.run_result).read_text(encoding="utf-8"))
    rep = json.loads(Path(args.review).read_text(encoding="utf-8"))
    rdir = args.result_dir or str(Path(args.run_result).resolve().parent)
    try:
        paths = export_evidence(plan, rr, rep, args.out_dir, result_dir=rdir)
    except EvidenceExportError as exc:
        _emit(_err(exc.code, str(exc)))
        return 3
    _emit({"ok": True, **paths})
    return 0


def _cmd_connectors(args: argparse.Namespace) -> int:
    sub = args.connector_cmd
    if sub == "list":
        _emit({"ok": True, "connectors": all_connector_configs()})
        return 0
    cid = args.connector
    cfg = load_connector_config(cid)
    query = _parse_json_arg(args.query) if getattr(args, "query", None) else {}
    if sub == "inspect":
        _emit({"ok": True, "config": cfg})
        return 0
    if sub == "preflight":
        if cfg["kind"] == "remote_rest":
            rc = RemoteConnector(cid, transport=None)
            qn = rc.normalize_query(query)
            preview = {k: v for k, v in qn.items() if k != "headers"}
            if "params" in preview and preview["params"]:
                preview["redacted_url"] = redact_url(__import__("urllib.parse", fromlist=["urlencode"]).urlunsplit(
                    ("https", __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(qn["url"]).netloc,
                     __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(qn["url"]).path, "", ""))
                    + "?" + __import__("urllib.parse", fromlist=["urlencode"]).urlencode(preview["params"]))
            else:
                preview["redacted_url"] = redact_url(qn["url"])
            _emit({"ok": True, "connector_id": cid, "offline": True, "executed": False, "normalized_request": preview})
            return 0
        _emit({"ok": True, "connector_id": cid, "kind": cfg["kind"], "offline": True, "executed": False})
        return 0
    if sub == "fetch":
        out_dir = args.out_dir or str(Path.cwd() / ("connector_out_" + cid.replace(".", "_")))
        try:
            if cid == "source.local_dropzone":
                from local_sources import run_local_dropzone
                res = run_local_dropzone(query)
                Path(out_dir).mkdir(parents=True, exist_ok=True)
                p = Path(out_dir) / "dataset-manifest.json"
                p.write_text(json.dumps(res["manifest"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                _emit({"ok": True, "adapter_result": res, "manifest_path": str(p)})
                return 0
            if cid == "source.manual_manifest_import":
                from local_sources import run_manual_manifest_import
                res = run_manual_manifest_import(query)
                Path(out_dir).mkdir(parents=True, exist_ok=True)
                p = Path(out_dir) / "manual-manifest-import.json"
                p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                _emit({"ok": True, "adapter_result": res, "result_path": str(p)})
                return 0
            if not args.online:
                _emit(_err("ONLINE_FLAG_REQUIRED_FOR_NETWORK_FETCH",
                           "connectors fetch is offline by default; pass --online explicitly to permit public read-only HTTPS requests"))
                return 2
            rc = RemoteConnector(cid, transport=None)
            fetched = rc.fetch_snapshot(query, max_pages=args.max_pages, max_items=args.max_items, online=True)
            paths = write_source_snapshot_bundle(out_dir, fetched)
            _emit({"ok": True, "snapshot": fetched["snapshot"], "paths": paths, "pagination_debug": fetched["pagination_debug"]})
            return 0
        except ConnectorError as exc:
            _emit(_err(exc.code, str(exc), exc.details))
            return 3
        except Exception as exc:
            _emit(_err("LOCAL_ADAPTER_ERROR", str(exc)[:400], {"type": type(exc).__name__}))
            return 3
    _emit(_err("UNKNOWN_CONNECTOR_SUBCOMMAND", str(sub)))
    return 2


def _cmd_isa_inspect(args: argparse.Namespace) -> int:
    from isa_tab import parse_isa_tab_dir
    _emit({"ok": True, "graph": parse_isa_tab_dir(args.dir)})
    return 0


def _cmd_policy_check(args: argparse.Namespace) -> int:
    from policy import evaluate_policy
    ctx = _parse_json_arg(args.context) if args.context else {}
    _emit({"ok": True, "policy": evaluate_policy(args.action, ctx)})
    return 0


def _cmd_evolve(args: argparse.Namespace) -> int:
    import evolve as ev
    sub = args.evolve_cmd
    store = args.store_dir
    if sub == "check-diff":
        diff_text = Path(args.diff).read_text(encoding="utf-8")
        files = ev.parse_unified_diff(diff_text)
        z = ev.check_forbidden_zones([f["path"] for f in files], diff_text)
        _emit({"ok": True, **z})
        return 0
    if sub == "replay":
        diff_text = Path(args.diff).read_text(encoding="utf-8")
        rec = ev.run_candidate_replay(args.base_tree, diff_text, args.candidate_id, args.benchmark_dir, args.work_root)
        # Persist into store candidates dir so later subcommands in fresh processes find everything
        cstore = Path(store) / "candidates" / rec["candidate_id"]
        if cstore.exists():
            import shutil as _sh
            _sh.rmtree(str(cstore))
        cstore.parent.mkdir(parents=True, exist_ok=True)
        import shutil as _sh
        ptd = rec.get("patched_tree_dir")
        if ptd and Path(ptd).is_dir():
            _sh.copytree(ptd, str(cstore / "tree_snapshot"))
        schema_keys = load_schema("evolution-candidate-v1")["properties"].keys()
        crec = {k: v for k, v in rec.items() if k in schema_keys}
        ev.atomic_write_json(cstore / "candidate-record.json", crec)
        internal = {
            "patched_tree_dir": str(cstore / "tree_snapshot") if (cstore / "tree_snapshot").is_dir() else (ptd or ""),
            "replay_executed": rec.get("replay_executed", False),
        }
        if "forbidden_reasons" in rec:
            internal["forbidden_reasons"] = rec["forbidden_reasons"]
        ev.atomic_write_json(cstore / "candidate-internal.json", internal)
        _emit(rec)
        return 0
    if sub == "bootstrap-stable":
        m = ev.bootstrap_stable_version(store, args.base_tree, args.semver)
        _emit({"ok": True, "version_id": m["version_id"], "semver": m["semver"]})
        return 0
    if sub == "approve":
        rec = ev.record_evolution_approval(store, args.gate, args.plan_sha256, args.option_id,
                                           args.candidate_key, actor_type=args.actor_type,
                                           item_id=args.item_id, rationale_zh=args.rationale or "人工审批演化步骤")
        _emit({"ok": True, "decision_id": rec["decision_id"], "record_sha256": rec["record_sha256"]})
        return 0
    if sub in ("promote-canary", "promote-stable"):
        cdir = Path(store) / "candidates" / args.candidate_id
        rec = json.loads((cdir / "candidate-record.json").read_text(encoding="utf-8"))
        internal = json.loads((cdir / "candidate-internal.json").read_text(encoding="utf-8"))
        rec["patched_tree_dir"] = internal.get("patched_tree_dir", "")
        if sub == "promote-canary":
            res = ev.promote_to_canary(store, rec)
        else:
            res = ev.promote_canary_to_stable(store, rec)
        _emit(res)
        return 0
    if sub == "rollback-plan-hash":
        h = ev.compute_rollback_plan_sha256(store, args.to_version)
        _emit({"ok": True, "rollback_plan_sha256": h})
        return 0
    if sub == "rollback":
        res = ev.rollback_stable(store, target_version_id=args.to_version, run_store_dir=args.run_store_dir, reason_zh=args.reason or "用户审批回滚")
        _emit(res)
        return 0
    if sub == "resolve-version":
        p = ev.resolve_active_version_dir(store, args.channel)
        _emit({"ok": True, "version_dir": str(p)})
        return 0
    _emit(_err("UNKNOWN_EVOLVE_SUBCOMMAND", str(sub)))
    return 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="preset_cli.py", description="tanli-preset-analyst CLI (stdout JSON only)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("catalog")
    sp.set_defaults(func=_cmd_catalog)

    sp = sub.add_parser("inspect")
    sp.add_argument("--preset", required=True)
    sp.set_defaults(func=_cmd_inspect)

    sp = sub.add_parser("preflight")
    sp.add_argument("--preset")
    sp.add_argument("--request")
    sp.add_argument("--inputs")
    sp.add_argument("--params")
    sp.set_defaults(func=_cmd_preflight)

    sp = sub.add_parser("plan")
    sp.add_argument("--request", required=True)
    sp.add_argument("--work-dir", required=True)
    sp.add_argument("--runner-config")
    sp.set_defaults(func=_cmd_plan)

    sp = sub.add_parser("approve")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--gate", required=True)
    sp.add_argument("--option-id", required=True)
    sp.add_argument("--choice", default="approve")
    sp.add_argument("--actor-type", default="human_user")
    sp.add_argument("--decision-item-id")
    sp.add_argument("--rationale")
    sp.add_argument("--ledger")
    sp.set_defaults(func=_cmd_approve)

    sp = sub.add_parser("run")
    sp.add_argument("--plan")
    sp.add_argument("--preset")
    sp.add_argument("--work-dir")
    sp.add_argument("--runner-config")
    sp.add_argument("--ledger")
    sp.add_argument("--timeout", type=_positive_seconds, default=3600)
    sp.set_defaults(func=_cmd_run)

    sp = sub.add_parser("bundle")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--out", required=True)
    sp.add_argument("--no-zip", action="store_true")
    sp.set_defaults(func=_cmd_bundle)

    sp = sub.add_parser("run-bundle")
    sp.add_argument("--bundle", required=True)
    sp.add_argument("--isolated-dir", required=True)
    sp.add_argument("--runner-config")
    sp.add_argument("--timeout", type=_positive_seconds, default=7200)
    sp.set_defaults(func=_cmd_run_bundle)

    sp = sub.add_parser("import-results")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--result-dir", required=True)
    sp.add_argument("--store-dir")
    sp.add_argument("--destination")
    sp.set_defaults(func=_cmd_import_results)

    sp = sub.add_parser("review")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--run-result", required=True)
    sp.add_argument("--result-dir")
    sp.add_argument("--out-dir", required=True)
    sp.set_defaults(func=_cmd_review)

    sp = sub.add_parser("export-evidence")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--run-result", required=True)
    sp.add_argument("--review", required=True)
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--result-dir")
    sp.set_defaults(func=_cmd_export_evidence)

    sp = sub.add_parser("connectors")
    csub = sp.add_subparsers(dest="connector_cmd", required=True)
    cp = csub.add_parser("list")
    cp.set_defaults(func=_cmd_connectors)
    for name in ("inspect", "preflight", "fetch"):
        cp = csub.add_parser(name)
        cp.add_argument("--connector", required=True)
        if name in ("preflight", "fetch"):
            cp.add_argument("--query", default="{}")
        if name == "fetch":
            cp.add_argument("--online", action="store_true")
            cp.add_argument("--out-dir")
            cp.add_argument("--max-pages", type=int, default=10)
            cp.add_argument("--max-items", type=int)
        cp.set_defaults(func=_cmd_connectors)

    sp = sub.add_parser("isa-inspect")
    sp.add_argument("--dir", required=True)
    sp.set_defaults(func=_cmd_isa_inspect)

    sp = sub.add_parser("policy-check")
    sp.add_argument("--action", required=True)
    sp.add_argument("--context")
    sp.set_defaults(func=_cmd_policy_check)

    sp = sub.add_parser("evolve")
    esub = sp.add_subparsers(dest="evolve_cmd", required=True)

    ep = esub.add_parser("check-diff")
    ep.add_argument("--diff", required=True)
    ep.add_argument("--base-tree", required=True)
    ep.add_argument("--store-dir", default="")
    ep.set_defaults(func=_cmd_evolve)

    ep = esub.add_parser("replay")
    ep.add_argument("--diff", required=True)
    ep.add_argument("--candidate-id", required=True)
    ep.add_argument("--base-tree", required=True)
    ep.add_argument("--benchmark-dir", required=True)
    ep.add_argument("--work-root", required=True)
    ep.add_argument("--store-dir", required=True)
    ep.set_defaults(func=_cmd_evolve)

    ep = esub.add_parser("bootstrap-stable")
    ep.add_argument("--store-dir", required=True)
    ep.add_argument("--base-tree", required=True)
    ep.add_argument("--semver", default="0.1.0")
    ep.set_defaults(func=_cmd_evolve)

    ep = esub.add_parser("approve")
    ep.add_argument("--store-dir", required=True)
    ep.add_argument("--gate", required=True)
    ep.add_argument("--plan-sha256", required=True)
    ep.add_argument("--option-id", required=True)
    ep.add_argument("--candidate-key", required=True)
    ep.add_argument("--actor-type", default="human_user")
    ep.add_argument("--item-id")
    ep.add_argument("--rationale")
    ep.set_defaults(func=_cmd_evolve)

    for name in ("promote-canary", "promote-stable"):
        ep = esub.add_parser(name)
        ep.add_argument("--store-dir", required=True)
        ep.add_argument("--candidate-id", required=True)
        ep.set_defaults(func=_cmd_evolve)

    ep = esub.add_parser("rollback-plan-hash")
    ep.add_argument("--store-dir", required=True)
    ep.add_argument("--to-version", required=True)
    ep.set_defaults(func=_cmd_evolve)

    ep = esub.add_parser("rollback")
    ep.add_argument("--store-dir", required=True)
    ep.add_argument("--to-version", required=True)
    ep.add_argument("--run-store-dir")
    ep.add_argument("--reason")
    ep.set_defaults(func=_cmd_evolve)

    ep = esub.add_parser("resolve-version")
    ep.add_argument("--store-dir", required=True)
    ep.add_argument("--channel", default="stable")
    ep.set_defaults(func=_cmd_evolve)

    return p


def main(argv: Any = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ContractError as exc:
        _emit(_err(exc.code, exc.message, exc.details))
        return 2
    except Exception as exc:
        import traceback
        sys.stderr.write(traceback.format_exc() + "\n")
        _emit(_err(getattr(exc, "code", type(exc).__name__), str(exc)[:500]))
        return 1


if __name__ == "__main__":
    sys.exit(main())
