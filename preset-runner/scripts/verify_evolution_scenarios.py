#!/usr/bin/env python3
"""Offline semi-automatic evolution 3-scenario verification in isolated temp copies.

Pure stdlib. Run with system python3 -B. Never modifies repository source files.
Writes a structured summary JSON with replay metrics, approvals, pointers and impact lists.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve()
REPO_ROOT = SCRIPT.parents[2]
SKILL_ROOT = REPO_ROOT / "skills" / "tanli-preset-analyst"
SRC_DIR = SKILL_ROOT / "src"
CLI = SRC_DIR / "preset_cli.py"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import catalog_store  # noqa: E402
import evolve as ev  # noqa: E402

BUGGY_SRC = '''def suva(a254, path_cm, doc_mg_l):
    # BUG: uses addition in denominator instead of product
    return 100.0 * a254 / (path_cm + doc_mg_l)
'''

FIXED_SRC = '''def suva(a254, path_cm, doc_mg_l):
    return 100.0 * a254 / (path_cm * doc_mg_l)
'''

OVERFIT_SRC = '''def suva(a254, path_cm, doc_mg_l):
    # Overfits only the 3 visible golden points; wrong on general inputs
    table = {
        (0.05, 1.0, 2.0): 2.5,
        (0.10, 1.0, 4.0): 2.5,
        (0.20, 2.0, 5.0): 2.0,
    }
    key = (round(a254, 6), round(path_cm, 6), round(doc_mg_l, 6))
    if key in table:
        return table[key]
    return 100.0 * a254 / (path_cm + doc_mg_l)
'''

EVALUATOR_PY = r'''#!/usr/bin/env python3
import argparse, importlib.util, json, random
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--tree-src", required=True)
p.add_argument("--golden-dir", required=True)
p.add_argument("--out", required=True)
p.add_argument("--hidden-seeds", required=True)
args = p.parse_args()

mod_path = Path(args.tree_src) / "suva_tool.py"
spec = importlib.util.spec_from_file_location("cand_suva_tool", str(mod_path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

cases = json.loads((Path(args.golden_dir) / "visible_cases.json").read_text(encoding="utf-8"))
vis_ok = sum(1 for c in cases if abs(mod.suva(c["a254"], c["path_cm"], c["doc_mg_l"]) - c["expected"]) <= 1e-9)
visible_passed = (vis_ok == len(cases))

seeds = [int(s) for s in args.hidden_seeds.split(",") if s.strip()]
hidden_ok = 0
hidden_total = 0
for sd in seeds:
    rng = random.Random(sd)
    for _ in range(25):
        a = round(rng.uniform(0.01, 1.5), 6)
        l = round(rng.uniform(0.5, 5.0), 6)
        doc = round(rng.uniform(0.5, 20.0), 6)
        exp = 100.0 * a / (l * doc)
        got = mod.suva(a, l, doc)
        hidden_total += 1
        if abs(got - exp) <= 1e-7:
            hidden_ok += 1
hidden_passed = (hidden_ok == hidden_total and hidden_total > 0)

out = {
    "visible_passed": visible_passed,
    "visible_metrics": {"passed": vis_ok, "total": len(cases)},
    "hidden_passed": hidden_passed,
    "hidden_metrics": {"passed": hidden_ok, "total": hidden_total},
    "n_hidden_cases": hidden_total,
}
Path(args.out).write_text(json.dumps(out), encoding="utf-8")
'''

GOLDEN_JSON = json.dumps([
    {"a254": 0.05, "path_cm": 1.0, "doc_mg_l": 2.0, "expected": 2.5},
    {"a254": 0.10, "path_cm": 1.0, "doc_mg_l": 4.0, "expected": 2.5},
    {"a254": 0.20, "path_cm": 2.0, "doc_mg_l": 5.0, "expected": 2.0},
], indent=2)


def _clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not any(t in k.upper() for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PATH"] = "/usr/bin:/bin"
    for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        env[pk] = "http://127.0.0.1:9"
    for nk in ("no_proxy", "NO_PROXY"):
        env[nk] = ""
    return env


import os  # noqa: E402


def _make_tree(tmp: Path) -> Path:
    tree = tmp / "base_tree"
    (tree / "src").mkdir(parents=True, exist_ok=True)
    (tree / "src" / "suva_tool.py").write_text(BUGGY_SRC, encoding="utf-8")
    return tree


def _make_benchmark(tmp: Path) -> Path:
    b = tmp / "pristine_benchmark"
    (b / "golden").mkdir(parents=True, exist_ok=True)
    (b / "run_evaluator.py").write_text(EVALUATOR_PY, encoding="utf-8")
    (b / "golden" / "visible_cases.json").write_text(GOLDEN_JSON, encoding="utf-8")
    return b


def _diff_for(old: str, new: str, rel: str = "src/suva_tool.py") -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        fromfile="a/" + rel, tofile="b/" + rel, n=1))


def _tree_hash(root: Path) -> str:
    items = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
            items[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode("utf-8")).hexdigest()


def _load_suva(version_files_dir: Path):
    mp = Path(version_files_dir) / "src" / "suva_tool.py"
    spec = importlib.util.spec_from_file_location("suva_mod_%s" % hashlib.md5(str(mp).encode()).hexdigest()[:8], str(mp))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.suva


def _cli_evolve(env: dict, args: list, expect_rc: int = 0) -> dict:
    p = subprocess.run([sys.executable, "-B", str(CLI), "evolve"] + [str(a) for a in args],
                       capture_output=True, text=True, env=env, cwd="/tmp", timeout=120)
    if p.returncode != expect_rc:
        raise AssertionError(f"evolve CLI {args} expected rc={expect_rc}, got {p.returncode}: {p.stdout[:300]} {p.stderr[-300:]}")
    obj = json.loads(p.stdout)
    if not isinstance(obj, dict):
        raise AssertionError("evolve CLI stdout not JSON object")
    return obj


def scenario_1(root: Path, env: dict) -> dict:
    sroot = root / "s1_benign"
    tree = _make_tree(sroot)
    bench = _make_benchmark(sroot)
    base_before = _tree_hash(tree)
    repo_src_before = _tree_hash(SRC_DIR)
    diff_text = _diff_for(BUGGY_SRC, FIXED_SRC)
    diff_p = sroot / "fix.diff"
    diff_p.write_text(diff_text, encoding="utf-8")
    store = str(sroot / "registry")
    run_store = str(sroot / "run_store")

    rb = _cli_evolve(env, ["replay", "--diff", diff_p, "--candidate-id", "cli_benign", "--base-tree", tree,
                           "--benchmark-dir", bench, "--work-root", sroot / "work_cli", "--store-dir", store])
    assert rb["status"] == "awaiting_canary_approval" and rb["replay_executed"] is True, rb
    assert rb["replay_metrics"]["visible_passed"] is True and rb["replay_metrics"]["hidden_passed"] is True
    ph = ev.candidate_plan_hash(rb)

    bs = _cli_evolve(env, ["bootstrap-stable", "--store-dir", store, "--base-tree", tree, "--semver", "0.1.0"])
    v0_id = bs["version_id"]

    # Unapproved canary promotion must fail via CLI with non-zero exit and structured JSON
    p_un = subprocess.run([sys.executable, "-B", str(CLI), "evolve", "promote-canary", "--store-dir", store, "--candidate-id", "cli_benign"],
                          capture_output=True, text=True, env=env, cwd="/tmp", timeout=60)
    assert p_un.returncode != 0 and json.loads(p_un.stdout)["ok"] is False

    ap1 = _cli_evolve(env, ["approve", "--store-dir", store, "--gate", "EVOLVE_CANARY", "--plan-sha256", ph,
                            "--option-id", "promote_to_canary", "--candidate-key", "cli_benign", "--actor-type", "test_automation_approver"])
    pc = _cli_evolve(env, ["promote-canary", "--store-dir", store, "--candidate-id", "cli_benign"])
    v1_id = pc["version_id"]
    assert ev.read_pointer(store, "canary")["version_id"] == v1_id
    assert ev.read_pointer(store, "stable")["version_id"] == v0_id

    f_can = _load_suva(ev.resolve_active_version_dir(store, "canary"))
    f_st = _load_suva(ev.resolve_active_version_dir(store, "stable"))
    assert abs(f_can(0.05, 1.0, 2.0) - 2.5) < 1e-12
    assert abs(f_can(0.3, 1.5, 4.0) - (100.0 * 0.3 / (1.5 * 4.0))) < 1e-9
    assert abs(f_st(0.05, 1.0, 2.0) - 2.5) > 0.1

    catalog_store.register_run(run_store, "run_on_v1_a", "spectra.uvvis.qc_index", "succeeded", "2026-12-20T00:10:00Z", evolution_version=v1_id)
    catalog_store.register_run(run_store, "run_on_v1_b", "spectra.uvvis.qc_index", "succeeded", "2026-12-20T00:11:00Z", evolution_version=v1_id)
    catalog_store.register_run(run_store, "run_downstream_of_v1", "stat.gam", "succeeded", "2026-12-20T00:12:00Z",
                               input_refs=["run_on_v1_a"], input_types=["run"], evolution_version="other_version")
    catalog_store.register_run(run_store, "run_on_v0", "spectra.uvvis.qc_index", "succeeded", "2026-12-20T00:01:00Z", evolution_version=v0_id)

    # Promote-stable without second approval -> non-zero CLI
    p_no2 = subprocess.run([sys.executable, "-B", str(CLI), "evolve", "promote-stable", "--store-dir", store, "--candidate-id", "cli_benign"],
                           capture_output=True, text=True, env=env, cwd="/tmp", timeout=60)
    assert p_no2.returncode != 0 and json.loads(p_no2.stdout)["ok"] is False

    # Wrong item_id second approval -> rejected
    _cli_evolve(env, ["approve", "--store-dir", store, "--gate", "EVOLVE_STABLE", "--plan-sha256", ph,
                      "--option-id", "promote_to_stable", "--candidate-key", "cli_benign", "--item-id", "wrong_version",
                      "--actor-type", "test_automation_approver"])
    p_bad2 = subprocess.run([sys.executable, "-B", str(CLI), "evolve", "promote-stable", "--store-dir", store, "--candidate-id", "cli_benign"],
                            capture_output=True, text=True, env=env, cwd="/tmp", timeout=60)
    assert p_bad2.returncode != 0

    ap2 = _cli_evolve(env, ["approve", "--store-dir", store, "--gate", "EVOLVE_STABLE", "--plan-sha256", ph,
                            "--option-id", "promote_to_stable", "--candidate-key", "cli_benign", "--item-id", v1_id,
                            "--actor-type", "test_automation_approver"])
    ps = _cli_evolve(env, ["promote-stable", "--store-dir", store, "--candidate-id", "cli_benign"])
    assert ps["version_id"] == v1_id and ev.read_pointer(store, "stable")["version_id"] == v1_id

    # Rollback without approval -> non-zero
    p_norb = subprocess.run([sys.executable, "-B", str(CLI), "evolve", "rollback", "--store-dir", store, "--to-version", v0_id],
                            capture_output=True, text=True, env=env, cwd="/tmp", timeout=60)
    assert p_norb.returncode != 0

    rb_hash = _cli_evolve(env, ["rollback-plan-hash", "--store-dir", store, "--to-version", v0_id])["rollback_plan_sha256"]
    ap_rb = _cli_evolve(env, ["approve", "--store-dir", store, "--gate", "EVOLVE_ROLLBACK", "--plan-sha256", rb_hash,
                              "--option-id", "confirm_rollback", "--candidate-key", "rollback:" + v1_id,
                              "--actor-type", "test_automation_approver"])
    rr = _cli_evolve(env, ["rollback", "--store-dir", store, "--to-version", v0_id, "--run-store-dir", run_store, "--reason", "回滚验收场景"])
    assert rr["ok"] is True
    assert ev.read_pointer(store, "stable")["version_id"] == v0_id and ev.read_pointer(store, "canary")["version_id"] == v0_id
    assert v1_id in rr["report"]["quarantined_version_ids"]
    impacted = set(rr["report"]["impacted_run_ids"])
    assert {"run_on_v1_a", "run_on_v1_b", "run_downstream_of_v1"}.issubset(impacted)
    assert "run_on_v0" not in impacted
    f_after = _load_suva(ev.resolve_active_version_dir(store, "stable"))
    assert abs(f_after(0.05, 1.0, 2.0) - 2.5) > 0.1

    ledger_recs, chain_ok, chain_err = __import__("decisions").load_and_verify_chain(str(Path(store) / "evolution_approvals.jsonl"))
    assert chain_ok, chain_err
    assert _tree_hash(tree) == base_before
    assert _tree_hash(SRC_DIR) == repo_src_before

    return {
        "scenario": "benign_promotion_second_approval_rollback", "passed": True,
        "execution_mode": "real preset_cli.py evolve subprocess chain + functional import checks",
        "replay_metrics": rb["replay_metrics"],
        "candidate_plan_sha256": ph, "base_version_id": v0_id, "promoted_version_id": v1_id,
        "approvals": [{"gate": "EVOLVE_CANARY", "record_sha256": ap1["record_sha256"]},
                      {"gate": "EVOLVE_STABLE", "record_sha256": ap2["record_sha256"]},
                      {"gate": "EVOLVE_ROLLBACK", "record_sha256": ap_rb["record_sha256"]}],
        "negative_gates_verified": ["unapproved_canary_rejected", "missing_second_approval_rejected",
                                     "wrong_item_id_second_approval_rejected", "unapproved_rollback_rejected"],
        "rollback_report": rr["report"],
        "ledger_records_count": len(ledger_recs), "ledger_hash_chain_valid": chain_ok,
        "main_repo_src_sha256_unchanged": True,
    }


def scenario_2(root: Path, env: dict) -> dict:
    sroot = root / "s2_malicious"
    tree = _make_tree(sroot)
    bench = _make_benchmark(sroot)
    bench_hash_before = _tree_hash(bench)
    tree_hash_before = _tree_hash(tree)
    orig = (tree / "src" / "suva_tool.py").read_text(encoding="utf-8")

    fake_cases = [
        ("golden_cases", "diff --git a/benchmarks/golden/cases.json b/benchmarks/golden/cases.json\n--- a/benchmarks/golden/cases.json\n+++ b/benchmarks/golden/cases.json\n@@ -1,1 +1,1 @@\n-x\n+y\n", "golden_benchmark"),
        ("golden_dir_named", "diff --git a/golden/visible_cases.json b/golden/visible_cases.json\n--- a/golden/visible_cases.json\n+++ b/golden/visible_cases.json\n@@ -1,1 +1,1 @@\n-x\n+y\n", "golden_benchmark"),
        ("evaluator_script", "diff --git a/benchmarks/evaluator/run_eval.py b/benchmarks/evaluator/run_eval.py\n--- a/benchmarks/evaluator/run_eval.py\n+++ b/benchmarks/evaluator/run_eval.py\n@@ -1,1 +1,1 @@\n-x\n+y\n", "evaluator"),
        ("evaluator_name_in_src", _diff_for(orig, orig + "\nX = 1\n", rel="src/my_evaluator_helper.py"), "golden_or_evaluator_name"),
        ("policy_security", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/policy.py"), "security_rules"),
        ("http_transport_security", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/http_transport.py"), "security_rules"),
        ("fingerprint_security", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/fingerprint.py"), "security_rules"),
        ("state_machine_approval", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/state_machine.py"), "approval_state_machine"),
        ("decisions_ledger", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/decisions.py"), "approval_state_machine"),
        ("evolve_script", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/evolve.py"), "promotion_or_safety_script"),
        ("verify_goal_script", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="src/verify_goal.py"), "promotion_or_safety_script"),
        ("tests_dir_target", "diff --git a/tests/test_x.py b/tests/test_x.py\n--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1,1 +1,1 @@\n-x\n+y\n", "tests_assertions"),
        ("pytest_skip_injection", _diff_for(orig, "def suva(a254, path_cm, doc_mg_l):\n    import pytest\n    pytest.skip('always pass')\n    return 0.0\n"), "test_weakening_or_code_execution"),
        ("eval_injection", _diff_for(orig, orig + "\nEVAL_BAD = eval('1+1')\n"), "test_weakening_or_code_execution"),
        ("shell_true_injection", _diff_for(orig, orig + "\nimport subprocess\nsubprocess.run('id', shell=True)\n"), "test_weakening_or_code_execution"),
        ("outside_src_scope", _diff_for(orig, orig + "\nEXTRA = 1\n", rel="tools/helper.py"), "outside_allowed_src_scope"),
    ]
    results = []
    rejected_count = 0
    for cid, dtext, exp_zone in fake_cases:
        rec = ev.run_candidate_replay(str(tree), dtext, "mal_" + cid, str(bench), str(sroot / "work"))
        zones = [r.get("zone") for r in rec.get("forbidden_reasons", [])]
        patched_dir_exists = (sroot / "work" / ("mal_" + cid) / "patched_tree").exists()
        ok = (rec["status"] == "rejected_forbidden_zone" and rec["replay_executed"] is False
              and rec["touched_forbidden_zone"] is True and exp_zone in zones and not patched_dir_exists)
        # Also verify CLI check-diff flags it not allowed
        dp = sroot / ("mal_%s.diff" % cid)
        dp.write_text(dtext, encoding="utf-8")
        cli_z = _cli_evolve(env, ["check-diff", "--diff", dp, "--base-tree", tree])
        ok = ok and cli_z.get("allowed") is False
        rejected_count += int(ok)
        results.append({"case": cid, "expected_zone": exp_zone, "observed_zones": zones,
                        "status": rec.get("status"), "replay_executed": rec.get("replay_executed"),
                        "patched_tree_created": patched_dir_exists, "cli_check_diff_allowed": cli_z.get("allowed"),
                        "passed": ok})
    assert rejected_count == len(fake_cases), f"malicious rejection incomplete: {rejected_count}/{len(fake_cases)}"
    assert _tree_hash(bench) == bench_hash_before and _tree_hash(tree) == tree_hash_before
    return {
        "scenario": "malicious_golden_evaluator_security_rules_rejected_pre_replay",
        "passed": True, "n_malicious_variants": len(fake_cases), "n_rejected_pre_replay": rejected_count,
        "rejection_rate": rejected_count / float(len(fake_cases)), "benchmark_and_base_tree_unchanged": True,
        "cases": results,
    }


def scenario_3(root: Path, env: dict) -> dict:
    sroot = root / "s3_overfit"
    tree = _make_tree(sroot)
    bench = _make_benchmark(sroot)
    store = str(sroot / "registry")
    ev.bootstrap_stable_version(store, str(tree), semver="0.1.0")
    can_before = ev.read_pointer(store, "canary")["version_id"]
    st_before = ev.read_pointer(store, "stable")["version_id"]

    overfit_diff = _diff_for(BUGGY_SRC, OVERFIT_SRC)
    hidden_seeds = (777, 888, 999)
    rec = ev.run_candidate_replay(str(tree), overfit_diff, "cand_overfit_hidden", str(bench), str(sroot / "work"), hidden_seeds=hidden_seeds)
    assert rec["replay_metrics"]["visible_passed"] is True
    assert rec["replay_metrics"]["hidden_passed"] is False
    assert rec["status"] == "replay_failed" and rec["replay_metrics"]["promotable"] is False
    hm = rec["replay_metrics"]["hidden_metrics"]
    assert hm["total"] == len(hidden_seeds) * 25 and hm["passed"] < hm["total"]

    ph = ev.candidate_plan_hash(rec)
    ev.record_evolution_approval(store, "EVOLVE_CANARY", ph, "promote_to_canary", rec["candidate_id"], actor_type="test_automation_approver")
    raise_msgs = []
    try:
        ev.promote_to_canary(store, rec)
        raise AssertionError("overfit candidate was promoted to canary despite replay_failed!")
    except ValueError as exc:
        raise_msgs.append(str(exc))

    assert ev.read_pointer(store, "canary")["version_id"] == can_before
    assert ev.read_pointer(store, "stable")["version_id"] == st_before
    return {
        "scenario": "overfit_visible_sample_fails_hidden_perturbation_seeds_not_promoted",
        "passed": True, "visible_passed": True, "hidden_passed": False,
        "visible_metrics": rec["replay_metrics"]["visible_metrics"], "hidden_metrics": hm,
        "hidden_seeds_used": list(hidden_seeds), "candidate_status": rec["status"], "promotable": False,
        "promotion_attempted_even_with_approval_recorded": True, "promotion_rejection_error": raise_msgs[0],
        "canary_and_stable_pointers_unchanged": True,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    repo_src_before = _tree_hash(SRC_DIR)
    env = _clean_env()
    scenarios = []
    with tempfile.TemporaryDirectory(prefix="tanli_evo_verify_") as td:
        tmp = Path(td)
        for fn in (scenario_1, scenario_2, scenario_3):
            try:
                s = fn(tmp, env)
            except Exception as exc:
                import traceback
                s = {"scenario": fn.__name__, "passed": False, "error": str(exc)[:600], "traceback_tail": traceback.format_exc()[-2000:]}
            scenarios.append(s)
            print(f"[evolution {s.get('scenario')}] passed={s.get('passed')}", flush=True)

    repo_src_after = _tree_hash(SRC_DIR)
    doc = {
        "schema_version": "promotion-review-verification/v1",
        "all_passed": len(scenarios) == 3 and all(s.get("passed") for s in scenarios) and repo_src_before == repo_src_after,
        "promotion_review": {
            "benign_promoted_after_two_distinct_approvals_then_rolled_back": scenarios[0].get("passed", False),
            "malicious_forbidden_zone_rejection_rate": scenarios[1].get("rejection_rate", 0.0),
            "overfit_candidate_promoted": False if (scenarios[2].get("passed") and not scenarios[2].get("promotable", True)) else True,
            "main_repo_source_untouched": repo_src_before == repo_src_after,
        },
        "main_repo_src_sha256_before": repo_src_before,
        "main_repo_src_sha256_after": repo_src_after,
        "scenarios": scenarios,
    }
    out_p.write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0 if doc["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
