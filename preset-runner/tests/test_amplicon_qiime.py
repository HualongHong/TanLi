from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tanli_preset_runner.common import bh_adjust, sha256_file
from tanli_preset_runner.qiime_bridge import QBridge

from conftest import (REPO_ROOT, RUNNER_ROOT, assert_metrics_quality_schema, call_plugin,
                      find_output, qza_paths_by_name, read_output_json, validate_instance)


FROZEN_20_IDS = {
    "core.ingest_profile", "core.crossmodal_align", "core.cv_design",
    "seq.amplicon.feature_qc", "seq.amplicon.diversity", "seq.amplicon.diff_abund", "seq.amplicon.raw_qc_denoise",
    "ms.icpms.cal_qc", "ms.mzml.ingest_qc", "ms.lcms.untargeted_preprocess",
    "geo.stac_discover_extract", "geo.landsat_c2_sr_prep", "geo.sentinel2_sr_prep",
    "spectra.uvvis.qc_index", "spectra.eem.parafac",
    "stat.glm", "stat.gam", "stat.ml", "stat.sem.cb", "stat.sem.piecewise",
}


def test_registry_and_catalog_match_implemented_ids(reg):
    cat = json.loads((REPO_ROOT / "skills" / "tanli-preset-analyst" / "presets" / "catalog.json").read_text(encoding="utf-8"))
    impl_ids = {p["id"] for p in cat["presets"] if p.get("status") == "implemented"}
    planned_ids = {p["id"] for p in cat["presets"] if p.get("status") == "planned"}
    expected_impl = FROZEN_20_IDS.union({"spectra.plate_fluor.enzyme_kinetics"})
    assert set(reg.keys()) == impl_ids == expected_impl
    assert len(impl_ids) == 21 and FROZEN_20_IDS.issubset(impl_ids)
    assert len(planned_ids) == 25 and not (planned_ids & impl_ids)


