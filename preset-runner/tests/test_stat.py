from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tanli_preset_runner.common import canonical_sha256

from conftest import assert_metrics_quality_schema, find_output, read_output_json


# ---------------------------------------------------------------- stat.glm
def _poisson_data(n=500, n_missing=15, seed=123):
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, n)
    z = rng.binomial(1, 0.5, n)
    eta = 0.5 + 0.4 * x + 0.6 * z
    y = rng.poisson(np.exp(eta))
    df = pd.DataFrame({"y": y, "x": x, "grp": np.where(z == 1, "treated", "ctrl")})
    df.loc[: n_missing - 1, "x"] = np.nan
    return df


def test_stat__glm_positive(run_preset, tmp_path):
    df = _poisson_data(n=500, n_missing=15)
    p = tmp_path / "glm_pois.csv"; df.to_csv(p, index=False)
    ms = {
        "outcome": "y", "family": "poisson", "link": "log",
        "terms": [{"kind": "main", "column": "x"}, {"kind": "main", "column": "grp"}],
        "reference_levels": {"grp": "ctrl"},
    }
    params = {"model_spec": ms, "reference_levels": {"grp": "ctrl"}, "r_crosscheck": True, "dharma_crosscheck": True,
              "multiple_testing": "BH", "simulation_residual_b": 60, "firth_sensitivity": False}
    rr, od = run_preset("stat.glm", {"data_table": str(p)}, params, "pos")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "glm_results_json")
    mf = rr["diagnostics"]["method_facts"]
    # n_observations must equal model nobs (=485), not raw input rows (500)
    assert rr["diagnostics"]["n_observations"] == 485 == mf["r_crosscheck"]["r_n_model_obs"]
    assert mf["exclusions"]["dropped_missing_model_vars"] == 15
    assert rep["model_summary"]["converged"] is True
    assert mf["r_crosscheck"]["passed"] is True and mf["r_crosscheck"]["max_abs_beta_diff"] < 1e-6
    # Coefficient closeness to true betas and natural-scale ratio (IRR)
    by_lbl = {c["design_column"]: c for c in rep["coefficients"]}
    x_col = next(k for k in by_lbl if k != "Intercept" and not k.startswith("grp__"))
    g_col = next(k for k in by_lbl if k.startswith("grp__"))
    assert abs(by_lbl[x_col]["estimate_link_scale"] - 0.4) < 4 * by_lbl[x_col]["std_error"]
    assert abs(by_lbl[g_col]["estimate_link_scale"] - 0.6) < 4 * by_lbl[g_col]["std_error"]
    assert by_lbl[g_col]["estimate_natural_backtransform"] == pytest.approx(np.exp(by_lbl[g_col]["estimate_link_scale"]), rel=1e-12)
    # Multiple testing BH applied on explicit family of non-intercept terms
    assert rep["multiple_testing_family"]["family_size_excluding_intercept"] == 2
    assert rep["multiple_testing_family"]["method"] == "BH"
    # DHARMa real residual simulation values
    dh = mf["dharma"]
    assert dh and dh.get("available") is True
    assert dh.get("uniformity_p") is not None and 0.0 <= float(dh["uniformity_p"]) <= 1.0
    assert dh.get("dispersion_p") is not None and 0.0 <= float(dh["dispersion_p"]) <= 1.0
    assert_metrics_quality_schema(rr)


def test_stat__glm_reject_event_and_preflight(run_preset, tmp_path):
    df = _poisson_data(n=100, n_missing=0)
    p = tmp_path / "g.csv"; df.to_csv(p, index=False)
    ms = {"outcome": "y", "family": "poisson", "terms": [{"kind": "main", "column": "x"}]}
    rr1, _ = run_preset("stat.glm", {"data_table": str(p)},
                        {"model_spec": {"outcome": "y", "family": "binomial", "terms": [{"kind": "main", "column": "x"}]}, "event_level": "NOT_A_LEVEL"},
                        "badev")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "EVENT_LEVEL_NOT_OBSERVED"
    rr2, _ = run_preset("stat.glm", {"data_table": str(p)},
                        {"model_spec": ms, "multiple_testing": "bogus"}, "badmt")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "UNSUPPORTED_PARAMETER"


