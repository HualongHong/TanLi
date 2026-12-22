from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import catalog_store
import policy
import result_importer
import review as review_mod
from bundles import create_portable_bundle
from canonical import canonical_dumps, canonical_sha256, utc_now_iso, with_self_hash
from contracts import assert_valid, load_manifest, load_schema
from decisions import compute_plan_hash
from evidence import EvidenceExportError, export_evidence, safe_csv_cell, write_safe_csv
from plan_builder import build_run_plan
from preflight import _batch_group_design_rank, run_preflight

SKILL = Path(__file__).resolve().parents[1]
CLI = SKILL / "src" / "preset_cli.py"


def _write_csv(path: Path, header, rows):
    lines = [",".join(header)] + [",".join(str(c) for c in r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def _make_pass_run_result(plan, result_dir: Path, extra_diag=None):
    result_dir.mkdir(parents=True, exist_ok=True)
    out_csv = result_dir / "out.csv"
    out_csv.write_text("metric,value\na,1.0\n", encoding="utf-8")
    import hashlib
    out_sha = hashlib.sha256(out_csv.read_bytes()).hexdigest()
    diag = {
        "postchecks": [{"code": "pc1", "status": "PASS"}],
        "assumptions": {"passed": ["linearity_ok"], "failed": [], "not_evaluable": []},
        "n_observations": 60,
        "n_experimental_units": 12,
        "candidate_claims": [{"claim_id": "c1", "text_zh": "样本间指标存在差异（关联性描述）", "confidence": "moderate", "claim_type": "associational", "limitations_zh": "需外部验证"}],
        "method_facts": {"executed_steps": ["读取输入表", "运行预设插件"], "software_versions": {"python": "3.12"}, "exclusions": {}},
    }
    if extra_diag:
        diag.update(extra_diag)
    rr = {
        "schema_version": "run-result/v1",
        "run_id": plan["run_id"],
        "plan_id": plan["plan_id"],
        "plan_sha256": plan["plan_sha256"],
        "preset_id": plan["preset_id"],
        "status": "succeeded",
        "started_at": utc_now_iso(),
        "finished_at": utc_now_iso(),
        "exit_code": 0,
        "outputs": [{"name": "table", "path": "out.csv", "sha256": out_sha, "size_bytes": out_csv.stat().st_size}],
        "metrics": [],
        "diagnostics": diag,
        "provenance_ref": "provenance.json",
        "sensitivity_consistency": "not_applicable",
    }
    rr = with_self_hash(rr, "result_sha256")
    (result_dir / "run-result.json").write_text(json.dumps(rr, ensure_ascii=False, indent=2), encoding="utf-8")
    rm = with_self_hash({
        "schema_version": "run-manifest/v1",
        "run_id": plan["run_id"],
        "plan_id": plan["plan_id"],
        "plan_sha256": plan["plan_sha256"],
        "input_hashes": plan["input_hashes"],
        "files": [{"rel_path": "out.csv", "sha256": out_sha, "size_bytes": out_csv.stat().st_size}],
        "created_at": utc_now_iso(),
    }, "manifest_sha256")
    (result_dir / "run-manifest.json").write_text(json.dumps(rm, ensure_ascii=False, indent=2), encoding="utf-8")
    return rr


def test_policy_tombstone_noncommercial_g3_and_coordinate_generalization():
    p1 = policy.evaluate_policy("external_llm_disclosure", {"classification": "unpublished", "redistribution_policy": "unknown"})
    assert p1["decision"] == "DENY"
    p2 = policy.evaluate_policy("external_llm_disclosure", {"classification": "unpublished", "human_g3_external_disclosure_approved": True})
    assert p2["decision"] == "ALLOW_WITH_CONDITIONS"
    p3 = policy.evaluate_policy("redistribute_source_snapshot", {"redistribution_policy": "noncommercial_only"})
    assert p3["decision"] == "ALLOW_WITH_CONDITIONS" and "noncommercial_use_only" in p3["conditions"]
    p4 = policy.evaluate_policy("run_local_step", {"tombstoned": True})
    assert p4["decision"] == "DENY" and p4["code"] == "SOURCE_WITHDRAWN_TOMBSTONE"
    p5 = policy.evaluate_policy("run_model", {"untrusted_pickle_request": True, "signature_verified": False})
    assert p5["decision"] == "DENY"

    g = policy.generalize_coordinates([{"lat": 31.23456, "lon": 121.65432}], grid_deg=0.5)
    assert g[0]["lat_generalized"] != 31.23456 and g[0]["lon_generalized"] != 121.65432
    sup = policy.suppress_small_cells([{"g": "A", "v": 1}] * 6 + [{"g": "B", "v": 2}] * 2, ["g"], min_cell_n=5)
    assert sup["n_kept_rows"] == 6 and sup["suppressed_row_count"] == 2
    assert "heuristic" in sup["rule_source"]


def test_preflight_design_rank_matches_matrix_algebra():
    # 平衡设计：二部图连通 → 满秩 1+(ng-1)+(nb-1)
    balanced = [{"group": g, "batch": b} for g in ("A", "B") for b in ("b1", "b2")]
    rank, ng, nb, expected = _batch_group_design_rank(balanced, "group", "batch")
    assert (rank, ng, nb, expected) == (3, 2, 2, 3)

    # 嵌套混杂：A 只在 b1、B 只在 b2 → 两个连通分量 → 秩亏 1
    nested = [{"group": "A", "batch": "b1"}] * 3 + [{"group": "B", "batch": "b2"}] * 3
    rank, ng, nb, expected = _batch_group_design_rank(nested, "group", "batch")
    assert (rank, ng, nb, expected) == (2, 2, 2, 3)

    # 三簇块对角：3 组 × 6 批，仅簇内成对 → 3 个连通分量，秩 = (3+6) - 3
    clustered = []
    for i in (1, 2, 3):
        clustered += [{"group": f"G{i}", "batch": f"b{i}"}] * 4
        clustered += [{"group": f"G{i}", "batch": f"c{i}"}] * 2
    rank, ng, nb, expected = _batch_group_design_rank(clustered, "group", "batch")
    assert (rank, ng, nb, expected) == (6, 3, 6, 8)

    # 空值行被跳过；单组/单批的退化分支保持既有返回语义
    sparse = [{"group": "", "batch": "b1"}, {"group": "A", "batch": ""}]
    assert _batch_group_design_rank(sparse, "group", "batch") == (0, 0, 0, 0)


def test_sqlite_cas_tombstone_transitive_lineage(tmp_path):
    store = str(tmp_path / "store")
    snap = {
        "snapshot_id": "snap1", "source_id": "src1", "connector_id": "source.ena.metadata",
        "items_sha256": canonical_sha256([{"id": "SRR1"}]), "item_count": 1, "retrieved_at": utc_now_iso(),
    }
    catalog_store.register_snapshot(store, snap, [{"id": "SRR1"}])
    catalog_store.register_run(store, "run1", "p1", "succeeded", utc_now_iso(), input_refs=["snap1"], input_types=["snapshot"])
    catalog_store.register_run(store, "run2_downstream", "p2", "succeeded", utc_now_iso(), input_refs=["run1"], input_types=["run"])
    catalog_store.register_run(store, "run_unrelated", "p3", "succeeded", utc_now_iso(), input_refs=["other_snap"], input_types=["snapshot"])
    tomb = catalog_store.add_tombstone(store, "snap1", "上游数据撤回", utc_now_iso())
    assert set(tomb["impacted_run_ids"]) == {"run1", "run2_downstream"}
    got = catalog_store.get_snapshot(store, "snap1")
    assert got["tombstoned"] is True

    # Immutable snapshot conflict
    with pytest.raises(catalog_store.CatalogStoreError):
        catalog_store.register_snapshot(store, {**snap, "items_sha256": canonical_sha256([{"id": "OTHER"}])}, [{"id": "OTHER"}])


def test_preflight_domain_redlines_and_uncertified_params(tmp_path):
    mcsv = _write_csv(tmp_path / "meta.csv", ["sample-id", "batch", "group"], [["s1", "b1", "A"], ["s2", "b1", "B"], ["s3", "b2", "A"], ["s4", "b2", "B"]])
    # batch x group perfectly nested: A in b1, B in b2 -> confounded
    mconf = _write_csv(tmp_path / "conf.csv", ["batch", "group"], [["b1", "A"], ["b1", "A"], ["b2", "B"], ["b2", "B"]])
    r_conf = run_preflight("ms.lcms.untargeted_preprocess", {"mzml_files_dir": str(tmp_path)}, {"ppm": 5.0, "peakwidth": [5.0, 30.0]}, metadata_files=[mconf])
    assert any(b["code"] == "BATCH_GROUP_CONFOUNDED" for b in r_conf["blocks"])

    r_ok_meta = run_preflight("ms.lcms.untargeted_preprocess", {"mzml_files_dir": str(tmp_path)}, {"ppm": 5.0, "peakwidth": [5.0, 30.0]}, metadata_files=[mcsv])
    assert not any(b["code"] == "BATCH_GROUP_CONFOUNDED" for b in r_ok_meta["blocks"])

    # Missing ppm required
    r_ppm = run_preflight("ms.lcms.untargeted_preprocess", {"mzml_files_dir": str(tmp_path)}, {"peakwidth": [5, 30]})
    assert any(b["code"] == "MISSING_REQUIRED_PARAMETER" for b in r_ppm["blocks"])

    # feature_qc decontam control missing
    mnc = _write_csv(tmp_path / "nc.csv", ["sample-id", "dna_concentration"], [["s1", "1.0"], ["s2", "2.0"]])
    rf = run_preflight("seq.amplicon.feature_qc", {"table": str(mnc)}, {"decontam_method": "prevalence"}, metadata_files=[mnc])
    assert any(b["code"] == "DECONTAM_CONTROL_MISSING" for b in rf["blocks"])
    rf2 = run_preflight("seq.amplicon.feature_qc", {"table": str(mnc)}, {"split_column": "batch"})
    assert any(b["code"] == "UNSUPPORTED_PARAMETER" for b in rf2["blocks"])

    # diff_abund redlines
    r_tilde = run_preflight("seq.amplicon.diff_abund", {"table": str(mnc), "metadata": str(mnc)}, {"target_contrast": {"variable": "decontam_method"}, "fixed_effects_formula": "~ group"})
    codes = [b["code"] for b in r_tilde["blocks"]]
    assert "FORMULA_TILDE_FORBIDDEN" in codes
    r_sz = run_preflight("seq.amplicon.diff_abund", {"table": str(mnc), "metadata": str(mnc)}, {"target_contrast": {"variable": "decontam_method"}, "structural_zeros": True})
    assert any(b["code"] == "ANCOMBC2_GROUP_REQUIRED_FOR_STRUCTURAL_ZEROS" for b in r_sz["blocks"])
    r_unk = run_preflight("core.ingest_profile", {"data_file": str(mnc)}, {"nonexistent_param_xyz": 1})
    assert any(b["code"] == "UNKNOWN_PARAMETER" for b in r_unk["blocks"])

    # diversity sampling_depth required and sepp uncertified
    rd = run_preflight("seq.amplicon.diversity", {}, {"sepp_reference": "ref.qza"})
    rdc = [b["code"] for b in rd["blocks"]]
    assert "SAMPLING_DEPTH_INVALID" in rdc and "UNSUPPORTED_PARAMETER" in rdc

    # gam simultaneous interval rejected
    rg = run_preflight("stat.gam", {"data_table": str(mnc)}, {"model_spec": {"outcome": "x", "terms": [{"kind": "smooth", "column": "y", "k": 5}]}, "interval": "simultaneous"})
    assert any(b["code"] == "UNSUPPORTED_PARAMETER" for b in rg["blocks"])

    # piecewise cycle rejected
    rp = run_preflight("stat.sem.piecewise", {"data_table": str(mnc)}, {"piecewise_spec": {"local_models": [{"response": "a", "predictors": ["b"]}, {"response": "b", "predictors": ["a"]}]}})
    assert any(b["code"] == "RECIPROCAL_LOOP_UNSUPPORTED" for b in rp["blocks"])

    # raw_qc primers_already_removed adds G2; trim_left >= trunc_len blocked
    rr1 = run_preflight("seq.amplicon.raw_qc_denoise", {"fastq_dir": str(tmp_path)}, {"primer_mode": "primers_already_removed", "trim_left_f": 50, "trunc_len_f": 40})
    rr1c = [b["code"] for b in rr1["blocks"]]
    assert "TRIM_LEFT_GE_TRUNC_LEN" in rr1c and "G2" in rr1["human_gates_required"]


def test_rarefied_qza_provenance_blocked_by_preflight(tmp_path):
    import hashlib, zipfile
    uid = "12345678-1234-1234-1234-123456789012"
    rare_qza = tmp_path / "rarefied.qza"
    data = b"rare-table"
    with zipfile.ZipFile(str(rare_qza), "w") as zf:
        zf.writestr(f"{uid}/metadata.yaml", f"uuid: {uid}\ntype: FeatureTable[Frequency]\nformat: BIOMV210Format\n")
        zf.writestr(f"{uid}/data/table.biom", data)
        zf.writestr(f"{uid}/checksums.md5", f"{hashlib.md5(data).hexdigest()}  data/table.biom\n")
        zf.writestr(f"{uid}/provenance/action/action.yaml", "plugin: q2-diversity\naction: rarefy\n")
    meta = _write_csv(tmp_path / "m.csv", ["sample-id", "group"], [["s1", "A"], ["s2", "B"], ["s3", "A"], ["s4", "B"]])
    r = run_preflight("seq.amplicon.diff_abund", {"table": str(rare_qza), "metadata": meta},
                      {"target_contrast": {"variable": "group", "level": "B", "reference_level": "A"}})
    assert any(b["code"] == "RAREFIED_TABLE_FOR_DA" for b in r["blocks"]), r["blocks"]

    # Also test QIIME-native nested action.yaml layout with !ref plugin tag and rarefy at child indent
    nested_qza = tmp_path / "rarefied_nested.qza"
    with zipfile.ZipFile(str(nested_qza), "w") as zf:
        zf.writestr(f"{uid}/metadata.yaml", f"uuid: {uid}\ntype: FeatureTable[Frequency]\nformat: BIOMV210DirFmt\n")
        zf.writestr(f"{uid}/data/table.biom", data)
        zf.writestr(f"{uid}/checksums.md5", f"{hashlib.md5(data).hexdigest()}  data/table.biom\n")
        zf.writestr(f"{uid}/provenance/action/action.yaml",
                    "action:\n    type: method\n    plugin: !ref 'environment:plugins:feature-table'\n    action: rarefy\ntransformers:\n    inputs: {}\n")
    r_nested = run_preflight("seq.amplicon.diff_abund", {"table": str(nested_qza), "metadata": meta},
                             {"target_contrast": {"variable": "group", "level": "B", "reference_level": "A"}})
    assert any(b["code"] == "RAREFIED_TABLE_FOR_DA" for b in r_nested["blocks"]), r_nested["blocks"]


def test_plan_approval_toctou_gates_before_runner_runs(tmp_path):
    csv_path = _write_csv(tmp_path / "d.csv", ["sample_id", "x"], [["s1", "1.2"], ["s2", "2.3"], ["s3", "3.4"]])
    work = tmp_path / "work"
    work.mkdir()
    req = {"preset_id": "core.ingest_profile", "inputs": {"data_file": csv_path}, "parameters": {}}
    req_p = tmp_path / "req.json"
    req_p.write_text(json.dumps(req), encoding="utf-8")

    p_plan = subprocess.run([sys.executable, "-B", str(CLI), "plan", "--request", str(req_p), "--work-dir", str(work)],
                            cwd="/tmp", capture_output=True, text=True, timeout=60)
    assert p_plan.returncode == 0, p_plan.stdout + p_plan.stderr
    po = json.loads(p_plan.stdout)
    plan_path = po["plan_path"]
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    assert compute_plan_hash(plan) == plan["plan_sha256"]
    assert_valid(plan, load_schema("run-plan-v1"))

    # Run WITHOUT approval -> refused with HUMAN_APPROVAL_REQUIRED_OR_INVALID (before touching runner)
    p_run0 = subprocess.run([sys.executable, "-B", str(CLI), "run", "--plan", plan_path, "--work-dir", str(work)],
                            cwd="/tmp", capture_output=True, text=True, timeout=60)
    assert p_run0.returncode == 4 and json.loads(p_run0.stdout)["error"]["code"] == "HUMAN_APPROVAL_REQUIRED_OR_INVALID"

    # Approve G1
    p_app = subprocess.run([sys.executable, "-B", str(CLI), "approve", "--plan", plan_path, "--gate", "G1",
                            "--option-id", "approve_ingest", "--actor-type", "test_automation_approver"],
                           cwd="/tmp", capture_output=True, text=True, timeout=60)
    assert p_app.returncode == 0, p_app.stdout + p_app.stderr

    # Now mutate input CSV bytes -> TOCTOU content hash mismatch refuses before runner
    with open(csv_path, "a", encoding="utf-8") as f:
        f.write("s4,9.9\n")
    p_run1 = subprocess.run([sys.executable, "-B", str(CLI), "run", "--plan", plan_path, "--work-dir", str(work)],
                            cwd="/tmp", capture_output=True, text=True, timeout=60)
    assert p_run1.returncode == 4 and json.loads(p_run1.stdout)["error"]["code"] == "INPUT_CONTENT_CHANGED"

    # Approve with wrong option / tampered plan refused
    plan_obj = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    plan_obj["resolved_params"]["domain"] = "ecology"
    Path(plan_path).write_text(json.dumps(plan_obj, ensure_ascii=False), encoding="utf-8")
    p_app2 = subprocess.run([sys.executable, "-B", str(CLI), "approve", "--plan", plan_path, "--gate", "G1", "--option-id", "x"],
                            cwd="/tmp", capture_output=True, text=True, timeout=30)
    assert p_app2.returncode != 0 and json.loads(p_app2.stdout)["error"]["code"] == "PLAN_SELF_HASH_INVALID"


def test_review_markdown_proof_not_evaluable_tamper_and_evidence_safety(tmp_path):
    csv_path = _write_csv(tmp_path / "d.csv", ["sample_id", "x"], [["s1", "1"], ["s2", "2"]])
    plan = build_run_plan({"preset_id": "core.ingest_profile", "inputs": {"data_file": csv_path}, "parameters": {}}, work_dir=str(tmp_path / "w"))
    rdir = tmp_path / "rdir"
    rr = _make_pass_run_result(plan, rdir, extra_diag={
        "candidate_claims": [{"claim_id": "c1", "text_zh": "结果含 <script>alert(1)</script> 测试文本 https://x.org/a?sig=VerySecretSig123456789", "confidence": "high", "claim_type": "causal_design_based", "limitations_zh": "限制"}],
        "effects": [{"term": "=HYPERLINK(\"http://evil\")", "estimate": 1.2, "ci_low": 0.5, "ci_high": 2.0}],
    })
    # Put a misleading markdown file containing NEEDS_REWORK in result_dir
    (rdir / "stat_review.md").write_text("无需 NEEDS_REWORK，审核通过 PASS", encoding="utf-8")
    rep = review_mod.review_run_result(plan, rr, str(rdir))
    assert rep["outcome"] == "PASS", rep["checks"]
    paths = review_mod.write_review_report(str(tmp_path / "review"), rep)

    ev_paths = export_evidence(plan, rr, rep, str(tmp_path / "ev"), result_dir=str(rdir))
    for key in ("evidence_bundle_json", "provenance_json", "review_report_json", "methods_factual_md", "evidence_html"):
        assert Path(ev_paths[key]).is_file(), key
    eb = json.loads(Path(ev_paths["evidence_bundle_json"]).read_text(encoding="utf-8"))
    assert_valid(eb, load_schema("evidence-bundle-v1"))
    assert eb["n_observations"] == 60 and eb["n_experimental_units"] == 12
    html_text = Path(ev_paths["evidence_html"]).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html_text and "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    # causal_design_based without design_based_causal_allowed downgraded to associational
    assert eb["claims"][0]["claim_type"] == "associational"
    csv_text = (Path(tmp_path / "ev") / "effects_summary.csv").read_text(encoding="utf-8")
    assert "'=HYPERLINK" in csv_text

    # NOT_EVALUABLE prevents PASS
    rr_ne = json.loads(json.dumps(rr))
    rr_ne["diagnostics"]["assumptions"]["not_evaluable"] = ["run_order_missing"]
    rr_ne = with_self_hash({k: v for k, v in rr_ne.items() if k != "result_sha256"}, "result_sha256")
    rep_ne = review_mod.review_run_result(plan, rr_ne, str(rdir))
    assert rep_ne["outcome"] == "WARN_HUMAN"

    # Sensitivity direction conflict downgrades confidence
    rr_sc = json.loads(json.dumps(rr_ne))
    rr_sc["sensitivity_consistency"] = "direction_disagrees"
    rr_sc = with_self_hash({k: v for k, v in rr_sc.items() if k != "result_sha256"}, "result_sha256")
    rep_sc = review_mod.review_run_result(plan, rr_sc, str(rdir))
    ev_sc = export_evidence(plan, rr_sc, rep_sc, str(tmp_path / "ev_sc"), result_dir=str(rdir))
    eb_sc = json.loads(Path(ev_sc["evidence_bundle_json"]).read_text(encoding="utf-8"))
    assert eb_sc["claims"][0]["confidence"] == "downgraded"

    # Tampered output file -> review BLOCK and export refuses
    (rdir / "out.csv").write_text("tampered\n", encoding="utf-8")
    rep_bad = review_mod.review_run_result(plan, rr, str(rdir))
    assert rep_bad["outcome"] == "BLOCK"
    with pytest.raises(EvidenceExportError):
        export_evidence(plan, rr, rep_bad, str(tmp_path / "ev_bad"), result_dir=str(rdir))

    # safe_csv_cell negative number vs formula
    assert safe_csv_cell("-3.14") == "-3.14"
    assert safe_csv_cell("-2+3") == "'-2+3"
    assert safe_csv_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"


def test_import_results_binds_plan_and_rejects_tamper_and_mixture(tmp_path):
    csv_path = _write_csv(tmp_path / "d.csv", ["a"], [["1"]])
    plan = build_run_plan({"preset_id": "core.ingest_profile", "inputs": {"data_file": csv_path}, "parameters": {}}, work_dir=str(tmp_path / "w"))
    plan_path = Path(tmp_path / "plan.json")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    rdir = tmp_path / "res"
    _make_pass_run_result(plan, rdir)

    ok = result_importer.import_results(str(plan_path), str(rdir), destination_dir=str(tmp_path / "imp"))
    assert ok["ok"] and ok["files_verified"] == 1

    # Tamper plan_sha256 in run-result -> rejected PLAN_HASH_MISMATCH
    rr_bad = json.loads((rdir / "run-result.json").read_text(encoding="utf-8"))
    rr_bad["plan_sha256"] = "0" * 64
    (rdir / "run-result.json").write_text(json.dumps(rr_bad), encoding="utf-8")
    with pytest.raises(result_importer.ImportRejection) as e1:
        result_importer.import_results(str(plan_path), str(rdir), destination_dir=str(tmp_path / "imp2"))
    assert e1.value.code == "PLAN_HASH_MISMATCH"

    # Mix foreign output file -> OUTPUT_HASH_MISMATCH
    _make_pass_run_result(plan, rdir)
    (rdir / "out.csv").write_text("different bytes", encoding="utf-8")
    with pytest.raises(result_importer.ImportRejection) as e2:
        result_importer.import_results(str(plan_path), str(rdir), destination_dir=str(tmp_path / "imp3"))
    assert e2.value.code == "OUTPUT_HASH_MISMATCH"


def test_bundle_relocation_preserves_plan_sha256_and_manifest(tmp_path):
    csv_path = _write_csv(tmp_path / "d.csv", ["a", "b"], [["1", "2"]])
    plan = build_run_plan({"preset_id": "core.ingest_profile", "inputs": {"data_file": csv_path}, "parameters": {}}, work_dir=str(tmp_path / "w"))
    plan_path = Path(tmp_path / "w" / "plans" / plan["plan_id"] / "run-plan.json")
    res = create_portable_bundle(plan, str(plan_path), str(tmp_path / "bundle1"), make_zip=False)
    assert Path(res["bundle_dir"], "run-plan.json").is_file()
    assert Path(res["bundle_dir"], "executable-plan.json").is_file()
    assert Path(res["bundle_dir"], "bundle_manifest.json").is_file()
    exec_plan = json.loads(Path(res["bundle_dir"], "executable-plan.json").read_text(encoding="utf-8"))
    assert exec_plan["plan_sha256"] == plan["plan_sha256"] and compute_plan_hash(exec_plan) == plan["plan_sha256"]
    # Rebound input path differs from original but hashes to same content
    rebound_path = Path(res["bundle_dir"]) / exec_plan["inputs"]["data_file"]
    assert str(rebound_path) != csv_path and hash(rebound_path.read_bytes()) == hash(Path(csv_path).read_bytes())