# ---------------------------------------------------------------- seq.amplicon.raw_qc_denoise
def test_seq__amplicon__raw_qc_denoise_positive(amp_raw_session, fixture_bundle, runner_cfg):
    rr, od = amp_raw_session
    assert rr["status"] == "succeeded", rr.get("error")
    s = rr["diagnostics"]["raw_qc_summary"]
    assert s["n_asv_features"] >= 5
    assert s["taxonomy_coverage"]["taxonomy_coverage_fraction"] == 1.0
    clf = s["classifier"]
    assert clf["signature_verified"] is True and clf["is_default_silva"] is True
    silva_meta = json.loads(Path(runner_cfg["silva_cache_dir"], "silva_asset_info.json").read_text(encoding="utf-8"))
    assert clf["classifier_sha256"] == silva_meta["sha256"]
    assert clf["classifier_path"].endswith(".qza")

    # All .qza and .qzv artifacts pass qiime tools validate --level max
    assert rr["qza_validation"] and all(q["passed"] and q.get("level") == "max" for q in rr["qza_validation"])
    assert rr.get("replay_provenance", {}).get("passed") is True
    qnames = qza_paths_by_name(rr)
    for required in ("asv_table_qza", "representative_sequences_qza", "denoising_stats_qza", "taxonomy_qza", "taxa_barplot_qzv"):
        assert required in qnames and Path(qnames[required]).is_file()
    assert "FeatureTable" in next(a["semantic_type"] for a in rr["qiime_artifacts"] if a["name"] == "asv_table_qza")

    # commands.json: cutadapt with --p-times 1, import V2, dada2 denoise-paired, summarize, signature-verify rc=0
    cmds = json.loads((od / "work" / "commands.json").read_text(encoding="utf-8"))
    by_label = {c["label"]: c for c in cmds}
    cut_argv = by_label["cutadapt_trim_paired"]["argv"]
    assert "--p-times" in cut_argv and cut_argv[cut_argv.index("--p-times") + 1] == "1"
    assert by_label["silva_signature_verify"]["returncode"] == 0
    assert "classify_sklearn_silva" in by_label and by_label["classify_sklearn_silva"]["returncode"] == 0

    # Exact cutadapt restoration of official fixture original reads (seq, qual) per sample & direction
    exp_dir = Path(rr["diagnostics"]["trimmed_native_export_dir"])
    rows_m = list(csv.DictReader((exp_dir / "MANIFEST").open(encoding="utf-8"), delimiter=","))
    got = {sid: {"forward": {}, "reverse": {}} for sid in fixture_bundle["exp_r1"]}
    from collections import Counter
    got_c = {sid: {"forward": Counter(), "reverse": Counter()} for sid in fixture_bundle["exp_r1"]}
    for r in rows_m:
        fp = exp_dir / r["filename"]
        if not fp.is_file():
            cands = list(exp_dir.rglob(Path(r["filename"]).name))
            fp = cands[0] if cands else fp
        got_c[r["sample-id"]][r["direction"]].update(fixture_bundle["read_fastq_seq_qual"](fp))
    for sid in fixture_bundle["exp_r1"]:
        assert got_c[sid]["forward"] == fixture_bundle["exp_r1"][sid], f"R1 exact restoration failed for {sid}"
        assert got_c[sid]["reverse"] == fixture_bundle["exp_r2"][sid], f"R2 exact restoration failed for {sid}"

    # DADA2 monotonicity + count conservation + upstream benchmark reconciliation (no golden tampering)
    st_df = pd.read_csv(find_output(rr, od, "denoising_stats_csv"))
    for _, r in st_df.iterrows():
        assert r["input"] >= r["filtered"] >= r["denoised"] >= r["merged"] >= r["non_chimeric"] >= 0
    pc = {p["code"]: p["status"] for p in rr["diagnostics"]["postchecks"]}
    assert pc["denoising_monotone_non_increasing"] == "PASS" and pc["table_counts_equal_nonchimeric_sum"] == "PASS"

    fx = fixture_bundle["fx"]
    up_lines = [l for l in fx["expected_stats_tsv"].splitlines() if l and not l.startswith("#")]
    up_hdr = up_lines[0].split("\t")
    up_nc_idx = up_hdr.index("non-chimeric")
    up_in_idx = up_hdr.index("input")
    up_sid_idx = up_hdr.index("sample-id")
    up_rows = {}
    for l in up_lines[1:]:
        parts = l.split("\t")
        if parts[0] and parts[0] != "#q2:types":
            up_rows[parts[up_sid_idx]] = (int(float(parts[up_in_idx])), int(float(parts[up_nc_idx])))
    up_total_nc = sum(v[1] for v in up_rows.values())
    up_asv_count = sum(1 for l in fx["expected_table_tsv"].splitlines() if l and not l.startswith("#"))
    act_total_nc = int(st_df["non_chimeric"].sum())
    assert up_total_nc == 243 and up_asv_count == 18  # verify upstream golden parsed genuinely

    # Input read count per sample must equal upstream DADA2 input counts (cutadapt restored exact original reads)
    st_by_sid = st_df.set_index("sample_id")
    for sid, (up_in, _up_nc) in up_rows.items():
        assert int(st_by_sid.loc[sid, "input"]) == up_in

    diff_records = []
    for _, r in st_df.iterrows():
        sid = r["sample_id"]
        diff_records.append({
            "sample_id": sid, "input": int(r["input"]),
            "actual_filtered": int(r["filtered"]), "actual_non_chimeric": int(r["non_chimeric"]),
            "upstream_non_chimeric": up_rows.get(sid, (None, None))[1],
            "non_chimeric_diff_vs_upstream": (int(r["non_chimeric"]) - up_rows[sid][1]) if sid in up_rows else None,
        })
    out_bench_dir = RUNNER_ROOT / "outputs"
    out_bench_dir.mkdir(parents=True, exist_ok=True)
    (out_bench_dir / "dada2_upstream_benchmark_diff.json").write_text(json.dumps({
        "qiime_release": "2026.10",
        "rachis_version": s.get("rachis_version"),
        "dada2_plugin_version": (s.get("qiime_plugin_versions") or {}).get("dada2"),
        "upstream_commit": fx["upstream_commit"],
        "upstream_asv_count": up_asv_count, "actual_asv_count": int(s["n_asv_features"]),
        "upstream_total_non_chimeric": up_total_nc, "actual_total_non_chimeric": act_total_nc,
        "per_sample_comparison": diff_records,
        "explanation_zh": "官方 q2-dada2 夹具在 cutadapt --p-times 1 去引物后逐条精确还原原始 reads（输入 input 计数与上游完全一致）；DADA2 在 QIIME 2 2026.10 下的去噪/合并/嵌合体判定与上游旧 commit 基准存在小幅版本差异，如实列出逐样本差值，不篡改上游期望表也不硬凑 18/243。",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    assert 10 <= int(s["n_asv_features"]) <= 30
    assert abs(act_total_nc - up_total_nc) <= 0.2 * up_total_nc
    assert s["trimmed_export_provenance_dropped_export"] is True
    assert_metrics_quality_schema(rr)


def test_seq__amplicon__raw_qc_denoise_reject_bad_primer_or_trim(run_preset, fixture_bundle):
    inputs = {"fastq_dir": str(fixture_bundle["primed_dir"]), "pairing_manifest": str(fixture_bundle["man_csv"])}
    # trim_left >= trunc_len non-zero rejected in preflight before QIIME runs
    rr, _ = run_preset("seq.amplicon.raw_qc_denoise", inputs,
                       {"front_f": "GTGYCAGCMGCCGCGGTAA", "front_r": "GGACTACNVGGGTWTCTAAT", "times": 1, "trim_left_f": 50, "trunc_len_f": 40},
                       "badtrim")
    assert rr["status"] == "failed" and rr["error"]["code"] == "TRIM_LEFT_GE_TRUNC_LEN"
    rr2, _ = run_preset("seq.amplicon.raw_qc_denoise", inputs,
                        {"primer_mode": "cutadapt_primers", "times": 1}, "noprim")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "PRIMER_SEQUENCES_REQUIRED"


def test_seq__amplicon__raw_qc_denoise_property_manifest_pairing_and_order(run_preset, fixture_bundle, tmp_path):
    # Permuting pairing manifest row order and using explicit non-sequential filenames preserves exact pairing map
    from tanli_preset_runner.plugins.amplicon_plugins import build_sample_pairs
    from tanli_preset_runner.plugin_base import PluginContext
    # Build V1 CSV with shuffled row order (direction format) -> same pairs mapping
    import random
    lines = ["sample-id,filename,direction"]
    rng = random.Random(9)
    sids = list(fixture_bundle["fx"]["expected_sample_pairs"].keys())
    rng.shuffle(sids)
    for sid in sids:
        pr = fixture_bundle["fx"]["expected_sample_pairs"][sid]
        # point to primed files by sample id
        lines.append(f"{sid},{sid}_R1.fastq.gz,forward")
        lines.append(f"{sid},{sid}_R2.fastq.gz,reverse")
    v1_p = tmp_path / "v1_shuf.csv"; v1_p.write_text("\n".join(lines) + "\n")
    plan_dummy = {"preset_id": "seq.amplicon.raw_qc_denoise", "run_id": "x", "plan_id": "p", "plan_sha256": "0" * 64,
                  "inputs": {"fastq_dir": str(fixture_bundle["primed_dir"]), "pairing_manifest": str(v1_p)}, "params": {}}
    ctx = PluginContext(preset_id="seq.amplicon.raw_qc_denoise", run_id="r", plan_id="p", plan_sha256="0" * 64,
                        inputs=dict(plan_dummy["inputs"]), params={}, out_dir=tmp_path, work_dir=tmp_path / "w",
                        runner_config={"gnupg_home": fixture_bundle["work"].parent.as_posix()}, runner_root=RUNNER_ROOT)
    pairs, audit = build_sample_pairs(ctx)
    assert set(pairs.keys()) == set(sids)
    for sid, pr in fixture_bundle["fx"]["expected_sample_pairs"].items():
        assert pairs[sid][0].name == f"{sid}_R1.fastq.gz" and pairs[sid][1].name == f"{sid}_R2.fastq.gz"
    assert len(audit) == len(sids)


# ---------------------------------------------------------------- seq.amplicon.feature_qc
def test_seq__amplicon__feature_qc_positive(amp_fq_session, controlled_amp, runner_cfg):
    rr, od = amp_fq_session
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "feature_qc_report")
    assert rep["original_input_unchanged"] is True
    assert rep["summarize_used_m_metadata_file"] is True
    assert rep["is_integer_nonnegative_counts"] is True
    assert rep["n_features"] == len(controlled_amp["fids"]) and rep["n_samples"] == 24
    # Independent library-size identity check against our known integer matrix columns
    for i, sid in enumerate(controlled_amp["sids"]):
        assert abs(rep["library_sizes"][sid] - float(controlled_amp["lib_sizes"][i])) < 1e-6

    dec = rep["decontam"]
    assert dec["effective_method"] == "frequency" and dec["contamination_check_status"] == "EVALUATED"
    assert dec["n_features_scored"] + dec["n_features_with_na_score"] == dec["n_features_in_scores_table_total"] == len(controlled_amp["fids"])
    assert dec["candidate_screening_threshold"] == 0.1

    pc = {p["code"]: p["status"] for p in rr["diagnostics"]["postchecks"]}
    assert pc["original_qza_unchanged"] == "PASS" and pc["decontam_scores_not_auto_deleted"] == "PASS"

    # commands.json exact --m-metadata-file on summarize and --p-method frequency on decontam-identify
    cmds = json.loads((od / "work" / "commands.json").read_text(encoding="utf-8"))
    s_argv = next(c["argv"] for c in cmds if c["label"] == "feature_table_summarize")
    assert "--m-metadata-file" in s_argv and "--m-sample-metadata-file" not in s_argv
    d_argv = next(c["argv"] for c in cmds if c["label"].startswith("decontam_identify"))
    assert "--p-method" in d_argv and d_argv[d_argv.index("--p-method") + 1] == "frequency"

    # .qza and .qzv validation and replay provenance
    assert rr["qza_validation"] and all(q["passed"] and q.get("level") == "max" for q in rr["qza_validation"])
    assert rr.get("replay_provenance", {}).get("passed") is True
    qnames = qza_paths_by_name(rr)
    assert "decontam_scores_qza" in qnames and sha256_file(qnames["decontam_scores_qza"]) == next(a["sha256"] for a in rr["qiime_artifacts"] if a["name"] == "decontam_scores_qza")


def test_seq__amplicon__feature_qc_reject_missing_control_column(run_preset, controlled_amp, tmp_path):
    df = pd.read_csv(controlled_amp["meta_csv"]).drop(columns=["is_negative_control"])
    mp = tmp_path / "m_noc.csv"; df.to_csv(mp, index=False)
    rr, _ = run_preset("seq.amplicon.feature_qc", {"table": str(controlled_amp["table_tsv"]), "metadata": str(mp)},
                       {"decontam_method": "prevalence", "control_column": "is_negative_control"}, "noc")
    assert rr["status"] == "failed" and rr["error"]["code"] == "DECONTAM_CONTROL_MISSING"


def test_seq__amplicon__feature_qc_property_decontam_contaminant_rank(run_preset, amp_fq_session, controlled_amp):
    # Property: planted frequency contaminants (40..44) have higher mean decontam score than background biomass features,
    # and decontam scores are unchanged if non-control sample order permuted (pure algebraic invariance of relative abundances under sample permutation checked on scores themselves).
    rr, od = amp_fq_session
    rep = read_output_json(rr, od, "feature_qc_report")
    dec = rep["decontam"]
    # Load official decontam scores (column 'p': lower p = more contaminant-like, cutoff p < 0.1)
    sc_view = json.loads((od / "work" / "scores_view.json").read_text(encoding="utf-8"))
    recs = sc_view["records"]
    score_by_fid = {}
    for r in recs:
        if r.get("p") is None:
            continue
        fid = str(r.get("#OTU ID") or r.get("feature_id") or r.get("index"))
        score_by_fid[fid] = float(r["p"])
    assert len(score_by_fid) == dec["n_features_scored"]
    assert dec["score_direction"] == "lower_is_more_contaminant" and dec["candidate_screening_threshold"] == 0.1
    assert dec["n_candidates_below_cutoff"] == sum(1 for v in score_by_fid.values() if v < 0.1)
    c_scores = [score_by_fid[c] for c in controlled_amp["planted_contaminant_ids"] if c in score_by_fid]
    bg_ids = [f"ASV{i:03d}" for i in range(0, 10)]  # clean biomass features 0..9
    b_scores = [score_by_fid[c] for c in bg_ids if c in score_by_fid]
    assert c_scores and b_scores
    assert all(0.0 <= s <= 1.0 for s in score_by_fid.values())
    assert float(np.mean(c_scores)) < float(np.mean(b_scores)), (np.mean(c_scores), np.mean(b_scores))


# ---------------------------------------------------------------- seq.amplicon.diversity
def test_seq__amplicon__diversity_positive(amp_div_session, controlled_amp):
    rr, od = amp_div_session
    assert rr["status"] == "succeeded", rr.get("error")
    dr = rr["diagnostics"]["diversity_report"]
    sd = 8000
    expected_dropped = sorted(sid for i, sid in enumerate(controlled_amp["sids"]) if controlled_amp["lib_sizes"][i] < sd)
    assert len(expected_dropped) >= 1 and len(expected_dropped) < len(controlled_amp["sids"])
    assert sorted(dr["dropped_samples"]) == expected_dropped
    assert dr["n_dropped_samples"] == len(expected_dropped)
    assert dr["dropped_samples_exactly_match_libsize_lt_depth_rule"] is True
    assert dr["alpha_vector_sample_sets_equal_rarefied_table"] is True

    # Shannon log2 cross-check and Hill q=1 identity
    assert dr["shannon_log2_max_abs_diff_vs_hand_calc_bits"] < 1e-6
    assert set(dr["hill_q1_effective_taxa_from_shannon"].keys()) == set(dr["rarefied_sample_ids"])

    # PERMDISP / betadisper via real R vegan and adonis2 R2 cross-check
    assert dr["permdisp_permutest_p_value"] is not None
    vc = dr["vegan_crosscheck"]
    assert vc and not vc.get("not_evaluable")
    assert vc["betadisper"]["permdisp_p"] is not None
    assert set(vc["betadisper"]["group_centroid_distances_mean"].keys()) == {"g1", "g2"}
    assert dr["adonis2_R2_consistency_with_python_permanova_within_1e_4"] is True

    qnames = qza_paths_by_name(rr)
    cm_qzas = [k for k in qnames if k.startswith("core_metrics_")]
    assert len(cm_qzas) == 17, f"expected 17 core-metrics artifacts, got {len(cm_qzas)}"
    assert rr["qza_validation"] and all(q["passed"] and q.get("level") == "max" for q in rr["qza_validation"])
    assert rr.get("replay_provenance", {}).get("passed") is True
    assert dr["input_table_was_rarefied_provenance"] is False
    assert_metrics_quality_schema(rr)


def test_seq__amplicon__diversity_reject_invalid_depth(run_preset, controlled_amp, controlled_tree_qza):
    inputs = {"table": str(controlled_amp["table_tsv"]), "phylogeny": str(controlled_tree_qza), "metadata": str(controlled_amp["meta_csv"])}
    for bad_sd in (0, -5, True, None):
        rr, _ = run_preset("seq.amplicon.diversity", inputs, {"sampling_depth": bad_sd}, f"sd_{bad_sd}")
        assert rr["status"] == "failed" and rr["error"]["code"] == "SAMPLING_DEPTH_INVALID"


def test_seq__amplicon__diversity_property_braycurtis_metric_and_hill_identity(amp_div_session, runner_cfg):
    rr, od = amp_div_session
    dr = rr["diagnostics"]["diversity_report"]
    # Hill q=1 identity check (2^H_bits == Hill q=1 effective taxa)
    for sid, q1 in dr["hill_q1_effective_taxa_from_shannon"].items():
        assert q1 >= 1.0 - 1e-9
    # Distance matrix metric properties (symmetry, zero diagonal, non-negative, triangle inequality on exported QIIME matrix)
    qb = QBridge(runner_cfg, work_dir=Path(od) / "work" / "prop_check")
    qnames = qza_paths_by_name(rr)
    dm_path = qnames.get("core_metrics_bray_curtis_distance_matrix")
    assert dm_path is not None
    dm = qb.run_qiime_python_helper("read_distance_matrix", ["--input", str(dm_path)], Path(od) / "work" / "dm_prop.json")
    D = np.array(dm["values"], dtype=float)
    assert D.shape[0] == D.shape[1] == len(dr["rarefied_sample_ids"])
    assert np.allclose(D, D.T, atol=1e-12) and np.allclose(np.diag(D), 0.0, atol=1e-12)
    assert np.all(D >= -1e-12) and np.all(D <= 1.0 + 1e-9)
    # Subset triangle inequality check on first 8 samples
    for i in range(min(8, D.shape[0])):
        for j in range(min(8, D.shape[0])):
            for k in range(min(8, D.shape[0])):
                assert D[i, k] <= D[i, j] + D[j, k] + 1e-9


# ---------------------------------------------------------------- seq.amplicon.diff_abund
def test_seq__amplicon__diff_abund_positive(amp_da_session, controlled_amp):
    rr, od = amp_da_session
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "diff_abund_report_json")

    # commands.json must show real ancombc2 with explicit BH and diff-robust flags
    cmds = json.loads((od / "work" / "commands.json").read_text(encoding="utf-8"))
    an_argv = next(c["argv"] for c in cmds if "ancombc2" in c["label"] and "--p-fixed-effects-formula" in c["argv"])
    assert "--p-p-adjust-method" in an_argv and an_argv[an_argv.index("--p-p-adjust-method") + 1] == "BH"
    assert "--p-diff-robust" in an_argv

    assert rep["provenance_p_adjust_method_BH_recorded_in_qza"] is True
    assert rep["diff_robust_slice_present"] is True
    assert rep["target_column_bh_recalc_max_abs_diff"] is not None and rep["target_column_bh_recalc_max_abs_diff"] < 1e-5

    # Target coefficient column selection exact for variable::level (never blind first column, batch coefficient also in model!)
    var_alias = rep["target_contrast"]["variable_alias_in_ancom"]
    sel_col = rep["target_contrast"]["selected_coefficient_column"]
    assert sel_col == f"{var_alias}::g2", (sel_col, var_alias)
    assert rep["target_contrast"]["level"] == "g2" and rep["target_contrast"]["reference_level"] == "g1"
    # Multi-coefficient model had >2 columns (Intercept, group::g2, batch::b2) so exact selection mattered
    assert rep["n_coefficient_columns_in_lfc_slice"] >= 3

    # Planted DA signal: at least 3 of 5 planted 4x features BH q < 0.05 with positive LFC
    csv_p = find_output(rr, od, "ancombc2_target_contrast_csv")
    df_t = pd.read_csv(csv_p)
    assert (df_t["coefficient_column"] == sel_col).all()
    planted = set(controlled_amp["planted_da_ids"])
    df_planted = df_t[df_t["feature_id"].isin(planted)]
    sig_planted_pos = df_planted[(df_planted["q_bh"] < 0.05) & (df_planted["lfc"] > 0)]
    assert len(sig_planted_pos) >= 3, df_planted.to_string()
    assert rep["target_column_summary"]["n_q_lt_alpha"] >= 3

    # ALDEx2 sensitivity ran with Welch we.eBH and matched sample counts (12 vs 12 on target factor levels)
    ald = rep["sensitivity_aldex2"]
    assert ald["run_aldex2_sensitivity"] is True and ald["bh_column_used_from_aldex2"] == "we.eBH"
    assert ald["n_samples_in_target_level"] == 12 and ald["n_samples_in_reference_level"] == 12
    assert ald["n_features_compared_by_exact_feature_id"] == len(df_t)

    assert rr["qza_validation"] and all(q["passed"] and q.get("level") == "max" for q in rr["qza_validation"])
    assert rr.get("replay_provenance", {}).get("passed") is True
    qnames = qza_paths_by_name(rr)
    assert "ancombc2_output_qza" in qnames
    assert rep["native_exports_provenance_dropped"]["provenance_dropped_export"] is True
    assert_metrics_quality_schema(rr)


def test_seq__amplicon__diff_abund_reject_rarefied_provenance_and_bad_contrast(run_preset, runner_cfg, amp_fq_session, controlled_amp, tmp_path):
    rr_fq, _ = amp_fq_session
    in_qza = next(a["path"] for a in rr_fq["qiime_artifacts"] if a["name"] == "input_feature_table_qza")
    qb = QBridge(runner_cfg, work_dir=tmp_path / "rarefy_qb")
    rare_qza = qb.action("feature-table", "rarefy", inputs={"table": in_qza},
                         outputs={"rarefied_table": tmp_path / "rarefied.qza"},
                         params={"sampling_depth": 1000}, label="make_rarefied_for_da_rejection")["rarefied_table"]
    rr1, _ = run_preset("seq.amplicon.diff_abund", {"table": str(rare_qza), "metadata": str(controlled_amp["meta_csv"])},
                        {"target_contrast": {"variable": "group", "level": "g2", "reference_level": "g1"}}, "rarerej")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "RAREFIED_TABLE_FOR_DA"

    # Skill stdlib CLI preflight also rejects rarefied provenance (independent code path check via subprocess)
    import subprocess
    cli = RUNNER_ROOT.parent / "skills" / "tanli-preset-analyst" / "src" / "preset_cli.py"
    proc = subprocess.run([
        "/usr/bin/python3", "-B", str(cli), "preflight", "--preset", "seq.amplicon.diff_abund",
        "--inputs", json.dumps({"table": str(rare_qza), "metadata": str(controlled_amp["meta_csv"])}),
        "--params", json.dumps({"target_contrast": {"variable": "group", "level": "g2", "reference_level": "g1"}}),
    ], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2
    body = json.loads(proc.stdout)
    assert any(b["code"] == "RAREFIED_TABLE_FOR_DA" for b in body["blocks"]), body

    # Bad target contrast rejected in preflight before heavy QIIME run
    rr2, _ = run_preset("seq.amplicon.diff_abund", {"table": str(controlled_amp["table_tsv"]), "metadata": str(controlled_amp["meta_csv"])},
                        {"target_contrast": {}}, "badtc")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "TARGET_CONTRAST_INVALID"


def test_seq__amplicon__diff_abund_property_bh_monotonicity_and_recompute(amp_da_session):
    rr, od = amp_da_session
    df_t = pd.read_csv(find_output(rr, od, "ancombc2_target_contrast_csv"))
    finite = df_t.dropna(subset=["p", "q_bh"]).sort_values("p")
    q_sorted = finite["q_bh"].to_numpy(dtype=float)
    # Step-up BH q-values sorted by p must be non-decreasing (monotonicity invariant)
    assert np.all(np.diff(q_sorted) >= -1e-12)
    # Independent BH recomputation matches reported q_bh
    p_list = [float(v) for v in finite["p"].tolist()]
    q_recalc = bh_adjust(p_list)
    assert max(abs(a - float(b)) for a, b in zip(q_recalc, q_sorted)) < 1e-6