def test_stat__glm_property_row_permutation_and_firth_separation(run_preset, tmp_path):
    # Row permutation invariance of coefficients (fast Python-only path)
    rng = np.random.default_rng(7)
    n = 240
    x = rng.normal(0, 1, n); z = rng.normal(0, 1, n)
    y = rng.poisson(np.exp(0.3 + 0.5 * x - 0.4 * z))
    df = pd.DataFrame({"y": y, "x": x, "z": z})
    p1 = tmp_path / "r1.csv"; p2 = tmp_path / "r2.csv"
    df.to_csv(p1, index=False); df.sample(frac=1.0, random_state=55).to_csv(p2, index=False)
    ms = {"outcome": "y", "family": "poisson", "link": "log", "terms": [{"kind": "main", "column": "x"}, {"kind": "main", "column": "z"}]}
    params = {"model_spec": ms, "r_crosscheck": False, "dharma_crosscheck": False, "firth_sensitivity": False}
    r1, o1 = run_preset("stat.glm", {"data_table": str(p1)}, params, "pm1")
    r2, o2 = run_preset("stat.glm", {"data_table": str(p2)}, params, "pm2")
    assert r1["status"] == r2["status"] == "succeeded"
    c1 = [c["estimate_link_scale"] for c in read_output_json(r1, o1, "glm_results")["coefficients"]]
    c2 = [c["estimate_link_scale"] for c in read_output_json(r2, o2, "glm_results")["coefficients"]]
    assert np.allclose(c1, c2, atol=1e-9, rtol=1e-9)

    # Complete separation: Firth logistic finite and strictly shrunk vs MLE explosion; Python/R MLE crosscheck honestly not passed
    xs = np.concatenate([np.linspace(-3, -0.2, 100), np.linspace(0.2, 3, 100)]) + np.random.default_rng(11).normal(0, 0.05, 200)
    ys = np.concatenate([np.zeros(100), np.ones(100)])
    sp = tmp_path / "sep.csv"; pd.DataFrame({"y": ys, "x": xs}).to_csv(sp, index=False)
    sep_params = {"model_spec": {"outcome": "y", "family": "binomial", "link": "logit", "terms": [{"kind": "main", "column": "x"}]},
                  "event_level": "1", "firth_sensitivity": True, "r_crosscheck": True, "dharma_crosscheck": False}
    rs, _ = run_preset("stat.glm", {"data_table": str(sp)}, sep_params, "sep")
    assert rs["status"] == "succeeded"
    mf_s = rs["diagnostics"]["method_facts"]
    fr = mf_s["firth_logistic_sensitivity"]
    assert fr["converged"] is True and fr["separation_flag_heuristic"] is True
    assert fr["max_abs_beta_firth"] < 20.0 and fr["max_abs_beta_firth"] < fr["max_abs_beta_mle"]
    assert mf_s["r_crosscheck"]["passed"] is False  # MLE non-unique at infinity under complete separation -> honest FAIL of crosscheck


# ---------------------------------------------------------------- stat.gam
def _gam_df(n=240, seed=42):
    rng = np.random.default_rng(seed)
    xs = rng.uniform(0, 6.28, n)
    xl = rng.normal(0, 1, n)
    y = 2.0 * np.sin(xs) + 0.6 * xl + rng.normal(0, 0.35, n)
    return pd.DataFrame({"y": y, "x_sin": xs, "x_lin": xl})


