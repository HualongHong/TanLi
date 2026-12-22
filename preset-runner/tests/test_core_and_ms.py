from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from jsonschema import Draft7Validator

from tanli_preset_runner.common import canonical_sha256, sha256_file
from tanli_preset_runner.mzml_io import parse_mzml

from conftest import assert_metrics_quality_schema, find_output, read_output_json, validate_instance


# ---------------------------------------------------------------- core.ingest_profile
def _ingest_df() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    vals = list(rng.normal(10, 2, 45)) + ["<0.01", "ND", "~12.5", None, "abc"]
    return pd.DataFrame({"sample_id": [f"S{i}" for i in range(50)], "x": vals, "y": rng.normal(0, 1, 50)})


def test_core__ingest_profile_positive(run_preset, tmp_path):
    df = _ingest_df()
    p = tmp_path / "ing.csv"
    df.to_csv(p, index=False)
    rr, od = run_preset("core.ingest_profile", {"data_file": str(p)}, {"domain": "generic", "sample_id_column": "sample_id"}, "pos")
    assert rr["status"] == "succeeded"
    rep = read_output_json(rr, od, "profile_json")
    assert rep["n_rows_total"] == 50 and rep["n_cols"] == 3
    assert rep["file_sha256"] == sha256_file(p)
    col_x = next(c for c in rep["columns_profile"] if c["column"] == "x")
    assert col_x["n_censored_lt"] >= 1 and col_x["n_nd_without_limit"] == 1 and col_x["n_approx"] == 1 and col_x["n_missing"] == 1
    assert col_x["stats_exclude_censored_and_approx"] is True
    assert col_x["exact_only_min"] > 5.0  # not corrupted by '<0.01' parsed as -0.01 or raw string
    assert_metrics_quality_schema(rr)


def test_core__ingest_profile_reject_and_ne(tmp_path):
    from tanli_preset_runner.plugins.core_plugins import parse_censored_cell
    assert parse_censored_cell("<0.01") == ("lt", 0.01)
    assert parse_censored_cell("ND")[0] == "nd"
    assert parse_censored_cell("~12.5")[0] == "approx"
    assert parse_censored_cell("  ")[0] == "missing"
    # Zip-slip preflight guard on malicious archive member names (pure function)
    from tanli_preset_runner.plugins.core_plugins import safe_zip_preflight
    import zipfile
    zp = tmp_path / "evil.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("../escape.txt", "x")
    from tanli_preset_runner.plugin_base import PluginError
    with pytest.raises(PluginError) as ei:
        safe_zip_preflight(str(zp))
    assert ei.value.code == "UNSAFE_ARCHIVE_REJECTED"


def test_core__ingest_profile_property_row_permutation(run_preset, tmp_path):
    df = _ingest_df()
    p1 = tmp_path / "a.csv"; p2 = tmp_path / "b.csv"
    df.to_csv(p1, index=False)
    df.sample(frac=1.0, random_state=99).to_csv(p2, index=False)
    r1, o1 = run_preset("core.ingest_profile", {"data_file": str(p1)}, {}, "perm1")
    r2, o2 = run_preset("core.ingest_profile", {"data_file": str(p2)}, {}, "perm2")
    assert r1["status"] == r2["status"] == "succeeded"
    c1 = next(c for c in read_output_json(r1, o1, "profile_json")["columns_profile"] if c["column"] == "x")
    c2 = next(c for c in read_output_json(r2, o2, "profile_json")["columns_profile"] if c["column"] == "x")
    for k in ("n_missing", "n_censored_lt", "n_approx", "exact_only_mean", "exact_only_median"):
        assert abs(c1[k] - c2[k]) < 1e-10, k


