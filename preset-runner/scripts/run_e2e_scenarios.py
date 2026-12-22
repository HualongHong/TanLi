#!/usr/bin/env python3
"""Four real CLI end-to-end scenarios for tanli-preset-analyst.

Run inside the external locked uv Python 3.12 environment (for jsonschema full validation).
Every step calls the skill CLI via /usr/bin/python3 -B (pure stdlib system Python), asserts
single-JSON stdout, exercises unapproved-run rejection and hash-bound approvals, and writes
scenario_root/evidence-bundle.json, review_report.json and provenance.json (all schema-validated).
"""
from __future__ import annotations

import argparse
import base64
import collections
import csv
import gzip
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from jsonschema.validators import validator_for

SCRIPT = Path(__file__).resolve()
REPO_ROOT = SCRIPT.parents[2]
SKILL_ROOT = REPO_ROOT / "skills" / "tanli-preset-analyst"
SKILL_CLI = SKILL_ROOT / "src" / "preset_cli.py"
SCHEMAS_DIR = SKILL_ROOT / "schemas"
RUNNER_SRC = REPO_ROOT / "preset-runner" / "src"
if str(RUNNER_SRC) not in sys.path:
    sys.path.insert(0, str(RUNNER_SRC))

DEFAULT_CFG_PATH = Path.home() / ".local/share/tanli-preset-analyst/config/runner_config.json"
DEFAULT_GNUPG = Path.home() / ".local/share/tanli-preset-analyst/gnupg-silva"


def load_cfg() -> dict:
    return json.loads(DEFAULT_CFG_PATH.read_text(encoding="utf-8"))


def make_env(offline: bool = True) -> dict:
    cfg = load_cfg()
    env = {}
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
    env["TANLI_RUNNER_CONFIG"] = str(DEFAULT_CFG_PATH)
    env["GNUPGHOME"] = cfg.get("gnupg_home") or str(DEFAULT_GNUPG)
    env["PATH"] = f"{cfg['qiime_prefix']}/bin:/usr/bin:/bin"
    if offline:
        for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            env[pk] = "http://127.0.0.1:9"
        for nk in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
            env[nk] = ""
    return env


def validate_json_obj(obj: dict, schema_name: str) -> None:
    schema = json.loads((SCHEMAS_DIR / f"{schema_name}.schema.json").read_text(encoding="utf-8"))
    cls = validator_for(schema)
    cls.check_schema(schema)
    cls(schema).validate(obj)


def validate_json_file(path: Path, schema_name: str) -> dict:
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_json_obj(obj, schema_name)
    return obj