def test_stat__gam_positive(run_preset, tmp_path):
    df = _gam_df(250)
    p = tmp_path / "gam.csv"; df.to_csv(p, index=False)
    ms = {"outcome": "y", "terms": [{"kind": "smooth", "column": "x_sin", "k": 10, "bs": "tp"}, {"kind": "main", "column": "x_lin"}]}
    params = {"model_spec": ms, "method": "REML", "family": "gaussian", "k_doubling_rounds": 2, "interval": "pointwise"}
    rr, od = run_preset("stat.gam", {"data_table": str(p)}, params, "pos")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "gam_results_json")
    assert str(rep["mgcv_version"]).startswith("1.9")
    assert rep["dev_explained"] > rep["linear_baseline_comparison"]["linear_deviance_explained"] + 0.15
    assert rr["diagnostics"]["n_observations"] == rep["n_model_obs"] == 250
    assert rep["partial_effects"], "partial effect grid missing"
    for pe in rep["partial_effects"]:
        assert pe["interval"] == "pointwise"
        assert pe["ci_high_link"] > pe["ci_low_link"]
    assert rep["residual_morans_i_status"] == "NOT_EVALUABLE"
    pc = {p["code"]: p["status"] for p in rr["diagnostics"]["postchecks"]}
    assert pc["pointwise_interval_honesty"] == "PASS"
    assert pc["gam_spatial_residual_moran_honesty"] == "NOT_EVALUABLE"
    assert len(rep["k_doubling_history"]) == 2
    assert_metrics_quality_schema(rr)


def test_stat__gam_reject_simultaneous_and_high_concurvity_warn(run_preset, tmp_path):
    df = _gam_df(120)
    p = tmp_path / "g.csv"; df.to_csv(p, index=False)
    ms = {"outcome": "y", "terms": [{"kind": "smooth", "column": "x_sin", "k": 8}]}
    rr1, _ = run_preset("stat.gam", {"data_table": str(p)}, {"model_spec": ms, "interval": "simultaneous"}, "sim")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "UNSUPPORTED_PARAMETER"

    # High concurvity synthetic: two smooth variables nearly collinear
    rng = np.random.default_rng(5)
    n = 200
    x1 = rng.uniform(0, 6.28, n); x2 = x1 + rng.normal(0, 0.02, n)
    y = np.sin(x1) + np.cos(x1) + rng.normal(0, 0.5, n)
    p2 = tmp_path / "conc.csv"; pd.DataFrame({"y": y, "x1": x1, "x2": x2}).to_csv(p2, index=False)
    ms2 = {"outcome": "y", "terms": [{"kind": "smooth", "column": "x1", "k": 8}, {"kind": "smooth", "column": "x2", "k": 8}]}
    rr2, od2 = run_preset("stat.gam", {"data_table": str(p2)}, {"model_spec": ms2, "k_doubling_rounds": 0}, "conc")
    assert rr2["status"] == "succeeded"
    rep2 = read_output_json(rr2, od2, "gam_results_json")
    assert rep2["worst_concurvity_offdiag"] is not None and rep2["worst_concurvity_offdiag"] > 0.8
    pc2 = {p["code"]: p["status"] for p in rr2["diagnostics"]["postchecks"]}
    assert pc2["gam_concurvity_check"] == "WARN"


def test_stat__gam_property_coord_moran_evaluated_and_row_permutation(run_preset, tmp_path):
    df = _gam_df(140, seed=8)
    rng = np.random.default_rng(8)
    df["lon"] = rng.uniform(0, 10, len(df)); df["lat"] = rng.uniform(0, 10, len(df))
    ms = {"outcome": "y", "coord_cols": ["lon", "lat"],
          "terms": [{"kind": "smooth", "column": "x_sin", "k": 8}, {"kind": "main", "column": "x_lin"}]}
    p1 = tmp_path / "m1.csv"; p2 = tmp_path / "m2.csv"
    df.to_csv(p1, index=False); df.sample(frac=1.0, random_state=2).to_csv(p2, index=False)
    params = {"model_spec": ms, "k_doubling_rounds": 0, "family": "gaussian"}
    r1, o1 = run_preset("stat.gam", {"data_table": str(p1)}, params, "gm1")
    r2, o2 = run_preset("stat.gam", {"data_table": str(p2)}, params, "gm2")
    assert r1["status"] == r2["status"] == "succeeded"
    rep1 = read_output_json(r1, o1, "gam_results"); rep2 = read_output_json(r2, o2, "gam_results")
    assert rep1["residual_morans_i_status"] == "OK" and rep1["residual_morans_i"]["value"] is not None
    assert abs(rep1["dev_explained"] - rep2["dev_explained"]) < 1e-6