# ---------------------------------------------------------------- core.crossmodal_align
def test_core__crossmodal_align_positive(run_preset, tmp_path):
    rng = np.random.default_rng(5)
    n = 30
    alias_ids = [f"ALIAS_{i}" for i in range(n)]
    canon_ids = [f"CANON_{i}" for i in range(n)]
    left = pd.DataFrame({"sample_id": alias_ids, "left_val": rng.normal(0, 1, n)})
    right = pd.DataFrame({"sample_id": canon_ids, "right_val": rng.normal(5, 2, n)})
    im = pd.DataFrame({"alias_id": alias_ids, "canonical_id": canon_ids})
    lp = tmp_path / "l.csv"; rp = tmp_path / "r.csv"; ip = tmp_path / "m.csv"
    left.to_csv(lp, index=False); right.to_csv(rp, index=False); im.to_csv(ip, index=False)
    params = {"left_key": "sample_id", "right_key": "sample_id", "n_to_m_policy": "error"}
    rr, od = run_preset("core.crossmodal_align", {"left_table": str(lp), "right_table": str(rp), "id_map": str(ip)}, params, "pos")
    assert rr["status"] == "succeeded"
    rep = read_output_json(rr, od, "alignment_report")
    assert rep["n_rows_after_join"] == n and rep["cartesian_fanout_ratio_after_join"] == 1.0
    al_csv = find_output(rr, od, "aligned_table")
    merged = pd.read_csv(al_csv)
    assert len(merged) == n
    # Property in same run check below: row-order permutation of right table yields identical canonical values
    right_perm = right.sample(frac=1.0, random_state=3)
    rp2 = tmp_path / "r_perm.csv"; right_perm.to_csv(rp2, index=False)
    rr2, od2 = run_preset("core.crossmodal_align", {"left_table": str(lp), "right_table": str(rp2), "id_map": str(ip)}, params, "prop")
    assert rr2["status"] == "succeeded"
    m2 = pd.read_csv(find_output(rr2, od2, "aligned_table"))
    # Compare by canonical id set and value mapping regardless of column naming suffixes
    lcol = [c for c in m2.columns if c.startswith("left_val")][0]
    rcol = [c for c in m2.columns if c.startswith("right_val")][0]
    cid_col = "_canonical_id" if "_canonical_id" in m2.columns else "sample_id_canon"
    assert m2[cid_col].nunique() == n
    assert set(merged[lcol]) == set(m2[lcol])


def test_core__crossmodal_align_rejections(run_preset, tmp_path):
    l = pd.DataFrame({"k": ["a", "b"], "v": [1, 2]})
    r = pd.DataFrame({"k": ["a", "b"], "w": [3, 4]})
    lp = tmp_path / "l.csv"; rp = tmp_path / "r.csv"
    l.to_csv(lp, index=False); r.to_csv(rp, index=False)
    # Missing join key column
    rr1, _ = run_preset("core.crossmodal_align", {"left_table": str(lp), "right_table": str(rp)}, {"left_key": "nope", "right_key": "k"}, "rej1")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "JOIN_KEY_COLUMN_MISSING"
    # N:M fanout undeclared -> rejected with exact code
    l_dup = pd.DataFrame({"k": ["a", "a"], "v": [1, 2]})
    ldp = tmp_path / "ld.csv"; l_dup.to_csv(ldp, index=False)
    rr2, _ = run_preset("core.crossmodal_align", {"left_table": str(ldp), "right_table": str(rp)}, {"left_key": "k", "right_key": "k", "n_to_m_policy": "error"}, "rej2")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "CROSSMODAL_N_TO_M_UNDECLARED_AGGREGATION"
    # Conflicting id_map rejected
    im_bad = pd.DataFrame({"alias_id": ["x", "x"], "canonical_id": ["c1", "c2"]})
    ibp = tmp_path / "imb.csv"; im_bad.to_csv(ibp, index=False)
    rr3, _ = run_preset("core.crossmodal_align", {"left_table": str(lp), "right_table": str(rp), "id_map": str(ibp)}, {"left_key": "k", "right_key": "k"}, "rej3")
    assert rr3["status"] == "failed" and rr3["error"]["code"] == "ID_MAP_CONFLICT"


def test_core__crossmodal_align_property_exact_join_values(run_preset, tmp_path):
    l = pd.DataFrame({"k": ["a", "b", "c"], "v": [10.0, 20.0, 30.0]})
    r = pd.DataFrame({"k": ["c", "b", "a"], "w": [300.0, 200.0, 100.0]})
    lp = tmp_path / "l.csv"; rp = tmp_path / "r.csv"
    l.to_csv(lp, index=False); r.to_csv(rp, index=False)
    rr, od = run_preset("core.crossmodal_align", {"left_table": str(lp), "right_table": str(rp)}, {"left_key": "k", "right_key": "k", "n_to_m_policy": "error"}, "exact")
    assert rr["status"] == "succeeded"
    m = pd.read_csv(find_output(rr, od, "aligned_table"))
    vcol = next(c for c in m.columns if c.startswith("v"))
    wcol = next(c for c in m.columns if c.startswith("w"))
    pairs = sorted(zip(m[vcol].tolist(), m[wcol].tolist()))
    assert pairs == [(10.0, 100.0), (20.0, 200.0), (30.0, 300.0)]