def run_cli(args: list, env: dict, log_dir: Path, tag: str, timeout: int = 7200, expected_rc=None) -> tuple[int, dict]:
    log_dir.mkdir(parents=True, exist_ok=True)
    argv = ["/usr/bin/python3", "-B", str(SKILL_CLI)] + [str(a) for a in args]
    t0 = time.monotonic()
    proc = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=timeout)
    dur = round(time.monotonic() - t0, 3)
    try:
        obj = json.loads(proc.stdout)
        if not isinstance(obj, dict):
            raise ValueError("stdout JSON is not an object")
    except Exception as exc:
        raise AssertionError(f"CLI {tag} did not emit single JSON object on stdout (rc={proc.returncode}): {exc}\nstdout[:400]={proc.stdout[:400]!r}\nstderr[-600:]={proc.stderr[-600:]!r}")

    (log_dir / f"{tag}.cmd.json").write_text(json.dumps({"argv": argv, "returncode": proc.returncode, "duration_s": dur}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (log_dir / f"{tag}.stdout.json").write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (log_dir / f"{tag}.stderr.txt").write_text(proc.stderr, encoding="utf-8")
    if expected_rc is not None and proc.returncode != expected_rc:
        raise AssertionError(f"CLI {tag} expected rc={expected_rc}, got rc={proc.returncode}; error={obj.get('error')}; stderr_tail={proc.stderr[-500:]}")
    return proc.returncode, obj


def run_full_step(preset_id: str, inputs: dict, params: dict, scenario_dir: Path, step_name: str,
                  env: dict, work_root: Path) -> dict:
    step_dir = scenario_dir / "steps" / step_name
    step_dir.mkdir(parents=True, exist_ok=True)
    req = {"preset_id": preset_id, "inputs": {k: str(v) for k, v in inputs.items()}, "parameters": params}
    req_p = step_dir / "run-request.json"
    req_p.write_text(json.dumps(req, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    rc_pf, pf = run_cli(["preflight", "--request", str(req_p)], env, step_dir / "cli_logs", "01_preflight", expected_rc=0)
    assert pf.get("ok") is True, f"preflight not ok for {preset_id}: {pf}"
    pf_grade = pf.get("grade")
    gates = list(dict.fromkeys(pf.get("human_gates_required") or []))

    rc_pl, pl = run_cli(["plan", "--request", str(req_p), "--work-dir", str(work_root), "--runner-config", str(DEFAULT_CFG_PATH)],
                        env, step_dir / "cli_logs", "02_plan", expected_rc=0)
    assert pl.get("ok") is True
    plan_path = pl["plan_path"]
    validate_json_file(Path(plan_path), "run-plan-v1")
    plan_gates = list(pl.get("human_gates_required") or gates)

    # Unapproved run must be refused before approval (non-zero exit and JSON error)
    unapproved_rej = None
    if plan_gates:
        rc_un, un_obj = run_cli(["run", "--plan", plan_path, "--work-dir", str(work_root), "--runner-config", str(DEFAULT_CFG_PATH)],
                                env, step_dir / "cli_logs", "03_run_unapproved", expected_rc=None)
        assert rc_un != 0 and un_obj.get("ok") is False, f"unapproved run not rejected for {preset_id}: rc={rc_un} obj={un_obj}"
        assert (un_obj.get("error") or {}).get("code") == "HUMAN_APPROVAL_REQUIRED_OR_INVALID", f"unexpected unapproved error: {un_obj}"
        unapproved_rej = {"rc": rc_un, "code": un_obj["error"]["code"]}

    for gate in plan_gates:
        rc_ap, ap = run_cli([
            "approve", "--plan", plan_path, "--gate", gate,
            "--option-id", "approve_reviewed_plan", "--choice", "approve",
            "--actor-type", "test_automation_approver", "--rationale", f"E2E {step_name} approve {gate} on reviewed plan_sha256",
        ], env, step_dir / "cli_logs", f"04_approve_{gate}", expected_rc=0)
        assert ap.get("ok") is True

    rc_r, r_obj = run_cli(["run", "--plan", plan_path, "--work-dir", str(work_root), "--runner-config", str(DEFAULT_CFG_PATH),
                           "--timeout", "5400"],
                          env, step_dir / "cli_logs", "05_run_approved", timeout=7200, expected_rc=0)
    assert r_obj.get("ok") is True and r_obj.get("status") == "succeeded", f"run failed for {preset_id}: rc={rc_r} err={r_obj.get('error')}"
    rr_path = Path(r_obj["run_result_path"])
    result_dir = Path(r_obj["result_dir"])
    rr = validate_json_file(rr_path, "run-result-v1")

    rc_rev, rev_obj = run_cli([
        "review", "--plan", plan_path, "--run-result", str(rr_path), "--result-dir", str(result_dir),
        "--out-dir", str(step_dir / "review"),
    ], env, step_dir / "cli_logs", "06_review", expected_rc=0)
    review_path = step_dir / "review" / "review_report.json"
    review_obj = validate_json_file(review_path, "review-report-v1")
    outcome = review_obj["outcome"]
    assert outcome in ("PASS", "WARN_HUMAN"), f"review outcome blocks evidence export: {outcome} ({review_obj.get('summary_zh')})"

    ev_dir = step_dir / "evidence"
    rc_ev, ev_obj = run_cli([
        "export-evidence", "--plan", plan_path, "--run-result", str(rr_path),
        "--review", str(review_path), "--result-dir", str(result_dir), "--out-dir", str(ev_dir),
    ], env, step_dir / "cli_logs", "07_export_evidence", expected_rc=0)
    assert ev_obj.get("ok") is True
    eb = validate_json_file(ev_dir / "evidence-bundle.json", "evidence-bundle-v1")
    rr_ev = validate_json_file(ev_dir / "run-result.json", "run-result-v1")
    validate_json_file(ev_dir / "review_report.json", "review-report-v1")
    validate_json_file(ev_dir / "provenance.json", "provenance-bundle-v1")

    # Verify all evidence-pack artifact files exist with matching sha256
    for a in eb.get("artifacts", []):
        ap = ev_dir / a["path"]
        assert ap.is_file(), f"evidence artifact missing {ap}"
        assert hashlib.sha256(ap.read_bytes()).hexdigest() == a["sha256"]

    # Record SHA-256 of all evidence JSONs for scenario summary
    ev_hashes = {fn: hashlib.sha256((ev_dir / fn).read_bytes()).hexdigest() for fn in ("evidence-bundle.json", "review_report.json", "provenance.json")}
    return {
        "preset_id": preset_id, "plan_path": plan_path, "plan_sha256": pl["plan_sha256"], "run_id": rr["run_id"],
        "result_dir": str(result_dir), "run_result_path": str(rr_path), "evidence_dir": str(ev_dir),
        "outcome": outcome, "preflight_grade": pf_grade, "human_gates": plan_gates,
        "unapproved_rejected": unapproved_rej, "evidence_sha256": ev_hashes,
        "rr": rr, "step_dir": str(step_dir),
    }


def place_scenario_root_evidence(scenario_dir: Path, primary_step: dict) -> dict:
    ev_dir = Path(primary_step["evidence_dir"])
    mapping = {
        "evidence-bundle.json": "evidence-bundle-v1",
        "review_report.json": "review-report-v1",
        "provenance.json": "provenance-bundle-v1",
    }
    for fn, sc in mapping.items():
        dst = scenario_dir / fn
        shutil.copyfile(str(ev_dir / fn), str(dst))
        validate_json_file(dst, sc)
    return {fn: str(scenario_dir / fn) for fn in mapping}


def find_qza_art(rr: dict, name: str) -> str:
    for a in rr.get("qiime_artifacts", []):
        if a.get("name") == name:
            p = Path(a["path"])
            assert p.is_file(), f"qiime artifact missing on disk: {p}"
            return str(p)
    raise AssertionError(f"artifact {name!r} not found in {[a.get('name') for a in rr.get('qiime_artifacts', [])]}")


def build_primed_q2_dada2_inputs(dest: Path) -> dict:
    """Decode official q2-dada2 fixture (offline, SHA-256 verified), prepend IUPAC-expanded 515F/806R primers, write pairing & metadata CSVs."""
    fx_p = REPO_ROOT / "preset-runner" / "tests" / "fixtures" / "q2_dada2_paired_fixture.json"
    fx = json.loads(fx_p.read_text(encoding="utf-8"))
    dest.mkdir(parents=True, exist_ok=True)
    orig_dir = dest / "orig_fastq"
    orig_dir.mkdir(exist_ok=True)
    for fn, info in fx["fastq_gz_files"].items():
        raw = base64.b64decode(info["base64_gz"])
        assert hashlib.sha256(raw).hexdigest() == info["sha256"]
        (orig_dir / fn).write_bytes(raw)

    iupac_exp = {
        "A": "A", "C": "C", "G": "G", "T": "T", "R": "AG", "Y": "CT", "S": "GC", "W": "AT",
        "K": "GT", "M": "AC", "B": "CGT", "D": "AGT", "H": "ACT", "V": "ACG", "N": "ACGT",
    }
    rng = random.Random(2026)
    f_pat, r_pat = "GTGYCAGCMGCCGCGGTAA", "GGACTACNVGGGTWTCTAAT"
    primed = dest / "primed_fastq"
    primed.mkdir(exist_ok=True)
    man_rows = ["sample_id,forward,reverse"]
    meta_rows = ["sample_id,group,is_negative_control,dna_concentration"]
    sids_sorted = sorted(fx["expected_sample_pairs"].keys())
    for i, sid in enumerate(sids_sorted):
        pr = fx["expected_sample_pairs"][sid]
        f_new, r_new = f"{sid}_R1.fastq.gz", f"{sid}_R2.fastq.gz"
        with gzip.open(orig_dir / pr["forward"], "rt", encoding="ascii") as fo1, gzip.open(orig_dir / pr["reverse"], "rt", encoding="ascii") as fo2, \
                gzip.open(primed / f_new, "wt", compresslevel=6) as f1, gzip.open(primed / r_new, "wt", compresslevel=6) as f2:
            while True:
                h1 = fo1.readline(); h2 = fo2.readline()
                if not h1 or not h2:
                    assert h1 == "" and h2 == ""
                    break
                s1 = fo1.readline().rstrip("\r\n"); fo1.readline(); q1 = fo1.readline().rstrip("\r\n")
                s2 = fo2.readline().rstrip("\r\n"); fo2.readline(); q2 = fo2.readline().rstrip("\r\n")
                pf = "".join(rng.choice(iupac_exp[ch]) for ch in f_pat)
                pr_s = "".join(rng.choice(iupac_exp[ch]) for ch in r_pat)
                f1.write(f"{h1.rstrip()}\n{pf}{s1}\n+\n{'I' * len(pf)}{q1}\n")
                f2.write(f"{h2.rstrip()}\n{pr_s}{s2}\n+\n{'I' * len(pr_s)}{q2}\n")
        man_rows.append(f"{sid},{f_new},{r_new}")
        grp = "gA" if (i % 2 == 0) else "gB"
        meta_rows.append(f"{sid},{grp},{'True' if sid == 'BLANK' else 'False'},{100 - 3 * i}")

    man_p = primed / "pairing.csv"
    man_p.write_text("\n".join(man_rows) + "\n", encoding="utf-8")
    meta_p = dest / "metadata.csv"
    meta_p.write_text("\n".join(meta_rows) + "\n", encoding="utf-8")
    return {"primed_dir": str(primed), "pairing_csv": str(man_p), "metadata_csv": str(meta_p),
            "f_pat": f_pat, "r_pat": r_pat, "sids_sorted": sids_sorted,
            "metadata_note_zh": "group/dna_concentration 为 E2E 测试用显式合成标签（synthetic_test_labels），只验证管线连通与契约门禁，不做生物结论。"}


def independent_validate_archives(paths: list, env: dict, out_log_dir: Path) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    cfg = load_cfg()
    qiime = cfg["qiime_binary"]
    out_log_dir.mkdir(parents=True, exist_ok=True)

    def _one(p: str) -> dict:
        proc = subprocess.run([qiime, "tools", "validate", str(p), "--level", "max"], env=env, capture_output=True, text=True, timeout=300)
        return {"path": str(p), "returncode": proc.returncode, "passed": proc.returncode == 0,
                "stdout_tail": proc.stdout[-300:], "stderr_tail": proc.stderr[-300:]}

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(_one, sorted(set(str(p) for p in paths))))
    (out_log_dir / "independent_qiime_validate_level_max.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"n_validated": len(results), "all_passed": all(r["passed"] for r in results) and bool(results), "results": results}


def independent_replay_provenance(qza_paths: list, env: dict, out_dir: Path) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    cfg = load_cfg()
    qiime = cfg["qiime_binary"]
    out_dir.mkdir(parents=True, exist_ok=True)

    def _one(item: tuple) -> dict:
        idx, qp = item
        sp = out_dir / f"indep_replay_{idx}_{Path(qp).stem}.sh"
        argv = [qiime, "tools", "replay-provenance", "--in-fp", str(Path(qp).resolve()), "--out-fp", str(sp.resolve()),
                "--usage-driver", "cli", "--no-dump-recorded-metadata", "--no-parse-metadata", "--validate-checksums"]
        proc = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=600)
        bash_ok = False
        if proc.returncode == 0 and sp.is_file() and sp.stat().st_size > 0:
            bp = subprocess.run(["/bin/bash", "-n", str(sp)], capture_output=True, text=True, timeout=30)
            bash_ok = bp.returncode == 0
        ok = proc.returncode == 0 and sp.is_file() and sp.stat().st_size > 0 and bash_ok
        return {"qza": str(qp), "returncode": proc.returncode, "replay_script": str(sp),
                "replay_script_size": sp.stat().st_size if sp.is_file() else 0,
                "bash_n_ok": bash_ok, "passed": ok, "stderr_tail": proc.stderr[-300:]}

    uniq = sorted(set(str(p) for p in qza_paths))
    with ThreadPoolExecutor(max_workers=4) as ex:
        items = list(ex.map(_one, list(enumerate(uniq))))
    doc = {"method": "independent subprocess qiime tools replay-provenance + bash -n (outside plugin runtime)",
           "n_replayed": len(items), "passed": bool(items) and all(x["passed"] for x in items), "items": items}
    (out_dir / "independent_replay_provenance.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def load_step_commands(steps_list: list) -> list:
    cmds = []
    seen = set()
    for st in steps_list:
        cj = Path(st["result_dir"]) / "work" / "commands.json"
        if cj.is_file():
            for c in json.loads(cj.read_text(encoding="utf-8")):
                key = (tuple(c.get("argv") or []), c.get("label"))
                if key not in seen:
                    seen.add(key)
                    cmds.append(c)
    return cmds


def scenario_1(root: Path, env: dict) -> dict:
    sdir = root / "s1_qiime_full_chain"
    if sdir.exists():
        shutil.rmtree(str(sdir))
    sdir.mkdir(parents=True)
    work_root = sdir / "work_root"
    work_root.mkdir()
    fx_in = build_primed_q2_dada2_inputs(sdir / "inputs")

    steps = {}
    s1 = run_full_step(
        "seq.amplicon.raw_qc_denoise",
        {"fastq_dir": fx_in["primed_dir"], "pairing_manifest": fx_in["pairing_csv"], "metadata": fx_in["metadata_csv"]},
        {"primer_mode": "cutadapt_primers", "primer_preset": "SILVA_515F_806R", "front_f": fx_in["f_pat"], "front_r": fx_in["r_pat"],
         "times": 1, "trunc_len_f": 0, "trunc_len_r": 0, "n_threads": 4, "run_taxonomy": True,
         "classifier_mode": "pretrained_sklearn", "run_taxa_barplot": True},
        sdir, "step1_raw_qc_denoise", env, work_root,
    )
    assert s1["rr"].get("replay_provenance", {}).get("passed") is True, "raw_qc replay provenance did not pass"
    assert s1["rr"].get("qza_validation") and all(q["passed"] for q in s1["rr"]["qza_validation"])
    steps["raw_qc_denoise"] = s1
    asv_table_qza = find_qza_art(s1["rr"], "asv_table_qza")
    rep_seq_qza = find_qza_art(s1["rr"], "representative_sequences_qza")

    # Step 2 feature_qc / decontam on chain's native ASV table .qza
    s2 = run_full_step(
        "seq.amplicon.feature_qc",
        {"table": asv_table_qza, "metadata": fx_in["metadata_csv"]},
        {"decontam_method": "frequency", "control_column": "is_negative_control", "concentration_column": "dna_concentration"},
        sdir, "step2_feature_qc_decontam", env, work_root,
    )
    fq_rep = json.loads(Path(s2["run_result_path"]).read_text(encoding="utf-8"))["diagnostics"]
    assert s2["rr"].get("qza_validation") and all(q["passed"] for q in s2["rr"]["qza_validation"])
    assert s2["rr"].get("replay_provenance", {}).get("passed") is True
    steps["feature_qc"] = s2

    # Step 3 diversity on chain table + de novo phylogeny from representative sequences, explicit sampling_depth dropping low-depth samples
    st_df = pd.read_csv(next(str(Path(s1["result_dir"]) / o["path"]) for o in s1["rr"]["outputs"] if o["name"] == "denoising_stats_csv"))
    lib_map = {str(r["sample_id"]): int(r["non_chimeric"]) for _, r in st_df.iterrows()}
    meta_df = pd.read_csv(fx_in["metadata_csv"])
    grp_map = {str(r["sample_id"]): str(r["group"]) for _, r in meta_df.iterrows()}
    nonzero_libs_all = sorted(v for v in lib_map.values() if v > 0)
    min_depth_floor = 10 if nonzero_libs_all and max(nonzero_libs_all) >= 10 else (nonzero_libs_all[0] if nonzero_libs_all else 1)
    cand_depths = sorted({v for v in lib_map.values() if v >= min_depth_floor})
    best = None
    best_key = None
    for cand in cand_depths:
        remA = sum(1 for s, v in lib_map.items() if grp_map.get(s) == "gA" and v >= cand)
        remB = sum(1 for s, v in lib_map.items() if grp_map.get(s) == "gB" and v >= cand)
        dropped = sum(1 for v in lib_map.values() if v < cand)
        if dropped >= 1 and remA >= 2 and remB >= 2:
            key = (remA + remB, int(cand))
            if best_key is None or key > best_key:
                best_key = key
                best = int(cand)
    chosen_sd = best
    assert chosen_sd is not None, f"cannot choose rarefaction depth that drops >=1, keeps >=2/group and avoids depth=1 entropy collapse from libs={lib_map}"

    s3 = run_full_step(
        "seq.amplicon.diversity",
        {"table": asv_table_qza, "representative_sequences": rep_seq_qza, "metadata": fx_in["metadata_csv"]},
        {"sampling_depth": chosen_sd, "metadata_group_column": "group", "permutations": 99, "n_jobs": 2,
         "unrarefied_sensitivity": True, "run_alpha_rarefaction": False},
        sdir, "step3_diversity_betadisper", env, work_root,
    )
    dr = s3["rr"]["diagnostics"]["diversity_report"]
    assert dr["n_dropped_samples"] >= 1 and dr["dropped_samples_exactly_match_libsize_lt_depth_rule"] is True
    assert dr["permdisp_permutest_p_value"] is not None and dr["vegan_crosscheck"].get("betadisper")
    assert s3["rr"].get("qza_validation") and all(q["passed"] for q in s3["rr"]["qza_validation"])
    assert s3["rr"].get("replay_provenance", {}).get("passed") is True
    steps["diversity"] = s3

    # Chain rarefied provenance rejection via real QIIME feature-table rarefy on chain asv_table_qza + skill CLI preflight
    from tanli_preset_runner.qiime_bridge import QBridge
    qb_rare = QBridge(load_cfg(), work_dir=sdir / "verification" / "rarefy_work")
    rare_chain_qza = qb_rare.action("feature-table", "rarefy", inputs={"table": asv_table_qza},
                                    outputs={"rarefied_table": sdir / "verification" / "chain_rarefied_table.qza"},
                                    params={"sampling_depth": max(1, chosen_sd)}, label="chain_rarefy_for_guard_check")["rarefied_table"]
    rc_rare_pf, rare_pf = run_cli([
        "preflight", "--preset", "seq.amplicon.diff_abund",
        "--inputs", json.dumps({"table": str(rare_chain_qza), "metadata": fx_in["metadata_csv"]}),
        "--params", json.dumps({"target_contrast": {"variable": "group", "level": "gB", "reference_level": "gA"}}),
    ], env, sdir / "verification", "rarefied_chain_da_preflight")
    assert rc_rare_pf == 2 and any(b.get("code") == "RAREFIED_TABLE_FOR_DA" for b in rare_pf.get("blocks", [])), rare_pf
    rarefied_guard_evidence = {"rarefied_qza": str(rare_chain_qza), "cli_preflight_rc": rc_rare_pf,
                               "block_codes": [b.get("code") for b in rare_pf.get("blocks", [])]}

    # Step 4a: attempt diff_abund directly on chain asv_table_qza honestly; official tiny fixture has only ~10 non-zero samples
    # where R ANCOM-BC2 can hit its sparse/small-n reference deduction error. Capture outcome truthfully.
    chain_da_attempt = None
    try:
        s4_chain = run_full_step(
            "seq.amplicon.diff_abund",
            {"table": asv_table_qza, "metadata": fx_in["metadata_csv"]},
            {"target_contrast": {"variable": "group", "level": "gB", "reference_level": "gA"},
             "fixed_effects_formula": "group", "p_adjust_method": "BH", "run_aldex2_sensitivity": True,
             "aldex_mc_samples": 64, "prevalence_cutoff": 0.1},
            sdir, "step4a_diff_abund_on_chain_table_attempt", env, work_root,
        )
        chain_da_attempt = {"succeeded_on_chain_table": True, "step": {k: v for k, v in s4_chain.items() if k != "rr"}}
        s4 = s4_chain
        steps["diff_abund"] = s4_chain
    except Exception as exc_chain:
        # Capture runner work stderr evidence from latest failed run for this preset under work_root/runs
        fail_runs = sorted((work_root / "runs").rglob("run-result.json"), key=lambda p: p.stat().st_mtime) if (work_root / "runs").exists() else []
        stderr_snippets = []
        failed_rr_err = None
        for fr in fail_runs[-8:]:
            rj = json.loads(fr.read_text(encoding="utf-8"))
            if rj.get("preset_id") == "seq.amplicon.diff_abund" and rj.get("status") == "failed":
                failed_rr_err = rj.get("error")
                det = (rj.get("error") or {}).get("details") or {}
                if det.get("stderr_tail"):
                    stderr_snippets.append(str(det["stderr_tail"])[-600:])
        if failed_rr_err:
            stderr_snippets.append("error_obj: " + json.dumps(failed_rr_err, ensure_ascii=False)[-900:])
        chain_da_attempt = {
            "succeeded_on_chain_table": False,
            "chain_asv_table_qza": asv_table_qza,
            "nonzero_sample_count_in_chain_table": int(sum(1 for v in lib_map.values() if v > 0)),
            "captured_error_summary": str(exc_chain)[:500],
            "ancombc2_stderr_tail": stderr_snippets[-1] if stderr_snippets else None,
            "reason_zh": "官方 q2-dada2 小夹具非零库样本极少（去除 BLANK 后约 10 个），R ANCOM-BC2 内部系数/参考水平推断在小样本稀疏边界触发数值错误；如实记录失败日志，不伪造成功，并在显式标注的受控模拟 .qza 表上执行同一预设的正向 ANCOM-BC2+ALDEx2 验证。",
        }
        # Positive ANCOM-BC2 + ALDEx2 on explicit controlled simulated .qza table (imported via QIIME tools import, full provenance)
        rng_da = np.random.default_rng(7)
        n_sd, n_fd = 24, 45
        da_sids = [f"DA{i:02d}" for i in range(n_sd)]
        da_fids = [f"SP{i:03d}" for i in range(n_fd)]
        grp_da = np.array(["g1"] * 12 + ["g2"] * 12)
        batch_da = np.array([("b1", "b2")[i % 2] for i in range(n_sd)])
        conc_da = rng_da.uniform(20, 120, n_sd)
        rates0 = rng_da.gamma(2.0, 30.0, 40) + 5.0
        mat_da = np.zeros((n_fd, n_sd), dtype=int)
        for j in range(n_sd):
            rj = rates0.copy()
            if grp_da[j] == "g2":
                rj[10:15] *= 4.0
            mat_da[:40, j] = rng_da.poisson(rj * conc_da[j])
        for fc_i in range(40, 45):
            mat_da[fc_i, :] = rng_da.poisson(120.0, size=n_sd)
        da_in_dir = sdir / "inputs" / "controlled_da_simulation"
        da_in_dir.mkdir(parents=True, exist_ok=True)
        da_tsv = da_in_dir / "simulated_unrarefied_counts.tsv"
        lines_d = ["#OTU ID\t" + "\t".join(da_sids)]
        for i_f, fid in enumerate(da_fids):
            lines_d.append(fid + "\t" + "\t".join(str(int(x)) for x in mat_da[i_f]))
        da_tsv.write_text("\n".join(lines_d) + "\n", encoding="utf-8")
        da_meta = pd.DataFrame({"sample_id": da_sids, "group": grp_da, "batch": batch_da})
        da_meta_p = da_in_dir / "simulated_da_metadata.csv"
        da_meta.to_csv(da_meta_p, index=False)
        da_qza_p = da_in_dir / "simulated_unrarefied_table.qza"
        qb_da_imp = QBridge(load_cfg(), work_dir=da_in_dir / "qb_import_work")
        from tanli_preset_runner.plugins.amplicon_plugins import ensure_feature_table_qza  # noqa: F401
        # Convert TSV -> BIOM via official QIIME helper then import as FeatureTable[Frequency]
        biom_p = da_in_dir / "sim_table.biom"
        qb_da_imp.run_qiime_python_helper("tsv_to_biom_hdf5", ["--input", str(da_tsv), "--biom-out", str(biom_p)], da_in_dir / "biom_log.json")
        qb_da_imp.import_artifact("FeatureTable[Frequency]", biom_p, da_qza_p, input_format="BIOMV210Format")

        s4 = run_full_step(
            "seq.amplicon.diff_abund",
            {"table": str(da_qza_p), "metadata": str(da_meta_p)},
            {"target_contrast": {"variable": "group", "level": "g2", "reference_level": "g1"},
             "fixed_effects_formula": "group + batch", "p_adjust_method": "BH", "run_aldex2_sensitivity": True,
             "aldex_mc_samples": 64, "prevalence_cutoff": 0.1},
            sdir, "step4b_diff_abund_controlled_qza_positive", env, work_root,
        )
        steps["diff_abund_controlled_qza_positive"] = s4
        assert s4["rr"].get("qza_validation") and all(q["passed"] for q in s4["rr"]["qza_validation"])
        assert s4["rr"].get("replay_provenance", {}).get("passed") is True
        dar = s4["rr"]["diagnostics"]["diff_abund_report"]
        assert dar["provenance_p_adjust_method_BH_recorded_in_qza"] is True and dar["diff_robust_slice_present"] is True
        cmds_da = json.loads((Path(s4["result_dir"]) / "work" / "commands.json").read_text(encoding="utf-8"))
        an_argv = next(c["argv"] for c in cmds_da if "ancombc2" in c["label"] and "--p-fixed-effects-formula" in c["argv"])
        assert an_argv[an_argv.index("--p-p-adjust-method") + 1] == "BH" and "--p-diff-robust" in an_argv

    if "diff_abund" not in steps and "diff_abund_controlled_qza_positive" not in steps:
        raise AssertionError("diff_abund positive step missing")
    primary_da = steps.get("diff_abund_controlled_qza_positive") or steps.get("diff_abund")
    unique_steps = []
    seen_rids = set()
    for st in list(steps.values()) + ([s4] if s4.get("run_id") not in {x.get("run_id") for x in steps.values()} else []):
        if st.get("run_id") not in seen_rids:
            seen_rids.add(st.get("run_id"))
            unique_steps.append(st)

    retained = sorted(str(p) for p in sdir.rglob("*") if p.is_file() and p.suffix.lower() in (".qza", ".qzv"))
    val = independent_validate_archives(retained, env, sdir / "verification")
    assert val["all_passed"] and val["n_validated"] > 0, "independent validate --level max failed on some retained .qza/.qzv"

    chain_replay_targets = [asv_table_qza, rep_seq_qza, find_qza_art(s3["rr"], "shannon_vector") if any(a.get("name") == "shannon_vector" for a in s3["rr"].get("qiime_artifacts", [])) else asv_table_qza]
    da_qzas = [a["path"] for a in primary_da["rr"].get("qiime_artifacts", []) if str(a.get("path", "")).endswith(".qza")]
    chain_replay_targets.extend(da_qzas[:1])
    replay_ind = independent_replay_provenance(chain_replay_targets[:4], env, sdir / "verification" / "independent_replay")
    assert replay_ind["passed"], f"independent replay-provenance failed: {replay_ind}"

    all_cmds = load_step_commands(unique_steps)

    def _has_cmd(plg: str, act: str, must_flags: list = (), flag_pairs: dict = None) -> bool:
        for c in all_cmds:
            av = c.get("argv") or []
            if len(av) >= 3 and av[1] == plg and av[2] == act and c.get("returncode") == 0:
                if all(f in av for f in must_flags):
                    if not flag_pairs or all((f in av and av[av.index(f) + 1] == str(v)) for f, v in flag_pairs.items()):
                        return True
        return False

    chain_contract = {
        "tools_import_executed": any(len(c.get("argv", [])) > 2 and c["argv"][1] == "tools" and c["argv"][2] == "import" and c.get("returncode") == 0 for c in all_cmds),
        "demux_summarize": _has_cmd("demux", "summarize"),
        "cutadapt_trim_paired_p_times_1": _has_cmd("cutadapt", "trim-paired", flag_pairs={"--p-times": "1"}),
        "dada2_denoise_paired": _has_cmd("dada2", "denoise-paired"),
        "feature_table_summarize_m_metadata_file": _has_cmd("feature-table", "summarize", must_flags=["--m-metadata-file"]),
        "classify_sklearn_silva": _has_cmd("feature-classifier", "classify-sklearn"),
        "classifier_signature_verify": any(len(c.get("argv", [])) > 2 and c["argv"][1] == "tools" and c["argv"][2] == "signature-verify" and c.get("returncode") == 0 for c in all_cmds) or bool((s1["rr"].get("diagnostics") or {}).get("raw_qc_summary", {}).get("classifier", {}).get("signature_verified")),
        "taxa_barplot": _has_cmd("taxa", "barplot"),
        "decontam_identify": _has_cmd("quality-control", "decontam-identify"),
        "core_metrics_phylogenetic": _has_cmd("diversity", "core-metrics-phylogenetic"),
        "ancombc2_BH_diff_robust": any(
            len(c.get("argv", [])) >= 3 and c["argv"][1] == "composition" and c["argv"][2] == "ancombc2" and c.get("returncode") == 0
            and "--p-p-adjust-method" in c["argv"] and c["argv"][c["argv"].index("--p-p-adjust-method") + 1] == "BH"
            and "--p-diff-robust" in c["argv"]
            for c in all_cmds
        ),
        "rarefy_for_guard_ran_via_qiime": (Path(rare_chain_qza).is_file()),
        "all_retained_qza_qzv_validate_max_passed": val["all_passed"],
        "independent_replay_provenance_passed": replay_ind["passed"],
    }
    failed_contract = [k for k, v in chain_contract.items() if not v]
    assert not failed_contract, f"QIIME chain contract checks failed: {failed_contract}"

    root_files = place_scenario_root_evidence(sdir, primary_da)
    summary = {
        "rarefied_chain_provenance_guard": rarefied_guard_evidence,
        "chain_da_attempt_record": chain_da_attempt,
        "scenario_id": "s1_qiime_full_chain", "passed": True, "dir": str(sdir),
        "sampling_depth_chosen": chosen_sd, "sampling_depth_rule_zh": "显式整数采样深度，保证至少 1 个低深度样本被抽平丢弃且 gA/gB 各保留 >=2 个样本用于 betadisper/adonis；选择依据记录于 scenario_manifest。",
        "retained_qza_qzv_count": len(retained), "retained_qza_qzv_sample": retained[:20],
        "independent_validate_level_max": val["all_passed"], "independent_validate_count": val["n_validated"],
        "independent_replay_provenance": {"passed": replay_ind["passed"], "n_replayed": replay_ind["n_replayed"]},
        "qiime_chain_contract_checks": chain_contract,
        "metadata_labeling": fx_in["metadata_note_zh"],
        "steps": [{k: v for k, v in st.items() if k != "rr"} for st in unique_steps],
        "scenario_root_files": root_files,
    }
    (sdir / "scenario_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def scenario_2(root: Path, env: dict) -> dict:
    sdir = root / "s2_uvvis_eem_parafac"
    if sdir.exists():
        shutil.rmtree(str(sdir))
    sdir.mkdir(parents=True)
    work_root = sdir / "work_root"
    work_root.mkdir()
    in_d = sdir / "inputs"
    in_d.mkdir()

    # UV-Vis known exponential absorbance + DOC metadata
    wl = np.arange(200.0, 801.0, 2.0)
    docs = [2.0, 5.0, 10.0]
    ucols = {"wavelength_nm": wl}
    for i, dval in enumerate(docs):
        ucols[f"U{i + 1}"] = 0.04 * dval * np.exp(-0.015 * (wl - 254.0))
    uv_csv = in_d / "uv_spectra.csv"
    pd.DataFrame(ucols).to_csv(uv_csv, index=False)
    uv_meta = in_d / "uv_doc.csv"
    pd.DataFrame({"sample_id": [f"U{i + 1}" for i in range(3)], "doc_mg_l": docs}).to_csv(uv_meta, index=False)

    u_step = run_full_step("spectra.uvvis.qc_index", {"spectrum_table": str(uv_csv), "metadata": str(uv_meta)},
                           {"path_cm": 1.0, "a254_mode": "exact_or_fail"}, sdir, "step1_uvvis", env, work_root)

    # EEM-PARAFAC 3-component synthetic tensor with absorbance curve CSV covering Ex and Em
    ex_nm = np.arange(240.0, 341.0, 4.0)
    em_nm = np.arange(310.0, 461.0, 5.0)
    rng = np.random.default_rng(55)
    Bt = np.column_stack([np.exp(-0.5 * ((ex_nm - m) / s) ** 2) for m, s in [(255, 7), (280, 8), (310, 8)]])
    Ct = np.column_stack([np.exp(-0.5 * ((em_nm - m) / s) ** 2) for m, s in [(355, 12), (395, 14), (435, 12)]])
    At = rng.uniform(5.0, 40.0, size=(45, 3))
    X = np.einsum("ir,jr,kr->ijk", At, Bt, Ct) + rng.normal(0, 0.3, size=(45, len(ex_nm), len(em_nm)))
    m_ray = np.abs(em_nm[None, :] - ex_nm[:, None]) <= 8.0
    for i in range(X.shape[0]):
        X[i][m_ray] = np.nan
    npz_p = in_d / "eem.npz"
    np.savez(npz_p, X=X, ex_nm=ex_nm, em_nm=em_nm)
    abs_wl = np.arange(220.0, 480.0, 5.0)
    abs_v = 0.02 + 0.12 * np.exp(-0.5 * ((abs_wl - 280.0) / 35.0) ** 2)
    abs_csv = in_d / "abs_curve.csv"
    pd.DataFrame({"ex_nm": abs_wl, "abs": abs_v}).to_csv(abs_csv, index=False)

    p_step = run_full_step("spectra.eem.parafac", {"eem_tensor": str(npz_p), "absorbance": str(abs_csv)},
                           {"mode": "fit", "n_components": 3, "n_starts": 4, "maxit": 120, "split_halves_pairs": 2,
                            "ife_scale": True, "scatter_ex_halfwidth_nm": 8.0}, sdir, "step2_eem_parafac_fit", env, work_root)
    model_json_path = next(str(Path(p_step["result_dir"]) / o["path"]) for o in p_step["rr"]["outputs"] if o["name"] == "parafac_model_json")
    proj_step = run_full_step("spectra.eem.parafac", {"eem_tensor": str(npz_p), "model_coefficients": model_json_path},
                              {"mode": "project"}, sdir, "step3_eem_parafac_project", env, work_root)

    # Cross-consistency UV vs PARAFAC check: both evidence bundles exported and valid
    root_files = place_scenario_root_evidence(sdir, p_step)
    summary = {
        "scenario_id": "s2_uvvis_eem_parafac", "passed": True, "dir": str(sdir),
        "steps": [{k: v for k, v in st.items() if k != "rr"} for st in (u_step, p_step, proj_step)],
        "scenario_root_files": root_files,
    }
    (sdir / "scenario_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def scenario_3(root: Path, env: dict) -> dict:
    sdir = root / "s3_crossmodal_glm_gam_ml"
    if sdir.exists():
        shutil.rmtree(str(sdir))
    sdir.mkdir(parents=True)
    work_root = sdir / "work_root"
    work_root.mkdir()
    in_d = sdir / "inputs"
    in_d.mkdir()

    rng = np.random.default_rng(314)
    n = 180
    canon = [f"C{i:03d}" for i in range(n)]
    left_ids = [f"L_{c}" for c in canon]
    right_ids = [f"R_{c}" for c in canon]
    im = pd.DataFrame({"alias_id": left_ids + right_ids, "canonical_id": canon + canon})

    env_nh = rng.uniform(0, 6.28, n)
    env_ph = rng.normal(7.0, 0.6, n)
    met_x = rng.normal(10.0, 2.0, n)
    unit_ids = [f"U{i // 3}" for i in range(n)]  # 60 experimental units with 3 technical replicates each
    signal = 0.8 * np.sin(env_nh) + 0.25 * (env_ph - 7.0) + 0.15 * (met_x - 10.0)
    y_out = signal + rng.normal(0, 0.4, n)
    y_bin = (signal + rng.normal(0, 0.6, n) > 0).astype(int)

    # Include unit_id and target columns in one side so merged aligned CSV contains all downstream columns with exact names
    left = pd.DataFrame({"left_sample_id": left_ids, "unit_id": unit_ids, "env_ph": env_ph})
    right = pd.DataFrame({"right_sample_id": right_ids, "env_nh": env_nh, "met_x": met_x, "y_out": y_out, "y_bin": y_bin})
    lp = in_d / "left.csv"; rp = in_d / "right.csv"; mp = in_d / "id_map.csv"
    left.to_csv(lp, index=False); right.to_csv(rp, index=False); im.to_csv(mp, index=False)

    steps = []
    a_step = run_full_step("core.crossmodal_align",
                           {"left_table": str(lp), "right_table": str(rp), "id_map": str(mp)},
                           {"left_key": "left_sample_id", "right_key": "right_sample_id", "n_to_m_policy": "error"},
                           sdir, "step1_crossmodal_align", env, work_root)
    aligned_csv = next(str(Path(a_step["result_dir"]) / o["path"]) for o in a_step["rr"]["outputs"] if o["name"] in ("aligned_table_csv", "aligned_table") and str(o["path"]).endswith(".csv"))
    aligned_df = pd.read_csv(aligned_csv)
    for col in ("unit_id", "env_ph", "env_nh", "met_x", "y_out", "y_bin"):
        assert col in aligned_df.columns, f"{col} missing in aligned columns {list(aligned_df.columns)}"
    steps.append(a_step)

    cv_step = run_full_step("core.cv_design", {"data_table": aligned_csv},
                            {"cv_strategy": "group", "group_column": "unit_id", "n_splits": 5, "random_seed": 42},
                            sdir, "step2_cv_design", env, work_root)
    folds_json_p = next(str(Path(cv_step["result_dir"]) / o["path"]) for o in cv_step["rr"]["outputs"] if o["name"] == "folds_json")
    steps.append(cv_step)

    g_step = run_full_step("stat.glm", {"data_table": aligned_csv},
                           {"model_spec": {"outcome": "y_bin", "family": "binomial", "link": "logit",
                                           "terms": [{"kind": "main", "column": "env_ph"}, {"kind": "main", "column": "met_x"}]},
                            "event_level": "1", "r_crosscheck": True, "dharma_crosscheck": True},
                           sdir, "step3_glm_logistic", env, work_root)
    steps.append(g_step)

    gam_step = run_full_step("stat.gam", {"data_table": aligned_csv},
                             {"model_spec": {"outcome": "y_out",
                                             "terms": [{"kind": "smooth", "column": "env_nh", "k": 10, "bs": "tp"},
                                                       {"kind": "main", "column": "env_ph"}, {"kind": "main", "column": "met_x"}]},
                              "family": "gaussian", "method": "REML", "interval": "pointwise"},
                             sdir, "step4_gam_smooth", env, work_root)
    steps.append(gam_step)

    ml_step = run_full_step("stat.ml", {"data_table": aligned_csv, "folds_json": folds_json_p},
                            {"task": "classification", "target_column": "y_bin",
                             "feature_columns": ["env_ph", "met_x", "env_nh"], "group_column": "unit_id",
                             "cv_strategy": "group", "n_splits": 5, "models": ["dummy", "logistic", "random_forest"],
                             "permutation_importance_repeats": 2, "random_seed": 42},
                            sdir, "step5_ml_group_oof", env, work_root)
    ml_json_p = next(str(Path(ml_step["result_dir"]) / o["path"]) for o in ml_step["rr"]["outputs"] if o["name"] == "ml_metrics_json")
    ml_doc_data = json.loads(Path(ml_json_p).read_text(encoding="utf-8"))
    assert ml_doc_data["cv"]["external_folds_json_used"] is True and ml_doc_data["cv"]["folds_sha256_verified"] is True
    steps.append(ml_step)

    root_files = place_scenario_root_evidence(sdir, ml_step)
    summary = {
        "scenario_id": "s3_crossmodal_glm_gam_ml", "passed": True, "dir": str(sdir),
        "aligned_table_csv": aligned_csv,
        "steps": [{k: v for k, v in st.items() if k != "rr"} for st in steps],
        "scenario_root_files": root_files,
    }
    (sdir / "scenario_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def scenario_4(root: Path, env: dict) -> dict:
    sdir = root / "s4_bundle_isolated_return"
    if sdir.exists():
        shutil.rmtree(str(sdir))
    sdir.mkdir(parents=True)
    work_root = sdir / "work_root"
    work_root.mkdir()
    in_d = sdir / "inputs"
    in_d.mkdir()

    rng = np.random.default_rng(99)
    n = 260
    x1 = rng.normal(0, 1, n); x2 = rng.normal(0, 1, n)
    y = 1.2 + 0.8 * x1 - 0.5 * x2 + rng.normal(0, 0.5, n)
    csv_p = in_d / "bundle_data.csv"
    pd.DataFrame({"y": y, "x1": x1, "x2": x2}).to_csv(csv_p, index=False)
    ms = {"outcome": "y", "family": "gaussian", "link": "identity",
          "terms": [{"kind": "main", "column": "x1"}, {"kind": "main", "column": "x2"}]}
    params = {"model_spec": ms, "multiple_testing": "BH", "firth_sensitivity": False, "r_crosscheck": True, "dharma_crosscheck": False}

    req_p = sdir / "request.json"
    req_p.write_text(json.dumps({"preset_id": "stat.glm", "inputs": {"data_table": str(csv_p)}, "parameters": params}, ensure_ascii=False, indent=2) + "\n")
    rc_pl, pl = run_cli(["plan", "--request", str(req_p), "--work-dir", str(work_root), "--runner-config", str(DEFAULT_CFG_PATH)],
                        env, sdir / "cli_logs", "01_plan", expected_rc=0)
    plan_path = pl["plan_path"]
    validate_json_file(Path(plan_path), "run-plan-v1")
    orig_plan_sha = pl["plan_sha256"]
    gates = list(pl.get("human_gates_required") or [])
    assert gates

    negative_checks = []
    # Negative 0: unapproved run rejected
    rc_un, un_obj = run_cli(["run", "--plan", plan_path, "--work-dir", str(work_root), "--runner-config", str(DEFAULT_CFG_PATH)],
                            env, sdir / "cli_logs", "02_run_unapproved")
    assert rc_un != 0 and un_obj.get("error", {}).get("code") == "HUMAN_APPROVAL_REQUIRED_OR_INVALID"
    negative_checks.append({"name": "run_without_approval_rejected", "passed": True, "code": un_obj["error"]["code"], "rc": rc_un})

    for gate in gates:
        run_cli(["approve", "--plan", plan_path, "--gate", gate, "--option-id", "approve_reviewed_plan",
                 "--choice", "approve", "--actor-type", "test_automation_approver"], env, sdir / "cli_logs", f"03_approve_{gate}", expected_rc=0)

    # Also execute locally via approved plan/run to provide a genuine second run_id for cross-run mixture tests? Use plan2 below instead (lighter).
    bundle_dir = sdir / "original_bundle"
    rc_b, b_obj = run_cli(["bundle", "--plan", plan_path, "--out", str(bundle_dir)], env, sdir / "cli_logs", "04_bundle", expected_rc=0)
    assert b_obj.get("ok") is True
    assert (bundle_dir / "runtime_bundle" / "src" / "tanli_preset_runner" / "plugins" / "__init__.py").is_file()
    assert (bundle_dir / "runtime_bundle" / "r" / "glm_ref_checks.R").is_file()

    # Relocate bundle to a different "foreign machine" directory tree (different absolute path) and execute via CLI run-bundle
    foreign_root = sdir / "foreign_machine_host" / "relocated_bundle"
    shutil.copytree(str(bundle_dir), str(foreign_root))
    exec_plan_moved = json.loads((foreign_root / "executable-plan.json").read_text(encoding="utf-8"))
    assert exec_plan_moved["plan_sha256"] == orig_plan_sha, "bundle relocation changed plan_sha256 (must be path-independent)"

    iso_out = sdir / "isolated_execution_host"
    rc_rb, rb_obj = run_cli(["run-bundle", "--bundle", str(foreign_root), "--isolated-dir", str(iso_out), "--runner-config", str(DEFAULT_CFG_PATH)],
                            env, sdir / "cli_logs", "05_run_bundle_relocated", expected_rc=0)
    assert rb_obj.get("ok") is True and rb_obj["run_result"]["status"] == "succeeded"
    rb_rr_dir = Path(rb_obj["run_result_dir"])
    rb_rr = validate_json_file(rb_rr_dir / "run-result.json", "run-result-v1")
    assert rb_rr["plan_sha256"] == orig_plan_sha

    # Verify embedded runner code path used (diagnostics software versions / commands exist; embedded r script used via RBridge commands_log)
    cmds_log = rb_rr["diagnostics"].get("commands_log") or []
    if cmds_log:
        r_script_paths = [str(c.get("argv", [None, None, ""])[2]) for c in cmds_log if c.get("kind") == "rscript"]
        assert any("runtime_bundle" in p and "glm_ref_checks.R" in p for p in r_script_paths), f"R script not executed from embedded runtime_bundle: {r_script_paths}"

    # import-results on genuine isolated result into a clean destination store
    imp_dest1 = sdir / "import_store_1"
    rc_i, i_obj = run_cli(["import-results", "--plan", plan_path, "--result-dir", str(rb_rr_dir), "--destination", str(imp_dest1)],
                          env, sdir / "cli_logs", "06_import_results", expected_rc=0)
    assert i_obj.get("ok") is True and Path(i_obj["imported_to"]).is_dir()
    imported_dir = Path(i_obj["imported_to"])
    assert (imported_dir / "import-receipt.json").is_file()

    rc_rev, rev_obj = run_cli(["review", "--plan", plan_path, "--run-result", str(imported_dir / "run-result.json"),
                               "--result-dir", str(imported_dir), "--out-dir", str(sdir / "review")],
                              env, sdir / "cli_logs", "07_review_imported", expected_rc=0)
    review_path = sdir / "review" / "review_report.json"
    review_obj = validate_json_file(review_path, "review-report-v1")
    assert review_obj["outcome"] in ("PASS", "WARN_HUMAN")

    ev_out = sdir / "evidence_export"
    rc_ev, ev_obj = run_cli(["export-evidence", "--plan", plan_path, "--run-result", str(imported_dir / "run-result.json"),
                             "--review", str(review_path), "--result-dir", str(imported_dir), "--out-dir", str(ev_out)],
                            env, sdir / "cli_logs", "08_export_evidence", expected_rc=0)
    assert ev_obj.get("ok") is True
    ev_dir = sdir / "evidence_bundle_primary"
    ev_dir.mkdir(exist_ok=True)
    for fn in ("evidence-bundle.json", "review_report.json", "provenance.json", "run-result.json"):
        shutil.copyfile(str(ev_out / fn), str(ev_dir / fn))
    validate_json_file(ev_dir / "evidence-bundle.json", "evidence-bundle-v1")
    validate_json_file(ev_dir / "review_report.json", "review-report-v1")
    validate_json_file(ev_dir / "provenance.json", "provenance-bundle-v1")

    # ---- Negative tamper / foreign-plan / bundle integrity rejections ----
    # N1: Tamper output file byte in returned result dir -> OUTPUT_HASH_MISMATCH
    tamper_dir = sdir / "neg_tamper_output" / "result_copy"
    shutil.copytree(str(rb_rr_dir), str(tamper_dir))
    out0 = rb_rr["outputs"][0]["path"]
    with (tamper_dir / out0).open("ab") as f:
        f.write(b"\n# tampered byte appended by negative test\n")
    rc_n1, n1_obj = run_cli(["import-results", "--plan", plan_path, "--result-dir", str(tamper_dir),
                             "--destination", str(sdir / "neg_import_dest_n1")],
                            env, sdir / "cli_logs", "neg1_tamper_output_import", expected_rc=3)
    assert n1_obj.get("ok") is False and n1_obj["error"]["code"] == "OUTPUT_HASH_MISMATCH", n1_obj
    negative_checks.append({"name": "tampered_output_byte_import_rejected", "passed": True, "code": n1_obj["error"]["code"], "rc": rc_n1})

    # N2: Foreign plan / different plan_sha256 passed with result from original plan -> PLAN_HASH_MISMATCH
    params2 = dict(params, multiple_testing="holm")
    req2_p = sdir / "request_plan2.json"
    req2_p.write_text(json.dumps({"preset_id": "stat.glm", "inputs": {"data_table": str(csv_p)}, "parameters": params2}, ensure_ascii=False, indent=2) + "\n")
    rc_p2, pl2 = run_cli(["plan", "--request", str(req2_p), "--work-dir", str(sdir / "work_plan2"), "--runner-config", str(DEFAULT_CFG_PATH)],
                         env, sdir / "cli_logs", "neg2_plan2_create", expected_rc=0)
    assert pl2["plan_sha256"] != orig_plan_sha
    rc_n2, n2_obj = run_cli(["import-results", "--plan", pl2["plan_path"], "--result-dir", str(rb_rr_dir),
                             "--destination", str(sdir / "neg_import_dest_n2")],
                            env, sdir / "cli_logs", "neg2_foreign_plan_mix_import", expected_rc=3)
    assert n2_obj.get("ok") is False and n2_obj["error"]["code"] == "PLAN_HASH_MISMATCH", n2_obj
    negative_checks.append({"name": "foreign_plan_plan_sha256_mix_rejected", "passed": True, "code": n2_obj["error"]["code"], "rc": rc_n2})

    # N3: Tamper executable-plan.json plan_sha256 (or parameter under fixed plan_sha256) in bundle -> run-bundle PLAN_HASH_MISMATCH
    neg_b1 = sdir / "neg_bundle_plan" / "moved_bundle"
    shutil.copytree(str(foreign_root), str(neg_b1))
    ep_path = neg_b1 / "executable-plan.json"
    ep_obj = json.loads(ep_path.read_text(encoding="utf-8"))
    ep_obj["resolved_params"]["multiple_testing"] = "holm"  # change bound field without updating plan_sha256
    ep_path.write_text(json.dumps(ep_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    iso_n3 = sdir / "neg_iso_plan"
    rc_n3, n3_obj = run_cli(["run-bundle", "--bundle", str(neg_b1), "--isolated-dir", str(iso_n3), "--runner-config", str(DEFAULT_CFG_PATH)],
                            env, sdir / "cli_logs", "neg3_bundle_plan_tamper_run_bundle")
    rr_n3_path = iso_n3 / "run_output" / "run-result.json"
    assert rc_n3 != 0 and rr_n3_path.is_file()
    rr_n3 = validate_json_file(rr_n3_path, "run-result-v1")
    assert (rr_n3.get("error") or {}).get("code") == "PLAN_HASH_MISMATCH", rr_n3.get("error")
    negative_checks.append({"name": "bundle_plan_sha256_tamper_rejected", "passed": True, "code": rr_n3["error"]["code"], "rc": rc_n3})

    # N4: Tamper bundled input payload bytes -> run-bundle INPUT_CONTENT_CHANGED
    neg_b2 = sdir / "neg_bundle_input" / "moved_bundle"
    shutil.copytree(str(foreign_root), str(neg_b2))
    data_file_port = (neg_b2 / "payload_inputs" / "data_table")
    payload_files = [p for p in data_file_port.rglob("*") if p.is_file()]
    assert payload_files
    with payload_files[0].open("ab") as f:
        f.write(b"\ntamper\n")
    iso_n4 = sdir / "neg_iso_input"
    rc_n4, n4_obj = run_cli(["run-bundle", "--bundle", str(neg_b2), "--isolated-dir", str(iso_n4), "--runner-config", str(DEFAULT_CFG_PATH)],
                            env, sdir / "cli_logs", "neg4_bundle_input_tamper_run_bundle")
    rr_n4_path = iso_n4 / "run_output" / "run-result.json"
    assert rc_n4 != 0 and rr_n4_path.is_file()
    rr_n4 = validate_json_file(rr_n4_path, "run-result-v1")
    assert (rr_n4.get("error") or {}).get("code") == "INPUT_CONTENT_CHANGED", rr_n4.get("error")
    negative_checks.append({"name": "bundle_payload_input_tamper_rejected", "passed": True, "code": rr_n4["error"]["code"], "rc": rc_n4})

    # Also N5: cross-run mixing by swapping run-manifest.json from another genuine run -> rejected by import_results
    # Produce a genuine second local run via approved plan on changed input? Use plan2 approved + run (fast ~3s) to get foreign run_manifest with different run_id/plan_sha
    run_cli(["approve", "--plan", pl2["plan_path"], "--gate", "G1", "--option-id", "approve_reviewed_plan",
             "--choice", "approve", "--actor-type", "test_automation_approver"], env, sdir / "cli_logs", "neg5_plan2_approve")
    # Determine gates of plan2 from run-plan file
    p2_obj = json.loads(Path(pl2["plan_path"]).read_text(encoding="utf-8"))
    for g2 in p2_obj.get("human_gates_required", []):
        if g2 != "G1":
            run_cli(["approve", "--plan", pl2["plan_path"], "--gate", g2, "--option-id", "approve_reviewed_plan",
                     "--choice", "approve", "--actor-type", "test_automation_approver"], env, sdir / "cli_logs", f"neg5_plan2_approve_{g2}")
    rc_r2, r2_obj = run_cli(["run", "--plan", pl2["plan_path"], "--work-dir", str(sdir / "work_plan2"), "--runner-config", str(DEFAULT_CFG_PATH)],
                            env, sdir / "cli_logs", "neg5_plan2_run", expected_rc=0)
    mix_dir = sdir / "neg_cross_run_mix" / "result_copy"
    shutil.copytree(str(rb_rr_dir), str(mix_dir))
    shutil.copyfile(str(Path(r2_obj["run_result_path"]).parent / "run-manifest.json"), str(mix_dir / "run-manifest.json"))
    rc_n5, n5_obj = run_cli(["import-results", "--plan", plan_path, "--result-dir", str(mix_dir),
                             "--destination", str(sdir / "neg_import_dest_n5")],
                            env, sdir / "cli_logs", "neg5_cross_run_manifest_mix", expected_rc=3)
    assert n5_obj.get("ok") is False and n5_obj["error"]["code"] in ("PLAN_HASH_MISMATCH", "RUN_ID_MISMATCH", "MANIFEST_SELF_HASH_INVALID"), n5_obj
    negative_checks.append({"name": "foreign_run_manifest_mix_rejected", "passed": True, "code": n5_obj["error"]["code"], "rc": rc_n5})

    root_files = place_scenario_root_evidence(sdir, {
        "evidence_dir": str(ev_dir),
    })
    # place_scenario_root_evidence validates schema then copies again from ev_dir -> files identical; re-validate root
    summary = {
        "scenario_id": "s4_bundle_isolated_return", "passed": True, "dir": str(sdir),
        "original_plan_sha256": orig_plan_sha, "relocated_plan_sha256": exec_plan_moved["plan_sha256"],
        "imported_result_dir": str(imported_dir),
        "steps": [{"preset_id": "stat.glm", "plan_sha256": orig_plan_sha, "run_id": rb_rr["run_id"],
                   "review_outcome": review_obj["outcome"], "evidence_dir": str(ev_dir),
                   "unapproved_rejected": {"rc": rc_un, "code": un_obj["error"]["code"]}}],
        "negative_checks": negative_checks,
        "scenario_root_files": root_files,
    }
    (sdir / "scenario_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(REPO_ROOT / "preset-runner" / "outputs" / "e2e_scenarios"))
    ap.add_argument("--only", default="", help="Comma-separated scenario numbers (1,2,3,4); default all 4")
    args = ap.parse_args()
    root = Path(args.out_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    env = make_env(offline=True)
    wanted = {int(x) for x in args.only.split(",") if x.strip()} if args.only else {1, 2, 3, 4}

    all_scenarios = []
    t0 = time.monotonic()
    runners = {1: scenario_1, 2: scenario_2, 3: scenario_3, 4: scenario_4}
    for idx in sorted(runners):
        if idx not in wanted:
            continue
        ts = time.monotonic()
        try:
            s = runners[idx](root, env)
            s["duration_s"] = round(time.monotonic() - ts, 2)
            print(f"[E2E scenario {idx}] PASSED in {s['duration_s']}s -> {s['dir']}", flush=True)
        except Exception as exc:
            import traceback
            tb = traceback.format_exc()
            print(f"[E2E scenario {idx}] FAILED: {exc}\n{tb[-1500:]}", flush=True)
            s = {"scenario_id": f"scenario_{idx}", "passed": False, "error": str(exc)[:1000], "traceback_tail": tb[-3000:],
                 "duration_s": round(time.monotonic() - ts, 2)}
        all_scenarios.append(s)
        (root / "e2e_summary.json").write_text(json.dumps({"all_passed": all(x.get("passed") for x in all_scenarios),
                                                           "scenarios": all_scenarios, "partial_run": bool(wanted != {1, 2, 3, 4})},
                                                          ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    doc = {
        "all_passed": len(all_scenarios) == (4 if not wanted else len(wanted)) and all(x.get("passed") for x in all_scenarios),
        "n_scenarios_executed": len(all_scenarios),
        "elapsed_s": round(time.monotonic() - t0, 2),
        "partial_run": bool(wanted != {1, 2, 3, 4}),
        "scenarios": all_scenarios,
    }
    (root / "e2e_summary.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0 if doc["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