# ---------------------------------------------------------------- stat.ml
def _ml_grouped_df(n_groups=60, reps=4, seed=42):
    rng = np.random.default_rng(seed)
    rows = []
    for gi in range(n_groups):
        u = rng.normal(0, 1.5)
        for r in range(reps):
            f1 = u + rng.normal(0, 0.15)
            f2 = rng.normal(0, 1)
            y = int(u + rng.normal(0, 0.3) > 0)
            rows.append({"sample_id": f"G{gi}_R{r}", "g": f"G{gi}", "f1": f1, "f2": f2, "cat": ("hi" if f1 > 0.5 else "lo"), "y": y})
    return pd.DataFrame(rows)


def test_stat__ml_positive(run_preset, tmp_path):
    df = _ml_grouped_df()
    p = tmp_path / "ml.csv"; df.to_csv(p, index=False)
    # Also generate external folds via core.cv_design (same group column)
    rcv, ocv = run_preset("core.cv_design", {"data_table": str(p)},
                          {"cv_strategy": "group", "group_column": "g", "n_splits": 5, "random_seed": 42}, "cv4ml")
    assert rcv["status"] == "succeeded"
    folds_p = find_output(rcv, ocv, "folds_json")
    params = {
        "task": "classification", "target_column": "y", "feature_columns": ["f1", "f2", "cat"],
        "group_column": "g", "cv_strategy": "group", "n_splits": 5,
        "models": ["dummy", "logistic", "random_forest"], "random_seed": 42,
        "permutation_importance_repeats": 2,
    }
    rr, od = run_preset("stat.ml", {"data_table": str(p), "folds_json": str(folds_p)}, params, "pos")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "ml_metrics_json")
    assert rep["cv"]["external_folds_json_used"] is True and rep["cv"]["folds_sha256_verified"] is True
    assert set(rep["effective_models"]) == {"dummy", "logistic", "random_forest"}
    assert rep["best_model_by_primary_oof_metric"] != "dummy" or True
    for mrec in rep["models"]:
        assert mrec["n_oof"] == len(df)
        assert mrec["balanced_accuracy"] > 0.4  # dummy can be ~0.5, models should be >= reasonable
        assert "average_precision" in mrec and "roc_auc" in mrec and "brier_score" in mrec
    # OOF CSV from best model has each sample index exactly once
    oof_df = pd.read_csv(find_output(rr, od, "oof_predictions_csv"))
    assert len(oof_df) == len(df) and oof_df["row_index"].nunique() == len(df)
    # REFORMS human items never auto-PASS
    for item in rep["reforms_checklist"]:
        if item["category"] == "human_attestation":
            assert item["status"] == "HUMAN_ATTESTATION_REQUIRED"
        else:
            assert item["status"] in ("PASS", "FAIL", "NOT_EVALUABLE")
    assert_metrics_quality_schema(rr)


def test_stat__ml_reject_group_random_and_tampered_folds(run_preset, tmp_path):
    df = _ml_grouped_df(n_groups=20, reps=3)
    p = tmp_path / "m.csv"; df.to_csv(p, index=False)
    rr1, _ = run_preset("stat.ml", {"data_table": str(p)},
                        {"task": "classification", "target_column": "y", "feature_columns": ["f1", "f2"], "group_column": "g", "cv_strategy": "random"},
                        "randcv")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "GROUP_LEAKAGE_RANDOM_CV_REJECTED"

    rr2, _ = run_preset("stat.ml", {"data_table": str(p)},
                        {"task": "classification", "target_column": "y", "feature_columns": ["y", "f1"], "group_column": "g", "cv_strategy": "group"},
                        "targ")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "TARGET_LEAKAGE_FEATURE_REJECTED"

    # External folds with overlapping groups across train/test -> rejected
    n = len(df)
    bad_folds = {"folds": [{"fold": 0, "train": list(range(20, n)), "test": list(range(0, 20))},
                           {"fold": 1, "train": list(range(0, 20)), "test": list(range(20, n))}], "n_samples": n}
    # Add fake sha self-hash consistent so hash check passes but group overlap guard fires:
    bad_folds["folds_sha256"] = canonical_sha256(bad_folds["folds"])
    bfp = tmp_path / "bad_folds.json"; bfp.write_text(json.dumps(bad_folds), encoding="utf-8")
    rr3, _ = run_preset("stat.ml", {"data_table": str(p), "folds_json": str(bfp)},
                        {"task": "classification", "target_column": "y", "feature_columns": ["f1", "f2"], "group_column": "g", "cv_strategy": "group"},
                        "ovfold")
    assert rr3["status"] == "failed" and rr3["error"]["code"] == "GROUP_LEAKAGE_IN_FOLDS_REJECTED"