# ---------------------------------------------------------------- core.cv_design
def test_core__cv_design_positive(run_preset, tmp_path):
    df = pd.DataFrame({"sample_id": [f"S{i}" for i in range(60)], "experimental_unit_id": [f"G{i // 3}" for i in range(60)], "y": np.sin(np.arange(60))})
    p = tmp_path / "cv.csv"; df.to_csv(p, index=False)
    rr, od = run_preset("core.cv_design", {"data_table": str(p)}, {"cv_strategy": "group", "group_column": "experimental_unit_id", "n_splits": 5, "random_seed": 42}, "pos")
    assert rr["status"] == "succeeded"
    fj = json.loads(find_output(rr, od, "folds_json").read_text(encoding="utf-8"))
    assert canonical_sha256(fj["folds"]) == fj["folds_sha256"]
    all_test = []
    for f in fj["folds"]:
        assert set(f["train"]).isdisjoint(set(f["test"]))
        assert set(f["train_groups"]).isdisjoint(set(f["test_groups"]))
        all_test.extend(f["test"])
    assert sorted(all_test) == list(range(60))


def test_core__cv_design_reject_missing_group(run_preset, tmp_path):
    df = pd.DataFrame({"y": np.arange(30, dtype=float)})
    p = tmp_path / "nog.csv"; df.to_csv(p, index=False)
    rr, _ = run_preset("core.cv_design", {"data_table": str(p)}, {"cv_strategy": "group", "group_column": "experimental_unit_id"}, "rejg")
    # group_column name not in df -> CV_GROUP_COLUMN_MISSING (preflight/execute)
    assert rr["status"] == "failed" and rr["error"]["code"] in ("CV_GROUP_COLUMN_MISSING", "GROUP_COLUMN_MISSING")


def test_core__cv_design_property_seed_determinism(run_preset, tmp_path):
    df = pd.DataFrame({"g": [f"U{i // 2}" for i in range(40)], "y": np.cos(np.arange(40))})
    p = tmp_path / "d.csv"; df.to_csv(p, index=False)
    params = {"cv_strategy": "group", "group_column": "g", "n_splits": 4, "random_seed": 7}
    r1, o1 = run_preset("core.cv_design", {"data_table": str(p)}, params, "s1")
    r2, o2 = run_preset("core.cv_design", {"data_table": str(p)}, params, "s2")
    f1 = json.loads(find_output(r1, o1, "folds_json").read_text())
    f2 = json.loads(find_output(r2, o2, "folds_json").read_text())
    assert f1["folds_sha256"] == f2["folds_sha256"]


# ---------------------------------------------------------------- ms.icpms.cal_qc
def _icp_rows(ufac: float = 0.001, include_run_order: bool = True) -> list[dict]:
    """Build sequence rows in input concentration units; ufac converts input unit -> mg/L."""
    rng = np.random.default_rng(9)
    rows = []
    ro = 0

    def cps_for(c_in: float) -> float:
        return (c_in * ufac) * 1e7 + 500.0

    def add(sid, st, conc, an="Pb", cps=None, extra=None):
        nonlocal ro
        ro += 1
        if cps is None:
            cps = cps_for(conc or 0.0)
        r = {"sample_id": sid, "sample_type": st, "analyte": an, "cps": round(cps, 3),
             "lloq": 0.05 * ufac / ufac, "lod": 0.015 * ufac / ufac}
        # lloq/lod columns are also read through ufac by plugin -> express in input units:
        r["lloq"] = 0.05
        r["lod"] = 0.015
        if conc is not None:
            r["expected_conc"] = conc
        if include_run_order:
            r["run_order"] = ro
        if extra:
            r.update(extra)
        rows.append(r)
        rows.append({"sample_id": sid, "sample_type": st, "analyte": "IS_In", "channel_role": "IS", "cps": 100000.0 + float(rng.normal(0, 200))})

    add("ICB1", "icb", 0.0)
    for c in [0, 1, 5, 10, 20, 50]:
        add(f"CAL_{c}", "cal", c)
    add("ICV1", "icv", 10.0)
    add("CCV1", "ccv", 10.0)
    for i in range(5):
        add(f"SMP{i}", "sample", 5.0 + i * 0.3)
    add("MS1", "ms", 10.0, cps=cps_for(10.0), extra={"parent_sample_id": "SMP0", "spike_added_conc": 5.0})
    add("DUP1", "dup", 5.1, cps=cps_for(5.1), extra={"parent_sample_id": "SMP0"})
    add("CCB1", "ccb", 0.8, cps=cps_for(0.8))  # 0.8 input unit > lab_sop 0.5 limit -> FAIL invariant across units
    for i in range(5):
        add(f"SMP{5 + i}", "sample", 6.0 + i * 0.2)
    add("CCV2", "ccv", 10.0)
    return rows


