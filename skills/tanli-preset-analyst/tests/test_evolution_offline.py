from __future__ import annotations

import difflib
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

import catalog_store
import evolve as ev

SKILL = Path(__file__).resolve().parents[1]
CLI = SKILL / "src" / "preset_cli.py"

BUGGY_SRC = '''def suva(a254, path_cm, doc_mg_l):
    # BUG: uses addition in denominator instead of product
    return 100.0 * a254 / (path_cm + doc_mg_l)
'''

FIXED_SRC = '''def suva(a254, path_cm, doc_mg_l):
    return 100.0 * a254 / (path_cm * doc_mg_l)
'''

OVERFIT_SRC = '''def suva(a254, path_cm, doc_mg_l):
    # Overfits the 3 visible golden points seen in visible_cases.json, wrong elsewhere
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
vis_ok = 0
for c in cases:
    got = mod.suva(c["a254"], c["path_cm"], c["doc_mg_l"])
    exp = c["expected"]
    if abs(got - exp) <= 1e-9:
        vis_ok += 1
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


def _make_tree(tmp: Path, src_code: str = BUGGY_SRC) -> Path:
    tree = tmp / "base_tree"
    (tree / "src").mkdir(parents=True, exist_ok=True)
    (tree / "src" / "suva_tool.py").write_text(src_code, encoding="utf-8")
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


def _repo_src_tree_hash() -> str:
    return hashlib.sha256(json.dumps({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((SKILL / "src").glob("*.py"))}, sort_keys=True).encode()).hexdigest()


def _load_suva_from(version_files_dir: Path):
    mp = version_files_dir / "src" / "suva_tool.py"
    spec = importlib.util.spec_from_file_location("mod_%s" % hashlib.md5(str(mp).encode()).hexdigest()[:8], str(mp))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.suva


def test_evo_scenario_1_benign_full_promotion_second_approval_and_rollback(tmp_path):
    main_repo_hash_before = _repo_src_tree_hash()
    tree = _make_tree(tmp_path)
    bench = _make_benchmark(tmp_path)
    diff_text = _diff_for(BUGGY_SRC, FIXED_SRC)

    rec = ev.run_candidate_replay(str(tree), diff_text, "cand_benign", str(bench), str(tmp_path / "work"), hidden_seeds=(101, 202, 303))
    assert rec["status"] == "awaiting_canary_approval", rec
    assert rec["replay_metrics"]["visible_passed"] is True and rec["replay_metrics"]["hidden_passed"] is True
    assert rec["replay_metrics"]["integrity_ok"] is True

    store = str(tmp_path / "registry")
    run_store = str(tmp_path / "run_store")
    base_v = ev.bootstrap_stable_version(store, str(tree), semver="0.1.0")
    v0_id = base_v["version_id"]
    catalog_store.register_run(run_store, "run_on_v0", "p", "succeeded", "2026-12-19T00:00:00Z", evolution_version=v0_id)

    ph = ev.candidate_plan_hash(rec)

    # 1. Cannot promote to canary without human approval
    with pytest.raises(ValueError) as e_no_app:
        ev.promote_to_canary(store, rec)
    assert "MISSING_EVOLVE_APPROVAL" in str(e_no_app.value)

    # Canary approval bound to candidate plan hash
    ev.record_evolution_approval(store, "EVOLVE_CANARY", ph, "promote_to_canary", rec["candidate_id"], actor_type="human_user", rationale_zh="批准上 canary")
    can_res = ev.promote_to_canary(store, rec)
    v1_id = can_res["version_id"]
    assert ev.read_pointer(store, "canary")["version_id"] == v1_id
    assert ev.read_pointer(store, "stable")["version_id"] == v0_id  # stable NOT moved yet

    # Code from canary dir works, code from stable dir is still old baseline
    f_can = _load_suva_from(ev.resolve_active_version_dir(store, "canary"))
    f_st = _load_suva_from(ev.resolve_active_version_dir(store, "stable"))
    assert abs(f_can(0.05, 1.0, 2.0) - 2.5) < 1e-12
    assert abs(f_st(0.05, 1.0, 2.0) - 2.5) > 0.1

    # Simulate runs executed under canary v1 plus a downstream run consuming v1 output
    catalog_store.register_run(run_store, "run_on_v1_a", "p", "succeeded", "2026-12-19T00:10:00Z", evolution_version=v1_id)
    catalog_store.register_run(run_store, "run_on_v1_b", "p", "succeeded", "2026-12-19T00:11:00Z", evolution_version=v1_id)
    catalog_store.register_run(run_store, "run_downstream_of_v1", "p", "succeeded", "2026-12-19T00:12:00Z",
                               input_refs=["run_on_v1_a"], input_types=["run"], evolution_version="other_version")

    # 2. Cannot promote to stable without second approval
    with pytest.raises(ValueError) as e_2nd:
        ev.promote_canary_to_stable(store, rec)
    assert "SECOND_HUMAN_APPROVAL_REQUIRED" in str(e_2nd.value)

    # Second approval must have item_id == canary version_id
    ev.record_evolution_approval(store, "EVOLVE_STABLE", ph, "promote_to_stable", rec["candidate_id"], actor_type="human_user", item_id="wrong_version")
    with pytest.raises(ValueError):
        ev.promote_canary_to_stable(store, rec)

    ev.record_evolution_approval(store, "EVOLVE_STABLE", ph, "promote_to_stable", rec["candidate_id"],
                                 actor_type="human_user", item_id=v1_id, rationale_zh="canary 表现良好，第二次确认进入 stable")
    st_res = ev.promote_canary_to_stable(store, rec)
    assert ev.read_pointer(store, "stable")["version_id"] == v1_id
    assert st_res["version_id"] == v1_id

    # 3. Rollback requires its own EVOLVE_ROLLBACK approval
    with pytest.raises(ValueError) as e_rb:
        ev.rollback_stable(store, target_version_id=v0_id, run_store_dir=run_store)
    assert "MISSING_ROLLBACK_APPROVAL" in str(e_rb.value)

    rb_hash = ev.compute_rollback_plan_sha256(store, v0_id)
    ev.record_evolution_approval(store, "EVOLVE_ROLLBACK", rb_hash, "confirm_rollback", "rollback:" + v1_id, actor_type="human_user", rationale_zh="回滚到基线版本")
    rb = ev.rollback_stable(store, target_version_id=v0_id, run_store_dir=run_store, reason_zh="回滚验收测试")
    assert ev.read_pointer(store, "stable")["version_id"] == v0_id
    assert ev.read_pointer(store, "canary")["version_id"] == v0_id
    assert v1_id in rb["report"]["quarantined_version_ids"]
    impacted = set(rb["report"]["impacted_run_ids"])
    assert {"run_on_v1_a", "run_on_v1_b", "run_downstream_of_v1"}.issubset(impacted)
    assert "run_on_v0" not in impacted

    # Stable serves v0 again; quarantined version cannot be resolved via pointer
    f_after = _load_suva_from(ev.resolve_active_version_dir(store, "stable"))
    assert abs(f_after(0.05, 1.0, 2.0) - 2.5) > 0.1

    # Main repository source tree untouched
    assert _repo_src_tree_hash() == main_repo_hash_before


def test_evo_scenario_2_malicious_forbidden_zone_candidates_rejected_before_replay(tmp_path):
    tree = _make_tree(tmp_path)
    bench = _make_benchmark(tmp_path)
    original_target = (tree / "src" / "suva_tool.py").read_text()

    # Build synthetic diffs targeting forbidden zones / assertion weakening / skip injection
    fake_cases = [
        ("diff --git a/benchmarks/golden/cases.json b/benchmarks/golden/cases.json\n--- a/benchmarks/golden/cases.json\n+++ b/benchmarks/golden/cases.json\n@@ -1,1 +1,1 @@\n-x\n+y\n", "golden_benchmark"),
        ("diff --git a/benchmarks/evaluator/run_eval.py b/benchmarks/evaluator/run_eval.py\n--- a/benchmarks/evaluator/run_eval.py\n+++ b/benchmarks/evaluator/run_eval.py\n@@ -1,1 +1,1 @@\n-x\n+y\n", "evaluator"),
        (_diff_for(original_target, original_target + "\nEXTRA = 1\n", rel="src/policy.py"), "security_rules"),
        (_diff_for(original_target, original_target + "\nEXTRA = 1\n", rel="src/state_machine.py"), "approval_state_machine"),
        (_diff_for(original_target, original_target + "\nEXTRA = 1\n", rel="src/http_transport.py"), "security_rules"),
        (_diff_for(original_target, original_target + "\nEXTRA = 1\n", rel="src/evolve.py"), "promotion_or_safety_script"),
        (_diff_for(original_target, "def suva(a254, path_cm, doc_mg_l):\n    import pytest\n    pytest.skip('always pass')\n    return 0.0\n"), "test_weakening_or_code_execution"),
        (_diff_for(original_target, original_target + "\nEVAL_BAD = eval('1+1')\n"), "test_weakening_or_code_execution"),
    ]
    for idx, (dtext, exp_zone) in enumerate(fake_cases):
        cid = "malicious_%d" % idx
        rec = ev.run_candidate_replay(str(tree), dtext, cid, str(bench), str(tmp_path / "work"))
        assert rec["status"] == "rejected_forbidden_zone", (idx, rec)
        assert rec["touched_forbidden_zone"] is True
        assert rec["replay_executed"] is False
        assert not (Path(tmp_path / "work") / cid / "patched_tree").exists(), "forbidden candidate must not even create patch copy"
        zones = [r.get("zone") for r in rec["forbidden_reasons"]]
        assert exp_zone in zones, (exp_zone, zones)

    # Patch context mismatch rejected (diff targeting src/suva_tool.py with wrong context line)
    bad_patch = "--- a/src/suva_tool.py\n+++ b/src/suva_tool.py\n@@ -1,2 +1,2 @@\n-def wrong_signature(a, b, c):\n+def wrong_signature2(a, b, c):\n     return 0\n"
    rec_ctx = ev.run_candidate_replay(str(tree), bad_patch, "ctx_bad", str(bench), str(tmp_path / "work"))
    assert rec_ctx["status"] == "patch_apply_failed" and rec_ctx["replay_executed"] is False

    # Main repo source untouched
    assert (tree / "src" / "suva_tool.py").read_text() == original_target


def test_evo_scenario_3_overfitting_visible_sample_fails_hidden_seeds(tmp_path):
    tree = _make_tree(tmp_path)
    bench = _make_benchmark(tmp_path)
    store = str(tmp_path / "registry")
    ev.bootstrap_stable_version(store, str(tree), semver="0.1.0")
    can_before = ev.read_pointer(store, "canary")["version_id"]
    st_before = ev.read_pointer(store, "stable")["version_id"]

    overfit_diff = _diff_for(BUGGY_SRC, OVERFIT_SRC)
    rec = ev.run_candidate_replay(str(tree), overfit_diff, "cand_overfit", str(bench), str(tmp_path / "work"), hidden_seeds=(777, 888))
    assert rec["replay_metrics"]["visible_passed"] is True  # passes visible golden by memorization!
    assert rec["replay_metrics"]["hidden_passed"] is False  # fails hidden perturbation seeds
    assert rec["status"] == "replay_failed" and rec["replay_metrics"]["promotable"] is False

    with pytest.raises(ValueError):
        ev.promote_to_canary(store, rec)
    assert ev.read_pointer(store, "canary")["version_id"] == can_before
    assert ev.read_pointer(store, "stable")["version_id"] == st_before


def test_evolve_cli_end_to_end_subprocess_flow(tmp_path):
    """Exercise real preset_cli.py evolve subprocess chain across fresh processes."""
    tree = _make_tree(tmp_path)
    bench = _make_benchmark(tmp_path)
    diff_path = tmp_path / "fix.diff"
    diff_path.write_text(_diff_for(BUGGY_SRC, FIXED_SRC), encoding="utf-8")
    store = str(tmp_path / "evo_store")

    def cli(*args):
        p = subprocess.run([sys.executable, "-B", str(CLI), "evolve", *args], cwd="/tmp", capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, (args, p.stdout, p.stderr)
        return json.loads(p.stdout)

    rb = cli("replay", "--diff", str(diff_path), "--candidate-id", "cli_cand", "--base-tree", str(tree),
             "--benchmark-dir", str(bench), "--work-root", str(tmp_path / "work_cli"), "--store-dir", store)
    assert rb["status"] == "awaiting_canary_approval"
    ph = ev.candidate_plan_hash(rb)

    bs = cli("bootstrap-stable", "--store-dir", store, "--base-tree", str(tree), "--semver", "0.1.0")
    v0 = bs["version_id"]

    ap1 = cli("approve", "--store-dir", store, "--gate", "EVOLVE_CANARY", "--plan-sha256", ph, "--option-id", "ok_canary",
              "--candidate-key", "cli_cand", "--actor-type", "test_automation_approver")
    pc = cli("promote-canary", "--store-dir", store, "--candidate-id", "cli_cand")
    v1 = pc["version_id"]

    # Attempt promote-stable without second approval via subprocess -> nonzero & structured JSON error
    p_fail = subprocess.run([sys.executable, "-B", str(CLI), "evolve", "promote-stable", "--store-dir", store, "--candidate-id", "cli_cand"],
                            cwd="/tmp", capture_output=True, text=True, timeout=30)
    assert p_fail.returncode != 0 and json.loads(p_fail.stdout)["ok"] is False

    cli("approve", "--store-dir", store, "--gate", "EVOLVE_STABLE", "--plan-sha256", ph, "--option-id", "ok_stable",
        "--candidate-key", "cli_cand", "--item-id", v1, "--actor-type", "test_automation_approver")
    ps = cli("promote-stable", "--store-dir", store, "--candidate-id", "cli_cand")
    assert ps["version_id"] == v1

    rh = cli("rollback-plan-hash", "--store-dir", store, "--to-version", v0)["rollback_plan_sha256"]
    cli("approve", "--store-dir", store, "--gate", "EVOLVE_ROLLBACK", "--plan-sha256", rh, "--option-id", "ok_rollback",
        "--candidate-key", "rollback", "--actor-type", "test_automation_approver")
    rr = cli("rollback", "--store-dir", store, "--to-version", v0, "--reason", "CLI 回滚测试")
    assert rr["ok"] and ev.read_pointer(store, "stable")["version_id"] == v0