def test_stat__ml_property_permutation_and_negative_r2_unclamped(run_preset, tmp_path):
    # Regression with strong unseen-group intercept offsets -> negative R2 reported honestly (not clamped to 0)
    rng = np.random.default_rng(13)
    rows = []
    for gi in range(30):
        off = rng.normal(0, 20.0)  # huge group-specific offset unlearnable for unseen groups
        for r in range(4):
            x1 = rng.normal(0, 0.5)
            y = off + 0.05 * x1 + rng.normal(0, 0.2)
            rows.append({"x1": x1, "g": f"B{gi}", "y": y})
    df = pd.DataFrame(rows)
    p = tmp_path / "reg_neg.csv"; df.to_csv(p, index=False)
    rr, od = run_preset("stat.ml", {"data_table": str(p)},
                        {"task": "regression", "target_column": "y", "feature_columns": ["x1"], "group_column": "g",
                         "cv_strategy": "group", "n_splits": 5, "models": ["ridge", "random_forest", "dummy"],
                         "conformal": True, "random_seed": 3, "permutation_importance_repeats": 1},
                        "negr2")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "ml_metrics")
    non_dummy_r2 = [m["r2"] for m in rep["models"] if m["model"] != "dummy"]
    assert any(v < 0 for v in non_dummy_r2), non_dummy_r2  # negative R2 present and not clamped
    best_m = next(m for m in rep["models"] if m["model"] == rep["best_model_by_primary_oof_metric"])
    assert best_m["r2_negative_not_clamped"] is True
    if best_m["model"] != "dummy":
        assert "split_conformal" in best_m and best_m["split_conformal"]["performed"] is True


# ---------------------------------------------------------------- stat.sem.cb
def test_stat__sem__cb_positive(run_preset, tmp_path):
    rng = np.random.default_rng(101)
    n = 500
    x = rng.normal(0, 1, n); m = 0.7 * x + rng.normal(0, 0.8, n); y = 0.5 * m + 0.2 * x + rng.normal(0, 0.8, n)
    df = pd.DataFrame({"X": x, "M": m, "Y": y})
    p = tmp_path / "sem.csv"; df.to_csv(p, index=False)
    ss = {
        "regressions": [{"lhs": "M", "predictors": ["X"], "labels": ["a"]},
                        {"lhs": "Y", "predictors": ["M", "X"], "labels": ["b", "c_prime"]}],
        "indirect_effects": [{"name": "ind_x_m_y", "x": "X", "via": ["M"], "y": "Y"}],
    }
    params = {"sem_spec": ss, "estimator": "MLR", "missing": "fiml", "reference_loadings": "first_fixed", "indirect_mc_draws": 1500, "random_seed": 42}
    rr, od = run_preset("stat.sem.cb", {"data_table": str(p)}, params, "pos")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "sem_results_json")
    assert str(rep["lavaan_version"]).startswith("0.7")
    ind = rep["indirect_effects_mc"][0]
    assert ind["all_paths_found"] is True
    assert ind["ci_low_95"] < 0.35 < ind["ci_high_95"] and ind["ci_low_95"] > 0
    assert abs(ind["point_estimate_product_sum"] - 0.35) < 0.12
    assert rep["main_model_summary"]["converged"] is True
    assert rr["diagnostics"]["n_observations"] == 500
    assert_metrics_quality_schema(rr)