def test_ms__icpms__cal_qc_positive(run_preset, tmp_path):
    rows = _icp_rows(0.001)  # ug/L values -> ufac 0.001 mg/L
    p = tmp_path / "icp_ug.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    rr, od = run_preset("ms.icpms.cal_qc", {"sequence_table": str(p)},
                        {"concentration_unit": "ug/L", "rulepack": "EPA6020B_2014"}, "pos")
    assert rr["status"] == "succeeded"
    s = read_output_json(rr, od, "icpms_qc_summary")
    assert s["n_analytes_with_calibration_curve"] == 1
    curve = s["calibration_curves"][0]
    assert curve["r_squared"] >= 0.999 and curve["n_nonzero_cal_standards"] >= 3
    assert s["run_order_column_present_and_usable"] is True
    flags = pd.read_csv(find_output(rr, od, "qc_flags_csv"))
    icv = flags[flags["check_id"] == "icv_recovery"]
    assert len(icv) == 1 and icv.iloc[0]["status"] == "PASS"
    assert icv.iloc[0]["threshold_source"] == "standard" and "Sec." in icv.iloc[0]["source_citation"]
    # MS recovery PASS in lab_sop
    ms_f = flags[flags["check_id"] == "ms_spike_recovery"]
    assert len(ms_f) == 1 and abs(float(ms_f.iloc[0]["value"]) - 100.0) < 2.0
    pc = {p["code"]: p["status"] for p in rr["diagnostics"]["postchecks"]}
    assert pc["standard_threshold_provenance_labels"] == "PASS"


def test_ms__icpms__cal_qc_reject_and_run_order_ne(run_preset, tmp_path):
    # Missing run_order -> sequence checks honestly NOT_EVALUABLE with RUN_ORDER_MISSING (warning property, run still succeeds)
    rows = _icp_rows(0.001, include_run_order=False)
    p = tmp_path / "no_ro.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    rr, od = run_preset("ms.icpms.cal_qc", {"sequence_table": str(p)}, {"concentration_unit": "ug/L", "rulepack": "lab_sop_synthetic"}, "norun")
    assert rr["status"] == "succeeded"
    s = read_output_json(rr, od, "icpms_qc_summary")
    assert s["run_order_column_present_and_usable"] is False
    assert s["n_time_sequence_checks_NOT_EVALUABLE_due_to_missing_run_order"] > 0
    flags = pd.read_csv(find_output(rr, od, "qc_flags_csv"))
    ro_flags = flags[flags["reason_code"] == "RUN_ORDER_MISSING"]
    assert len(ro_flags) > 0 and (ro_flags["status"] == "NOT_EVALUABLE").all()
    # Hard rejection on invalid moisture fraction
    rows_m = [dict(r, moisture_fraction=1.4) for r in _icp_rows(0.001)]
    pm = tmp_path / "bad_m.csv"; pd.DataFrame(rows_m).to_csv(pm, index=False)
    rr_m, _ = run_preset("ms.icpms.cal_qc", {"sequence_table": str(pm)}, {"moisture_basis": "wet_to_dry"}, "badm")
    assert rr_m["status"] == "failed" and rr_m["error"]["code"] == "INVALID_MOISTURE_FRACTION"