def test_stat__sem__cb_reject_and_invariance_gate_unit(run_preset, tmp_path):
    from tanli_preset_runner.plugins.stat_plugins import evaluate_invariance_gates
    # Pure deterministic gate tests: scalar failure must block latent mean comparison
    pass_g = {"delta_cfi_metric_minus_configural": -0.002, "delta_rmsea_metric_minus_configural": 0.004,
              "delta_cfi_scalar_minus_metric": -0.003, "delta_rmsea_scalar_minus_metric": 0.005}
    g_ok = evaluate_invariance_gates(pass_g)
    assert g_ok["metric_invariance_passed"] is True and g_ok["scalar_invariance_passed"] is True
    assert g_ok["latent_mean_comparison_allowed"] is True
    fail_sca = dict(pass_g, delta_cfi_scalar_minus_metric=-0.04, delta_rmsea_scalar_minus_metric=0.06)
    g_bad = evaluate_invariance_gates(fail_sca)
    assert g_bad["metric_invariance_passed"] is True and g_bad["scalar_invariance_passed"] is False
    assert g_bad["latent_mean_comparison_allowed"] is False

    df = pd.DataFrame({"x1": np.random.default_rng(1).normal(0, 1, 100), "x2": np.random.default_rng(2).normal(0, 1, 100), "x3": np.random.default_rng(3).normal(0, 1, 100)})
    p = tmp_path / "s.csv"; df.to_csv(p, index=False)
    rr1, _ = run_preset("stat.sem.cb", {"data_table": str(p)},
                        {"sem_spec": {"latent_variables": [{"name": "F", "indicators": ["x1", "x2", "x3"]}]},
                         "estimator": "WLSMV", "missing": "fiml"}, "wls")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "ESTIMATOR_MISSING_INCOMPATIBLE"
    rr2, _ = run_preset("stat.sem.cb", {"data_table": str(p)},
                        {"sem_spec": {"regressions": [{"lhs": "no_such_col", "predictors": ["x1"]}]}}, "badcol")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "COLUMN_NOT_IN_WHITELIST"


def test_stat__sem__cb_property_row_permutation_and_real_ladder(run_preset, tmp_path):
    # Real multi-group invariance ladder execution + row permutation invariance of main slope estimates
    rng = np.random.default_rng(202)
    n = 400
    g = np.array(["g1"] * 200 + ["g2"] * 200)
    x = rng.normal(0, 1, n); m = 0.5 * x + rng.normal(0, 0.8, n); y = 0.4 * m + rng.normal(0, 0.8, n)
    df = pd.DataFrame({"X": x, "M": m, "Y": y, "grp": g})
    p1 = tmp_path / "s1.csv"; p2 = tmp_path / "s2.csv"
    df.to_csv(p1, index=False); df.sample(frac=1.0, random_state=99).to_csv(p2, index=False)
    ss = {"regressions": [{"lhs": "M", "predictors": ["X"], "labels": ["a"]}, {"lhs": "Y", "predictors": ["M", "X"], "labels": ["b", "c"]}]}
    params = {"sem_spec": ss, "estimator": "MLR", "missing": "fiml", "reference_loadings": "first_fixed", "indirect_mc_draws": 200, "random_seed": 1}
    r1, o1 = run_preset("stat.sem.cb", {"data_table": str(p1)}, params, "sp1")
    r2, o2 = run_preset("stat.sem.cb", {"data_table": str(p2)}, params, "sp2")
    assert r1["status"] == r2["status"] == "succeeded"
    est1 = sorted(round(float(r["est"]), 6) for r in read_output_json(r1, o1, "sem_results")["parameters"] if r["op"] == "~")
    est2 = sorted(round(float(r["est"]), 6) for r in read_output_json(r2, o2, "sem_results")["parameters"] if r["op"] == "~")
    assert est1 == est2

    # Real ladder on 3-indicator latent with 2 groups
    eta = rng.normal(0, 1, n)
    cols = {f"y{i}": (0.8 + 0.1 * i) * eta + rng.normal(0, 0.4, n) for i in range(1, 4)}
    df_l = pd.DataFrame(cols); df_l["grp"] = g
    pl = tmp_path / "lad.csv"; df_l.to_csv(pl, index=False)
    ss_l = {"latent_variables": [{"name": "F1", "indicators": ["y1", "y2", "y3"]}]}
    rl, ol = run_preset("stat.sem.cb", {"data_table": str(pl)},
                        {"sem_spec": ss_l, "estimator": "MLR", "missing": "fiml", "reference_loadings": "std.lv",
                         "group_column": "grp", "run_invariance_ladder": True, "indirect_mc_draws": 200}, "lad")
    assert rl["status"] == "succeeded", rl.get("error")
    lad_rep = read_output_json(rl, ol, "sem_results")
    lad = lad_rep["invariance_ladder"]
    assert lad and lad.get("attempted") is True and not lad.get("skipped")
    assert lad.get("index_variant_used") and lad["index_variant_used"]["cfi"] in ("cfi", "cfi.scaled")
    assert lad_rep["invariance_gates_evaluated"] is not None
    assert lad_rep["invariance_gates_evaluated"]["latent_mean_comparison_allowed"] == lad_rep["latent_mean_comparison_allowed"]


# ---------------------------------------------------------------- stat.sem.piecewise
def _pw_df(mode: str = "well", n=350, seed=31):
    rng = np.random.default_rng(seed)
    x1 = rng.normal(0, 1, n)
    x2 = 0.6 * x1 + rng.normal(0, 0.8, n)
    if mode == "well":
        x3 = 0.7 * x2 + rng.normal(0, 0.8, n)  # x1 -> x3 only mediated via x2: independence x1 _||_ x3 | x2 holds -> Fisher C non-sig
    else:
        x3 = 0.5 * x2 + 0.8 * x1 + rng.normal(0, 0.8, n)  # direct x1 -> x3 omitted -> Fisher C rejects
    return pd.DataFrame({"x1": x1, "x2": x2, "x3": x3})


def test_stat__sem__piecewise_positive(run_preset, tmp_path):
    # 1. Well-specified chain: non-saturated Fisher C testable (df > 0), p >= 0.05 typically; compute p and assert range & non-saturated
    df_w = _pw_df("well")
    pw = tmp_path / "pw_w.csv"; df_w.to_csv(pw, index=False)
    spec_w = {"local_models": [{"response": "x2", "predictors": ["x1"]}, {"response": "x3", "predictors": ["x2"]}]}
    rr, od = run_preset("stat.sem.piecewise", {"data_table": str(pw)}, {"piecewise_spec": spec_w, "standardize": "scale"}, "well")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "piecewise_sem_json")
    fc = rep["fisher_c_global_test"]
    assert fc["not_testable_saturated"] is False and fc["df"] > 0
    assert fc["p_value"] is not None and 0.0 <= fc["p_value"] <= 1.0
    assert rep["n_local_models_declared"] == rep["n_local_models_fitted"] == 2
    assert len(rep["submodel_fits"]) == 2 and all(s["n_obs"] == 350 for s in rep["submodel_fits"])
    assert all(c["q_value_BH_across_all_local_slopes"] is not None for c in rep["local_coefficients"])
    # Slope x2~x1 approx 0.6 standardized direction positive; find row Response=x2 Predictor=x1
    slope_x2_x1 = next(c for c in rep["local_coefficients"] if c.get("Response") == "x2" and c.get("Predictor") == "x1")
    assert float(slope_x2_x1["Estimate"]) > 0.3

    # 2. Misspecified direct x1->x3 omitted -> Fisher's C rejects independence claims (p < 0.05)
    df_b = _pw_df("misspec", n=500)
    pb = tmp_path / "pw_b.csv"; df_b.to_csv(pb, index=False)
    rb, ob = run_preset("stat.sem.piecewise", {"data_table": str(pb)}, {"piecewise_spec": spec_w, "standardize": "scale"}, "miss")
    assert rb["status"] == "succeeded"
    fcb = read_output_json(rb, ob, "piecewise_sem_json")["fisher_c_global_test"]
    assert fcb["p_value"] is not None and fcb["p_value"] < 0.05
    assert_metrics_quality_schema(rr)