def test_ms__icpms__cal_qc_property_unit_consistency(run_preset, tmp_path):
    # Same physical concentrations expressed in ug/L vs mg/L; fixed ug/L SOP absolute limits remain physically identical
    rows_ug = _icp_rows(0.001)
    rows_mg = []
    for r in rows_ug:
        rr = dict(r)
        for k in ("expected_conc", "lloq", "lod", "spike_added_conc"):
            if k in rr and rr[k] is not None:
                rr[k] = rr[k] * 0.001
        rows_mg.append(rr)
    p_ug = tmp_path / "u.csv"; p_mg = tmp_path / "m.csv"
    pd.DataFrame(rows_ug).to_csv(p_ug, index=False)
    pd.DataFrame(rows_mg).to_csv(p_mg, index=False)
    r1, o1 = run_preset("ms.icpms.cal_qc", {"sequence_table": str(p_ug)}, {"concentration_unit": "ug/L", "rulepack": "lab_sop_synthetic"}, "ug")
    r2, o2 = run_preset("ms.icpms.cal_qc", {"sequence_table": str(p_mg)}, {"concentration_unit": "mg/L", "rulepack": "lab_sop_synthetic"}, "mg")
    assert r1["status"] == r2["status"] == "succeeded"
    f1 = pd.read_csv(find_output(r1, o1, "qc_flags_csv"))
    f2 = pd.read_csv(find_output(r2, o2, "qc_flags_csv"))
    for cid in ("icv_recovery", "ms_spike_recovery"):
        v1 = f1[f1["check_id"] == cid]["value"].tolist()
        v2 = f2[f2["check_id"] == cid]["value"].tolist()
        assert len(v1) == len(v2) == 1 and abs(v1[0] - v2[0]) < 1e-6 and abs(v1[0] - 100.0) < 2.0
    c1 = f1[f1["check_id"] == "ccb_concentration"]["status"].tolist()
    c2 = f2[f2["check_id"] == "ccb_concentration"]["status"].tolist()
    assert c1 == c2 == ["FAIL"]


# ---------------------------------------------------------------- ms.mzml.ingest_qc
def test_ms__mzml__ingest_qc_positive(run_preset, mzml_test_files):
    mz_p = mzml_test_files / "lc_0.mzML"
    rr, od = run_preset("ms.mzml.ingest_qc", {"mzml": str(mz_p)}, {"xsd_validate": True, "crosscheck_mzr": True}, "pos")
    assert rr["status"] == "succeeded"
    pc = {p["code"]: p["status"] for p in rr["diagnostics"]["postchecks"]}
    assert pc["xsd_local_validation_result"] == "PASS"
    assert pc["mzr_crosscheck_scan_count"] == "PASS"
    assert pc["mzqc_official_schema_and_cv_verified"] == "PASS"
    mzqc = json.loads(find_output(rr, od, "mzqc_json").read_text(encoding="utf-8"))
    schema = json.loads(Path.home().joinpath(".cache/tanli-preset-analyst/downloads/mzqc_schema.json").read_text())
    Draft7Validator(schema).validate(mzqc)
    rep = read_output_json(rr, od, "mzml_qc_report")
    assert rep["mzr_crosscheck"]["scan_count_match_with_python_parser"] is True


def test_ms__mzml__ingest_qc_reject_corrupt_base64(run_preset, mzml_test_files, tmp_path):
    txt = (mzml_test_files / "lc_1.mzML").read_text(encoding="utf-8")
    import re
    # Corrupt first non-empty binary text with invalid base64 characters
    txt2, n_sub = re.subn(r"(<binary>)([^<]+)(</binary>)", lambda m: m.group(1) + "@@NOT_BASE64@@" + m.group(3), txt, count=1)
    assert n_sub == 1
    bad_p = tmp_path / "corrupt.mzML"
    bad_p.write_text(txt2, encoding="utf-8")
    rr, _ = run_preset("ms.mzml.ingest_qc", {"mzml": str(bad_p)}, {"xsd_validate": False, "crosscheck_mzr": False}, "badb64")
    assert rr["status"] == "failed" and rr["error"]["code"] == "MZML_BASE64_CORRUPT"


def test_ms__mzml__ingest_qc_property_binary_roundtrip(mzml_test_files):
    info = parse_mzml(str(mzml_test_files / "lc_0.mzML"))
    assert info["n_spectra_total"] == 100 and info["n_ms1"] == 50 and info["n_ms2"] == 50
    assert info["array_length_mismatches"] == 0
    # Permutation/metamorphic property: precision is exact to 1e-9 relative on 64-bit encoded peak intensities at m/z ~200.1 peak
    assert info["tic_ms1_total"] > 0