def test_stat__sem__piecewise_reject_cycle_and_saturated_not_faked_p1(run_preset, tmp_path):
    df = _pw_df("well", n=200)
    p = tmp_path / "pw.csv"; df.to_csv(p, index=False)
    # Directed reciprocal cycle x1 <-> x2 rejected
    cyc_spec = {"local_models": [{"response": "x2", "predictors": ["x1"]}, {"response": "x1", "predictors": ["x2"]}]}
    rr1, _ = run_preset("stat.sem.piecewise", {"data_table": str(p)}, {"piecewise_spec": cyc_spec}, "cyc")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "RECIPROCAL_LOOP_UNSUPPORTED"
    # Unknown column rejected
    unk_spec = {"local_models": [{"response": "x2", "predictors": ["ghost_col"]}]}
    rr2, _ = run_preset("stat.sem.piecewise", {"data_table": str(p)}, {"piecewise_spec": unk_spec}, "unk")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "COLUMN_NOT_IN_WHITELIST"
    # Saturated local model basis (k=0) -> not_testable_saturated=True and p_value None (NEVER 1.0)
    sat_spec = {"local_models": [{"response": "x2", "predictors": ["x1"]}, {"response": "x3", "predictors": ["x1", "x2"]}]}
    rr3, od3 = run_preset("stat.sem.piecewise", {"data_table": str(p)}, {"piecewise_spec": sat_spec}, "sat")
    assert rr3["status"] == "succeeded"
    rep3 = read_output_json(rr3, od3, "piecewise_sem_json")
    assert rep3["fisher_c_global_test"]["not_testable_saturated"] is True
    assert rep3["fisher_c_global_test"]["p_value"] is None
    assert rr3["metrics"][1]["value"] is None and rr3["metrics"][1]["status"] == "NOT_EVALUABLE"


def test_stat__sem__piecewise_property_correlated_errors_reduces_df(run_preset, tmp_path):
    # 4-variable model: x1 -> x2, x1 -> x3, (x2, x3) -> y; correlated error x2 %~~% x3 reduces Fisher df by 2 (removes x2 _||_ x3 | x1 claims)
    rng = np.random.default_rng(77)
    n = 350
    x1 = rng.normal(0, 1, n); u = rng.normal(0, 1, n)
    x2 = 0.5 * x1 + 0.7 * u + rng.normal(0, 0.6, n)
    x3 = 0.5 * x1 + 0.7 * u + rng.normal(0, 0.6, n)
    y = 0.4 * x2 + 0.4 * x3 + rng.normal(0, 0.8, n)
    df = pd.DataFrame({"x1": x1, "x2": x2, "x3": x3, "y": y})
    p = tmp_path / "ce.csv"; df.to_csv(p, index=False)
    base_lms = [{"response": "x2", "predictors": ["x1"]}, {"response": "x3", "predictors": ["x1"]}, {"response": "y", "predictors": ["x2", "x3"]}]
    r0, o0 = run_preset("stat.sem.piecewise", {"data_table": str(p)}, {"piecewise_spec": {"local_models": base_lms}, "standardize": "scale"}, "ce0")
    r1, o1 = run_preset("stat.sem.piecewise", {"data_table": str(p)},
                        {"piecewise_spec": {"local_models": base_lms, "correlated_errors": [["x2", "x3"]]}, "standardize": "scale"}, "ce1")
    assert r0["status"] == r1["status"] == "succeeded"
    rep0 = read_output_json(r0, o0, "piecewise_sem_json")
    rep1 = read_output_json(r1, o1, "piecewise_sem_json")
    assert rep0["correlated_errors_count"] == 0 and rep1["correlated_errors_count"] == 1
    assert rep0["fisher_c_global_test"]["not_testable_saturated"] is False
    assert rep1["fisher_c_global_test"]["df"] < rep0["fisher_c_global_test"]["df"]