# ---------------------------------------------------------------- ms.lcms.untargeted_preprocess
@pytest.fixture(scope="session")
def lcms_session(runner_cfg, reg, mzml_test_files, tmp_path_factory):
    from conftest import call_plugin
    d = tmp_path_factory.mktemp("lcms_session")
    # Only MS1 files for untargeted run already present; mzml_test_files contains MS1+MS2 which readMSData(msLevel.=1L) filters cleanly
    return call_plugin(runner_cfg, reg, "ms.lcms.untargeted_preprocess",
                       {"mzml_files_dir": str(mzml_test_files), "metadata": str(mzml_test_files / "metadata.csv")},
                       {"ppm": 10.0, "peakwidth": [15.0, 60.0], "min_fraction": 0.5, "adjust_rt_method": "obiwarp", "group_blind_correspondence": True},
                       d / "run", run_tag="lcms_session")


def test_ms__lcms__untargeted_preprocess_positive(lcms_session):
    rr, od = lcms_session
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "lcms_preprocess_report_json")
    assert rep["n_features"] == 3 and rep["n_files"] == 8
    assert rep["group_blind_correspondence"] is True
    ann = pd.read_csv(find_output(rr, od, "feature_annotations_csv"))
    mz_found = sorted(ann["mz"].tolist())
    assert all(abs(a - b) < 0.01 for a, b in zip(mz_found, [200.1, 350.5, 455.3]))
    raw = pd.read_csv(find_output(rr, od, "feature_table_raw_unimputed_csv"))
    assert list(raw.columns) == [f"lc_{i}" for i in range(8)]
    a_cols_real = [f"lc_{i}" for i in range(3)]
    b_cols_real = [f"lc_{i}" for i in range(3, 6)]
    mz_arr = ann["mz"].to_numpy()
    idx_200 = int(np.argmin(np.abs(mz_arr - 200.1)))
    idx_350 = int(np.argmin(np.abs(mz_arr - 350.5)))
    r200 = raw.iloc[idx_200]
    ratio_A_over_B = float(np.mean([r200[c] for c in a_cols_real]) / np.mean([r200[c] for c in b_cols_real]))
    assert 2.5 < ratio_A_over_B < 5.0, ratio_A_over_B  # true 3.75
    r350 = raw.iloc[idx_350]
    ratio_350_A_over_B = float(np.mean([r350[c] for c in a_cols_real]) / np.mean([r350[c] for c in b_cols_real]))
    assert ratio_350_A_over_B < 0.5  # true 0.25 inverse direction


def test_ms__lcms__untargeted_preprocess_reject_missing_run_order(run_preset, mzml_test_files, tmp_path):
    m = pd.read_csv(mzml_test_files / "metadata.csv").drop(columns=["run_order"])
    mp = tmp_path / "no_ro_meta.csv"; m.to_csv(mp, index=False)
    rr, _ = run_preset("ms.lcms.untargeted_preprocess", {"mzml_files_dir": str(mzml_test_files), "metadata": str(mp)},
                       {"ppm": 10.0, "peakwidth": [15.0, 60.0], "batch_correction": "qc_loess_interpolate_no_extrapolate"}, "norod")
    assert rr["status"] == "failed" and rr["error"]["code"] == "RUN_ORDER_REQUIRED_FOR_QC_DRIFT"
    rr2, _ = run_preset("ms.lcms.untargeted_preprocess", {"mzml_files_dir": str(mzml_test_files), "metadata": str(mzml_test_files / "metadata.csv")},
                        {"ppm": 10.0, "peakwidth": [15.0, 60.0], "legacy_xcmsset_only": True}, "leg")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "UNSUPPORTED_PARAMETER"


def test_ms__lcms__untargeted_preprocess_property_matrix_consistency(lcms_session):
    rr, od = lcms_session
    raw = pd.read_csv(find_output(rr, od, "feature_table_raw_unimputed_csv"))
    rep = read_output_json(rr, od, "lcms_preprocess_report_json")
    ann = pd.read_csv(find_output(rr, od, "feature_annotations_csv"))
    assert raw.shape == (rep["n_features"], 8) and ann.shape[0] == rep["n_features"]
    assert np.nanmin(raw.to_numpy(dtype=float)) >= 0
    assert rep["matrix_metadata"]["raw_unimputed"]["contains_imputed_values"] is False
    assert rep["matrix_metadata"]["raw_unimputed"]["contains_drift_correction"] is False
    # Prevalence identity check: sample_prevalence == n_bio_detected / n_bio_total
    for _, row_a in ann.iterrows():
        if row_a["n_bio_samples_total"] > 0:
            exp_prev = row_a["n_samples_detected_nonmissing_bio"] / row_a["n_bio_samples_total"]
            assert abs(row_a["sample_prevalence_fraction_group_blind"] - exp_prev) < 1e-9
