from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import assert_metrics_quality_schema, find_output, read_output_json, validate_instance

PID = "spectra.plate_fluor.enzyme_kinetics"
SLUG_PREFIX = "test_spectra__plate_fluor__enzyme_kinetics_"
REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_CLI = REPO_ROOT / "skills" / "tanli-preset-analyst" / "src" / "preset_cli.py"
DEFAULT_RUNNER_CFG = Path.home() / ".local/share/tanli-preset-analyst/config/runner_config.json"


def _golden_tables():
    conc = [0.0, 2.0, 4.0, 8.0, 10.0, 16.0, 20.0, 25.0]
    cal_rows = []
    for c in conc:
        cal_rows.append({"sample_id": "S1", "concentration": c, "signal": 12.0 + 2.0 * c})
    conc2 = [0.0, 2.0, 4.0, 8.0, 10.0, 16.0, 20.0, 40.0]
    for c in conc2:
        cal_rows.append({"sample_id": "S2", "concentration": c, "signal": 25.0 + 1.0 * c})

    wm_rows = [
        {"well": "A01", "well_role": "sample", "sample_id": "S1", "replicate": 1, "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0},
        {"well": "A02", "well_role": "sample", "sample_id": "S1", "replicate": 2, "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0},
        {"well": "A03", "well_role": "sample", "sample_id": "S2", "replicate": 1, "soil_dry_mass_g": 0.025, "reaction_volume_ul": 250.0},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1", "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0},
        {"well": "B02", "well_role": "inhibitor_control", "sample_id": "S1", "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0},
        {"well": "B03", "well_role": "inhibitor_control", "sample_id": "S2", "soil_dry_mass_g": 0.025, "reaction_volume_ul": 250.0},
        {"well": "C01", "well_role": "substrate_blank", "sample_id": "", "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0},
    ]
    specs = {
        "A01": (100.0, 6.0), "A02": (105.0, 8.0), "A03": (200.0, 6.0),
        "B01": (80.0, 0.8), "B02": (82.0, 1.2), "B03": (90.0, 1.0), "C01": (30.0, 0.4),
    }
    kin_rows = []
    for w, (f0, slope) in specs.items():
        for t in range(8):
            if w in ("A01", "A02", "A03") and t == 6:
                val = float("nan")
            elif w in ("A01", "A02", "A03") and t == 7:
                val = f0 + slope * 5.0 + 30.0
            else:
                val = f0 + slope * t
            kin_rows.append({"well": w, "time": float(t), "fluorescence": val})
    return pd.DataFrame(kin_rows), pd.DataFrame(wm_rows), pd.DataFrame(cal_rows)


def _write_inputs(tmp_path: Path, kin: pd.DataFrame, wm: pd.DataFrame, cal: pd.DataFrame,
                  tag: str = "in", kin_ext: str = ".csv") -> dict:
    d = Path(tmp_path)
    d.mkdir(parents=True, exist_ok=True)
    kp = d / f"kin_{tag}{kin_ext}"
    if kin_ext in (".xlsx", ".xls"):
        kin.to_excel(kp, index=False)
    elif kin_ext == ".tsv":
        kin.to_csv(kp, sep="\t", index=False)
    elif kin_ext == ".parquet":
        kin.to_parquet(kp, index=False)
    elif kin_ext == ".json":
        kin.to_json(kp, orient="records")
    else:
        kin.to_csv(kp, index=False)
    wp = d / f"wm_{tag}.csv"
    wm.to_csv(wp, index=False)
    cp = d / f"cal_{tag}.csv"
    cal.to_csv(cp, index=False)
    return {"kinetics_table": str(kp), "well_map": str(wp), "standard_curve": str(cp)}


def _golden_params(**overrides):
    p = {
        "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0, "dilution_factor": 2.0,
        "output_unit": "umol_per_kg_per_h", "n_bootstrap": 60,
        "cal_sample_id_column": "sample_id",
        "inhibition_efficiency": 1.0, "inhibition_efficiency_verified": True, "inhibitor_quenching_checked": True,
    }
    p.update(overrides)
    return p


def _well_df(rr, od):
    return pd.read_csv(find_output(rr, od, "well_activity_results_csv"))


def _summary_df(rr, od):
    return pd.read_csv(find_output(rr, od, "enzyme_activity_summary_csv"))


def _cli_env(runner_cfg: dict | None = None) -> dict:
    cfg = runner_cfg or json.loads(DEFAULT_RUNNER_CFG.read_text(encoding="utf-8"))
    env = dict(os.environ)
    env["TANLI_RUNNER_CONFIG"] = str(DEFAULT_RUNNER_CFG)
    env["GNUPGHOME"] = cfg.get("gnupg_home") or env.get("GNUPGHOME", "")
    env["PATH"] = f"{cfg.get('qiime_prefix', '')}/bin:/usr/bin:/bin"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["MPLBACKEND"] = "Agg"
    for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        env[pk] = "http://127.0.0.1:9"
    for nk in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
        env[nk] = ""
    return env


def _run_cli(args, env, cwd: Path, expected_rc=None):
    proc = subprocess.run(["/usr/bin/python3", "-B", str(SKILL_CLI)] + [str(a) for a in args],
                          capture_output=True, text=True, env=env, cwd=str(cwd), timeout=300)
    obj = json.loads(proc.stdout)
    if expected_rc is not None:
        assert proc.returncode == expected_rc, f"CLI {args[:1]} rc={proc.returncode} expected {expected_rc}: {obj} stderr={proc.stderr[-500:]}"
    return proc.returncode, obj


def test_spectra__plate_fluor__enzyme_kinetics_positive(run_preset, tmp_path):
    kin, wm, cal = _golden_tables()
    inputs = _write_inputs(tmp_path, kin, wm, cal, "pos")
    params = _golden_params()
    rr, od = run_preset(PID, inputs, params, "pos")
    assert rr["status"] == "succeeded" and rr["exit_code"] == 0
    assert_metrics_quality_schema(rr)
    validate_instance(rr, "run-result-v1")

    wdf = _well_df(rr, od).set_index("well")
    assert wdf.loc["A01", "activity_nmol_per_g_per_min"] == pytest.approx(50.0, rel=1e-12)
    assert wdf.loc["A01", "activity_value"] == pytest.approx(3000.0, rel=1e-12)
    assert wdf.loc["A02", "activity_value"] == pytest.approx(4200.0, rel=1e-12)
    assert wdf.loc["A03", "activity_value"] == pytest.approx(6000.0, rel=1e-12)
    assert wdf.loc["A03", "activity_umol_per_kg_per_h"] == pytest.approx(6000.0, rel=1e-12)
    assert wdf.loc["A03", "activity_nmol_per_g_per_min"] == pytest.approx(100.0, rel=1e-12)

    for w in ("A01", "A02", "A03"):
        assert wdf.loc[w, "window_t_start_min"] == pytest.approx(0.0, abs=1e-12)
        assert wdf.loc[w, "window_t_end_min"] == pytest.approx(5.0, abs=1e-12)
        assert int(wdf.loc[w, "window_n_points"]) == 6
        assert wdf.loc[w, "window_r_squared"] == pytest.approx(1.0, abs=1e-12)
        assert wdf.loc[w, "status"] == "OK"
        assert wdf.loc[w, "calibration_scope"] == "sample_matched"
        assert wdf.loc[w, "activity_ci_low"] == pytest.approx(wdf.loc[w, "activity_value"], rel=1e-10)
        assert wdf.loc[w, "activity_ci_high"] == pytest.approx(wdf.loc[w, "activity_value"], rel=1e-10)

    assert wdf.loc["A01", "rC_net_nmol_ml_min"] == pytest.approx(2.5, rel=1e-12)
    assert wdf.loc["A01", "k_I_per_min"] == pytest.approx(1.0, rel=1e-12)
    assert int(wdf.loc["A01", "n_inhibitor_wells_used"]) == 2
    assert wdf.loc["A01", "inhibitor_slope_sd_rfu_min"] == pytest.approx(0.2 * math.sqrt(2.0), rel=1e-10)
    assert wdf.loc["A03", "rC_net_nmol_ml_min"] == pytest.approx(5.0, rel=1e-12)
    assert wdf.loc["A03", "cal_group_key"] == "S2" and wdf.loc["A03", "b_cal"] == pytest.approx(1.0, rel=1e-12)
    assert pd.isna(wdf.loc["A03", "inhibitor_slope_sd_rfu_min"])
    assert wdf.loc["A01", "m_dry_eq_g"] == pytest.approx(0.02, rel=1e-12)
    assert wdf.loc["A03", "m_dry_eq_g"] == pytest.approx(0.025, rel=1e-12)

    sdf = _summary_df(rr, od).set_index("sample_id")
    assert set(sdf.index) == {"S1", "S2"}
    assert sdf.loc["S1", "mean_activity"] == pytest.approx(3600.0, rel=1e-12)
    assert sdf.loc["S1", "sd_between_technical_wells"] == pytest.approx(600.0 * math.sqrt(2.0), rel=1e-12)
    assert int(sdf.loc["S1", "n_quantified_wells"]) == 2
    assert int(sdf.loc["S2", "n_quantified_wells"]) == 1
    assert pd.isna(sdf.loc["S2", "sd_between_technical_wells"])
    assert sdf.loc["S2", "between_well_sd_status"] == "NOT_EVALUABLE_SINGLE_OR_NO_WELL"
    assert sdf.loc["S2", "mean_activity_umol_per_kg_per_h"] == pytest.approx(6000.0, rel=1e-12)

    fits = pd.read_csv(find_output(rr, od, "well_window_fits_csv"))
    assert "C01" in set(fits["well"])
    c01_fit = fits[fits["well"] == "C01"].iloc[0]
    assert c01_fit["slope_rfu_per_min"] == pytest.approx(0.4, rel=1e-10)

    prof = pd.read_csv(find_output(rr, od, "sliding_window_diagnostics_csv"))
    assert len(prof) > 0 and {"well", "t_center_min", "slope_rfu_per_min", "is_selected_window"}.issubset(prof.columns)

    cal_rep = read_output_json(rr, od, "calibration_report_json")
    assert cal_rep["groups"]["S1"]["b_cal"] == pytest.approx(2.0, rel=1e-12)
    assert cal_rep["groups"]["S2"]["b_cal"] == pytest.approx(1.0, rel=1e-12)
    m_rep = read_output_json(rr, od, "method_report_json")
    assert m_rep["assay_conditions_strenda_style"]["temperature_c"] is None
    assert m_rep["exclusions"]["nonfinite_signal_points_excluded"] == 3

    out_names = {o["name"] for o in rr["outputs"]}
    expected_names = {
        "enzyme_activity_summary_csv", "well_activity_results_csv", "well_window_fits_csv",
        "sliding_window_diagnostics_csv", "calibration_report_json", "method_report_json",
        "kinetics_fit_diagnostics_png", "calibration_curve_png",
    }
    assert out_names == expected_names
    for o in rr["outputs"]:
        p = Path(od) / o["path"]
        assert p.is_file() and p.stat().st_size > 100
        assert len(o["sha256"]) == 64

    assert rr["diagnostics"]["assumptions"]["failed"] == []
    assert rr["diagnostics"]["assumptions"]["not_evaluable"] == []
    assert rr["diagnostics"]["assumptions"]["passed"]
    assert all(p["status"] == "PASS" for p in rr["diagnostics"]["postchecks"]), rr["diagnostics"]["postchecks"]
    assert rr["sensitivity_consistency"] == "consistent"
    assert rr["diagnostics"]["n_experimental_units"] == 2
    assert rr["diagnostics"]["n_observations"] == 18


def test_spectra__plate_fluor__enzyme_kinetics_eta_half_self_consistent_and_phase_shift(run_preset, tmp_path):
    cal = pd.DataFrame({"concentration": [0, 5, 10, 20, 40, 60], "signal": [10 + 2 * c for c in [0, 5, 10, 20, 40, 60]]})
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    rows = []
    for t in np.linspace(0.0, 10.0, 21):
        rows.append({"well": "A01", "time": float(t), "fluorescence": 100.0 + 9.0 * float(t)})
        t_i = float(t) + 0.37
        rows.append({"well": "B01", "time": t_i, "fluorescence": 90.0 + 5.0 * t_i})
    kin = pd.DataFrame(rows)
    inputs = _write_inputs(tmp_path, kin, wm, cal, "eta")
    base_params = {
        "inhibition_efficiency": 0.5, "inhibition_efficiency_verified": True, "inhibitor_quenching_checked": True,
        "dilution_factor": 1.0, "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0, "n_bootstrap": 40,
    }
    rr, od = run_preset(PID, inputs, base_params, "eta05")
    assert rr["status"] == "succeeded"
    w = _well_df(rr, od).iloc[0]
    assert w["slope_rfu_per_min"] == pytest.approx(9.0, rel=1e-12)
    assert w["k_I_per_min"] == pytest.approx(5.0, rel=1e-12)
    assert w["rC_net_nmol_ml_min"] == pytest.approx(4.0, rel=1e-12)
    assert w["activity_nmol_per_g_per_min"] == pytest.approx(40.0, rel=1e-12)
    assert w["activity_value"] == pytest.approx(2400.0, rel=1e-12)
    assert w["activity_value"] != pytest.approx(1200.0, rel=1e-3)

    p_naive_eta1 = dict(base_params, inhibition_efficiency=1.0)
    rr2, od2 = run_preset(PID, inputs, p_naive_eta1, "eta1_naive")
    w2 = _well_df(rr2, od2).iloc[0]
    assert w2["activity_value"] == pytest.approx(1200.0, rel=1e-12)

    p_unver = dict(base_params, inhibition_efficiency_verified=False)
    rr3, _ = run_preset(PID, inputs, p_unver, "eta_unver")
    assert rr3["status"] == "succeeded"
    assert rr3["diagnostics"]["assumptions"]["not_evaluable"] != []


def test_spectra__plate_fluor__enzyme_kinetics_layouts_units_moisture_and_extract(run_preset, tmp_path):
    t_min = np.linspace(0.0, 10.0, 21)
    kin_long = pd.DataFrame(
        [{"well": "A01", "time": float(t), "fluorescence": 50.0 + 4.0 * float(t)} for t in t_min]
        + [{"well": "B01", "time": float(t), "fluorescence": 20.0 + 1.0 * float(t)} for t in t_min]
    )
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    cal = pd.DataFrame({"concentration": [0, 2, 4, 8, 10], "signal": [5 + 2 * c for c in [0, 2, 4, 8, 10]]})
    common = {
        "dilution_factor": 1.0, "inhibition_efficiency": 1.0, "inhibition_efficiency_verified": True,
        "inhibitor_quenching_checked": True, "n_bootstrap": 0,
    }

    # 1) long in seconds
    kin_s = kin_long.copy()
    kin_s["time"] = kin_s["time"] * 60.0
    in_s = _write_inputs(tmp_path / "s", kin_s, wm, cal, "s")
    r_s, od_s = run_preset(PID, in_s, dict(common, time_unit="s", soil_dry_mass_g=0.04, reaction_volume_ul=100.0), "long_s")
    # rC_net = (4-1)/2 = 1.5 nmol/mL/min; V=0.1 mL -> 0.15 nmol/min; /0.04 g = 3.75 nmol/g/min -> *60 = 225 umol/kg/h
    assert _well_df(r_s, od_s).iloc[0]["activity_value"] == pytest.approx(225.0, rel=1e-12)

    # 2) wide_time_rows TSV
    wide_rows = kin_long.pivot(index="time", columns="well", values="fluorescence").reset_index()
    in_wr = _write_inputs(tmp_path / "wr", wide_rows, wm, cal, "wr", kin_ext=".tsv")
    r_wr, od_wr = run_preset(PID, in_wr, dict(common, input_layout="wide_time_rows", soil_dry_mass_g=0.04, reaction_volume_ul=100.0), "wide_rows")
    assert _well_df(r_wr, od_wr).iloc[0]["activity_value"] == pytest.approx(225.0, rel=1e-12)

    # 3) wide_time_cols XLSX with T_ prefix and extra notes column
    wide_cols = pd.DataFrame({"well": ["A01", "B01"], "notes": ["sample well", "bg well"]})
    for i, t in enumerate(t_min):
        wide_cols[f"T_{t:g}"] = [
            float(kin_long[(kin_long["well"] == "A01") & (kin_long["time"] == t)]["fluorescence"].iloc[0]),
            float(kin_long[(kin_long["well"] == "B01") & (kin_long["time"] == t)]["fluorescence"].iloc[0]),
        ]
    d_x = tmp_path / "wc"
    d_x.mkdir(parents=True, exist_ok=True)
    kp_x = d_x / "plate.xlsx"
    with pd.ExcelWriter(kp_x) as writer:
        pd.DataFrame({"info": ["ignore"]}).to_excel(writer, sheet_name="Meta", index=False)
        wide_cols.to_excel(writer, sheet_name="Plate1", index=False)
    wp_x = d_x / "wm.csv"; wm.to_csv(wp_x, index=False)
    cp_x = d_x / "cal.csv"; cal.to_csv(cp_x, index=False)
    in_wc = {"kinetics_table": str(kp_x), "well_map": str(wp_x), "standard_curve": str(cp_x)}
    r_wc, od_wc = run_preset(PID, in_wc, dict(common, input_layout="wide_time_cols", time_header_prefix="T_",
                                               input_sheet="Plate1", soil_dry_mass_g=0.04, reaction_volume_ul=100.0), "wide_cols_xlsx")
    assert r_wc["status"] == "succeeded", r_wc.get("error")
    assert _well_df(r_wc, od_wc).iloc[0]["activity_value"] == pytest.approx(225.0, rel=1e-12)
    mr = read_output_json(r_wc, od_wc, "method_report_json")
    assert "notes" in mr["kinetics_load_meta"]["ignored_non_time_columns"]

    # 4) moisture dry_weight vs wet_weight equivalence (m_wet=1.2, m_dry=1.0)
    for basis, mfrac in (("dry_weight", 0.2), ("wet_weight", 1.0 / 6.0)):
        pm = dict(common, soil_dry_mass_g=None, soil_mass_wet_g=1.2, moisture_fraction=mfrac, moisture_basis=basis,
                  reaction_volume_ul=100.0)
        rm, odm = run_preset(PID, _write_inputs(tmp_path / f"m_{basis}", kin_long, wm, cal, basis), pm, f"m_{basis}")
        assert _well_df(rm, odm).iloc[0]["m_dry_eq_g"] == pytest.approx(1.0, rel=1e-12)
        assert _well_df(rm, odm).iloc[0]["activity_value"] == pytest.approx(1.5 * 0.1 / 1.0 * 60.0, rel=1e-12)

    # 5) extract_aliquot dry equivalent mass = 1.0 g * (200 uL / 1000) / 40 mL = 0.005 g
    wm_al = wm.copy()
    wm_al["sample_aliquot_ul"] = 200.0
    for use_wet in (False, True):
        pm_ex = dict(common, normalization_mode="extract_aliquot", reaction_volume_ul=200.0,
                     extract_volume_ml=40.0,
                     extract_dry_soil_g=(None if use_wet else 1.0),
                     extract_soil_mass_wet_g=(1.2 if use_wet else None),
                     moisture_fraction=(0.2 if use_wet else None), moisture_basis="dry_weight")
        re_, ode = run_preset(PID, _write_inputs(tmp_path / f"ex_{use_wet}", kin_long, wm_al, cal, f"ex{use_wet}"), pm_ex, f"ex{use_wet}")
        w_ex = _well_df(re_, ode).iloc[0]
        assert w_ex["m_dry_eq_g"] == pytest.approx(0.005, rel=1e-12)
        # rC_net = 1.5 nmol/mL/min, V=0.2 mL -> 0.3 nmol/min / 0.005 g = 60 nmol/g/min -> 3600 umol/kg/h
        assert w_ex["activity_value"] == pytest.approx(3600.0, rel=1e-12)

    # 6) concentration unit declarations equivalent (nmol/mL vs umol/L vs nmol/L)
    for unit_name, mult in (("nmol_per_mL", 1.0), ("umol_per_L", 1.0), ("pmol_per_uL", 1.0), ("nmol_per_L", 1000.0)):
        cal_u = pd.DataFrame({"concentration": [0, 2 * mult, 4 * mult, 8 * mult, 10 * mult],
                              "signal": [5 + 2 * c for c in [0, 2, 4, 8, 10]]})
        ru, odu = run_preset(PID, _write_inputs(tmp_path / f"u_{unit_name}", kin_long, wm, cal_u, unit_name),
                             dict(common, cal_conc_unit=unit_name, soil_dry_mass_g=0.04, reaction_volume_ul=100.0), f"u_{unit_name}")
        assert _well_df(ru, odu).iloc[0]["activity_value"] == pytest.approx(225.0, rel=1e-12)


def test_spectra__plate_fluor__enzyme_kinetics_external_ife_and_matrix_quench(run_preset, tmp_path):
    t = np.linspace(0.0, 6.0, 13)
    # Sample matrix quench factor = 10^(-(a_ex+a_em)/2) with a_ex=0.12, a_em=0.08 -> attenuates F
    a_ex, a_em = 0.12, 0.08
    atten = 10.0 ** (-(a_ex + a_em) / 2.0)
    true_a, true_b = 10.0, 2.0
    # True sample signal F_true(t) = 40 + 8*t; true inhibitor F_I_true(t) = 30 + 2*t -> net slope 6 RFU/min
    f_s_true = 40.0 + 8.0 * t
    f_i_true = 30.0 + 2.0 * t
    kin_obs = pd.DataFrame(
        [{"well": "A01", "time": float(ti), "fluorescence": float(f_s_true[i]) * atten} for i, ti in enumerate(t)]
        + [{"well": "B01", "time": float(ti), "fluorescence": float(f_i_true[i]) * atten} for i, ti in enumerate(t)]
    )
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    cal = pd.DataFrame({"concentration": [0, 2, 4, 8, 10, 20], "signal": [true_a + true_b * c for c in [0, 2, 4, 8, 10, 20]]})
    ife = pd.DataFrame([{"well": "A01", "a_ex": a_ex, "a_em": a_em}, {"well": "B01", "a_ex": a_ex, "a_em": a_em}])
    d = tmp_path / "ife"
    d.mkdir(parents=True, exist_ok=True)
    ife_p = d / "ife.csv"; ife.to_csv(ife_p, index=False)

    params = {
        "calibration_matrix_mode": "external_buffer", "soil_dry_mass_g": 0.01, "reaction_volume_ul": 200.0,
        "dilution_factor": 1.0, "inhibition_efficiency": 1.0, "inhibition_efficiency_verified": True,
        "inhibitor_quenching_checked": True, "n_bootstrap": 20,
    }
    inputs = _write_inputs(d, kin_obs, wm, cal, "ext")
    inputs["ife_absorbance_table"] = str(ife_p)
    rr, od = run_preset(PID, inputs, params, "ife_corr")
    assert rr["status"] == "succeeded", rr.get("error")
    w = _well_df(rr, od).iloc[0]
    assert w["slope_rfu_per_min"] == pytest.approx(8.0, rel=1e-12)
    # Net slope 6 RFU/min / b_cal 2 = 3 nmol/mL/min * 0.2 mL = 0.6 nmol/min / 0.01 g = 60 nmol/g/min -> 3600 umol/kg/h
    assert w["activity_value"] == pytest.approx(3600.0, rel=1e-12)
    fits = pd.read_csv(find_output(rr, od, "well_window_fits_csv"))
    assert bool(fits.set_index("well").loc["A01", "ife_applied"]) is True

    # Same attenuated sample data under matrix_matched (curve already measured in same matrix) must NOT multiply IFE:
    # If curve were attenuated by same factor, b_cal becomes true_b*atten and signal baseline attenuates too.
    cal_mm = cal.copy()
    cal_mm["signal"] = cal_mm["signal"] * atten
    cal_mm_p = d / "cal_mm.csv"; cal_mm.to_csv(cal_mm_p, index=False)
    rr_mm, od_mm = run_preset(PID, {**inputs, "standard_curve": str(cal_mm_p)},
                              dict(params, calibration_matrix_mode="matrix_matched"), "mm_no_double_ife")
    assert rr_mm["status"] == "succeeded"
    w_mm = _well_df(rr_mm, od_mm).iloc[0]
    assert w_mm["slope_rfu_per_min"] == pytest.approx(8.0 * atten, rel=1e-12)
    assert w_mm["activity_value"] == pytest.approx(3600.0, rel=1e-10)
    fits_mm = pd.read_csv(find_output(rr_mm, od_mm, "well_window_fits_csv"))
    assert bool(fits_mm.set_index("well").loc["A01", "ife_applied"]) is False

    # WLS inv_x2 on curved/heteroscedastic cal runs and reports weight mode
    cal_w = pd.DataFrame({"concentration": [0, 1, 2, 4, 8, 16, 32], "signal": [5.0, 8.1, 10.9, 17.0, 29.2, 53.1, 101.5]})
    rw, odw = run_preset(PID, _write_inputs(tmp_path / "wls", kin_obs, wm, cal_w, "wls"),
                         dict(params, cal_weight_mode="inv_x2"), "wls_invx2")
    assert rw["status"] == "succeeded"
    cal_rep = read_output_json(rw, odw, "calibration_report_json")
    assert cal_rep["groups"]["global"]["weight_mode"] == "inv_x2"
    assert cal_rep["groups"]["global"]["b_cal"] > 0
    assert_metrics_quality_schema(rw)


def test_spectra__plate_fluor__enzyme_kinetics_initial_window_beats_full_trace_on_curved_tail(run_preset, tmp_path):
    rng = np.random.default_rng(1234)
    t = np.linspace(0.0, 90.0, 91)
    k_bg, k_enz = 1.0, 6.0
    # Sample has initial lag (A=-24, tau=4) and late substrate-depletion curvature after t=45
    f_s = 80.0 + (k_bg + k_enz) * t - 24.0 * (1.0 - np.exp(-t / 4.0)) - 0.02 * np.maximum(0.0, t - 45.0) ** 2
    f_i = 50.0 + k_bg * t
    f_s = f_s + rng.normal(0.0, 0.25, size=len(t))
    f_i = f_i + rng.normal(0.0, 0.15, size=len(t))
    kin = pd.DataFrame(
        [{"well": "A01", "time": float(ti), "fluorescence": float(f_s[i])} for i, ti in enumerate(t)]
        + [{"well": "B01", "time": float(ti), "fluorescence": float(f_i[i])} for i, ti in enumerate(t)]
    )
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    cal = pd.DataFrame({"concentration": [0, 5, 10, 20, 40, 80], "signal": [10 + 2 * c for c in [0, 5, 10, 20, 40, 80]]})
    inputs = _write_inputs(tmp_path, kin, wm, cal, "curve")
    params = {
        "soil_dry_mass_g": 0.01, "reaction_volume_ul": 200.0, "dilution_factor": 1.0, "n_bootstrap": 30,
        "inhibition_efficiency": 1.0, "inhibition_efficiency_verified": True, "inhibitor_quenching_checked": True,
        "cal_min_r2": 0.99, "window_min_r2": 0.98,
    }
    rr, od = run_preset(PID, inputs, params, "curved_auto")
    assert rr["status"] == "succeeded", rr.get("error")
    w = _well_df(rr, od).iloc[0]
    assert w["status"] != "NOT_EVALUABLE"
    assert float(w["window_t_start_min"]) >= 8.0
    assert float(w["window_t_end_min"]) <= 60.0
    net_k_selected = float(w["slope_rfu_per_min"]) - float(w["k_I_per_min"])
    rel_err_sel = abs(net_k_selected - k_enz) / k_enz

    # Naive full-trace OLS net slope (computed from raw table over [0, 90])
    s_full = np.polyfit(kin[kin["well"] == "A01"]["time"], kin[kin["well"] == "A01"]["fluorescence"], 1)[0]
    i_full = np.polyfit(kin[kin["well"] == "B01"]["time"], kin[kin["well"] == "B01"]["fluorescence"], 1)[0]
    net_k_full = float(s_full) - float(i_full)
    rel_err_full = abs(net_k_full - k_enz) / k_enz
    assert rel_err_sel < 0.08, f"selected window net slope error too high: {net_k_selected} vs {k_enz}"
    assert rel_err_sel < rel_err_full * 0.5, (net_k_selected, net_k_full, k_enz)

    # Manual fixed window on central plateau [23, 33] (both equal-size neighbors also inside linear plateau) recovers net slope ~6 within 3%
    r_man, od_man = run_preset(PID, inputs, dict(params, window_strategy="manual_fixed", manual_t_start=23.0, manual_t_end=33.0), "manual_win")
    wm_row = _well_df(r_man, od_man).iloc[0]
    assert wm_row["window_selection_source"] == "user_manual_fixed"
    assert bool(wm_row["manual_window_gates_passed"]) is True
    net_k_man = float(wm_row["slope_rfu_per_min"]) - float(wm_row["k_I_per_min"])
    assert abs(net_k_man - k_enz) / k_enz < 0.03


def test_spectra__plate_fluor__enzyme_kinetics_property_invariances(run_preset, tmp_path):
    rng = np.random.default_rng(2026)
    t = np.linspace(0.0, 40.0, 41)
    base_rows = []
    for w, f0, k in (("A01", 50.0, 5.0), ("A02", 55.0, 5.4), ("B01", 20.0, 1.0), ("B02", 21.0, 1.2)):
        y = f0 + k * t + rng.normal(0.0, 0.08, size=len(t))
        base_rows.append(pd.DataFrame({"well": w, "time": t, "fluorescence": y}))
    kin0 = pd.concat(base_rows, ignore_index=True)
    wm0 = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "A02", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
        {"well": "B02", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    cal0 = pd.DataFrame({"concentration": [0, 2, 4, 8, 16, 32, 50], "signal": [8.0 + 2.5 * c for c in [0, 2, 4, 8, 16, 32, 50]]})
    base_p = {
        "soil_dry_mass_g": 0.02, "reaction_volume_ul": 200.0, "dilution_factor": 1.0,
        "inhibition_efficiency": 0.8, "inhibition_efficiency_verified": True, "inhibitor_quenching_checked": True,
        "n_bootstrap": 25, "random_seed": 11,
    }
    in0 = _write_inputs(tmp_path / "base", kin0, wm0, cal0, "b")
    r0, od0 = run_preset(PID, in0, base_p, "prop_base")
    assert r0["status"] == "succeeded", r0.get("error")
    w0 = _well_df(r0, od0).set_index("well").sort_index()
    s0 = _summary_df(r0, od0).set_index("sample_id")

    # (a) time origin and fluorescence offset shift invariance
    kin_t = kin0.copy()
    kin_t["time"] = kin_t["time"] + 37.5
    kin_t["fluorescence"] = kin_t["fluorescence"] + 1234.5
    rt, odt = run_preset(PID, _write_inputs(tmp_path / "tshift", kin_t, wm0, cal0, "t"), base_p, "prop_tshift")
    wt = _well_df(rt, odt).set_index("well").sort_index()
    for col in ("slope_rfu_per_min", "activity_value", "window_span_min"):
        assert np.allclose(wt[col].to_numpy(float), w0[col].to_numpy(float), rtol=1e-9, atol=1e-9), col
    assert np.allclose((wt["window_t_end_min"] - wt["window_t_start_min"]).to_numpy(), w0["window_span_min"].to_numpy(), rtol=1e-9)

    # (b) signal gain scaling invariance (sample, inhibitor and calibration all scaled by c)
    c_gain = 3.7
    kin_g = kin0.copy(); kin_g["fluorescence"] *= c_gain
    cal_g = cal0.copy(); cal_g["signal"] *= c_gain
    rg, odg = run_preset(PID, _write_inputs(tmp_path / "gain", kin_g, wm0, cal_g, "g"), base_p, "prop_gain")
    wg = _well_df(rg, odg).set_index("well").sort_index()
    assert np.allclose(wg["activity_value"].to_numpy(), w0["activity_value"].to_numpy(), rtol=1e-11)
    assert wg["window_t_start_min"].tolist() == w0["window_t_start_min"].tolist()
    assert wg["window_t_end_min"].tolist() == w0["window_t_end_min"].tolist()

    # (c) signal vs concentration fit space exact equivalence on same windows
    rc, odc = run_preset(PID, in0, dict(base_p, rate_fit_space="concentration"), "prop_conc_space")
    wc = _well_df(rc, odc).set_index("well").sort_index()
    assert np.allclose(wc["activity_value"].to_numpy(), w0["activity_value"].to_numpy(), rtol=1e-12, atol=1e-10)
    assert wc["window_t_start_min"].tolist() == w0["window_t_start_min"].tolist()
    assert wc["window_t_end_min"].tolist() == w0["window_t_end_min"].tolist()

    # (d) row order permutation invariance of input tables (including bootstrap with fixed seed)
    perm_k = kin0.sample(frac=1.0, random_state=99).reset_index(drop=True)
    perm_c = cal0.sample(frac=1.0, random_state=77).reset_index(drop=True)
    rp, odp = run_preset(PID, _write_inputs(tmp_path / "perm", perm_k, wm0.sample(frac=1.0, random_state=5).reset_index(drop=True), perm_c, "p"), base_p, "prop_perm")
    wp = _well_df(rp, odp).set_index("well").sort_index()
    assert np.allclose(wp["activity_value"].to_numpy(), w0["activity_value"].to_numpy(), rtol=1e-12, atol=1e-10)
    assert np.allclose(wp["activity_ci_low"].to_numpy(), w0["activity_ci_low"].to_numpy(), rtol=1e-12, atol=1e-10)

    # (e) dilution_factor parameter linearity and physical synchronous dilution restoration
    rd, odd = run_preset(PID, in0, dict(base_p, dilution_factor=2.0), "prop_d2")
    wd = _well_df(rd, odd).set_index("well").sort_index()
    assert np.allclose(wd["activity_value"].to_numpy(), 2.0 * w0["activity_value"].to_numpy(), rtol=1e-12)

    kin_dil = kin0.copy()
    for w, g in kin0.groupby("well"):
        f0 = g.sort_values("time")["fluorescence"].iloc[0]
        idx = kin_dil["well"] == w
        kin_dil.loc[idx, "fluorescence"] = f0 + (kin_dil.loc[idx, "fluorescence"] - f0) / 2.0
    rdil, oddil = run_preset(PID, _write_inputs(tmp_path / "phys_dil", kin_dil, wm0, cal0, "pd"), dict(base_p, dilution_factor=2.0), "prop_phys_dil")
    wdil = _well_df(rdil, oddil).set_index("well").sort_index()
    assert np.allclose(wdil["activity_value"].to_numpy(), w0["activity_value"].to_numpy(), rtol=1e-9, atol=1e-8)

    # (f) OLS slope linearity identity slope(F_S - F_I) == slope(F_S) - slope(F_I) on shared grid
    a_vals = kin0[kin0["well"] == "A01"].sort_values("time")["fluorescence"].to_numpy()
    b_vals = kin0[kin0["well"] == "B01"].sort_values("time")["fluorescence"].to_numpy()
    tv = kin0[kin0["well"] == "A01"].sort_values("time")["time"].to_numpy()
    s_diff = np.polyfit(tv, a_vals - b_vals, 1)[0]
    s_sep = np.polyfit(tv, a_vals, 1)[0] - np.polyfit(tv, b_vals, 1)[0]
    assert s_diff == pytest.approx(s_sep, rel=1e-12, abs=1e-12)
    s_deltaf = np.polyfit(tv, a_vals - a_vals[0], 1)[0]
    assert s_deltaf == pytest.approx(np.polyfit(tv, a_vals, 1)[0], rel=1e-12)

    # (g) early reference sensitivity returns schema-valid enum on clean linear plateau
    assert r0["sensitivity_consistency"] in ("consistent", "direction_consistent_magnitude_varies", "direction_disagrees")


def test_spectra__plate_fluor__enzyme_kinetics_reject_background_and_well_map_gates(run_preset, tmp_path):
    kin, wm, cal = _golden_tables()
    # Only keep wells for S1 and a partial S2 sample without inhibitor in layout
    wm_sub = wm[wm["well"].isin(["A01", "B01", "A03"])].copy()
    kin_sub = kin[kin["well"].isin(["A01", "B01", "A03"])].copy()
    inputs = _write_inputs(tmp_path / "sub", kin_sub, wm_sub, cal, "sub")
    r1, _ = run_preset(PID, inputs, _golden_params(), "miss_bg_block")
    assert r1["status"] == "failed" and r1["error"]["code"] == "INHIBITOR_BACKGROUND_MISSING"

    # Explicit fallback: S2 allowed unsubtracted with flags; S1 remains background-corrected
    r2, od2 = run_preset(PID, inputs, _golden_params(allow_unsubtracted_fallback=True), "miss_bg_fallback")
    assert r2["status"] == "succeeded", r2.get("error")
    w2 = _well_df(r2, od2).set_index("well")
    assert bool(w2.loc["A01", "background_corrected"]) is True and bool(w2.loc["A01", "unsubtracted_background_used"]) is False
    assert bool(w2.loc["A03", "unsubtracted_background_used"]) is True and bool(w2.loc["A03", "background_corrected"]) is False
    # Exact for A03 unsubtracted: rC_S = 6.0/1 = 6.0, rC_I = 0 -> rC_net=6.0 * 0.25 mL = 1.5 nmol/min * D=2 / 0.025 g = 120 nmol/g/min -> 7200 umol/kg/h
    assert w2.loc["A03", "activity_value"] == pytest.approx(7200.0, rel=1e-10)
    assert w2.loc["A03", "rC_I_nmol_ml_min"] == pytest.approx(0.0) and w2.loc["A03", "rC_S_nmol_ml_min"] == pytest.approx(6.0, rel=1e-12)
    pcs = {p["code"]: p["status"] for p in r2["diagnostics"]["postchecks"]}
    assert pcs["inhibitor_background_paired_or_explicitly_flagged"] == "WARN"
    assert r2["diagnostics"]["assumptions"]["not_evaluable"] != []

    # Unsubtracted mode without authorization flag
    r3, _ = run_preset(PID, inputs, _golden_params(background_mode="unsubtracted_only_if_authorized", allow_unsubtracted_fallback=False), "unsub_unauth")
    assert r3["status"] == "failed" and r3["error"]["code"] == "UNSUBTRACTED_MODE_NOT_AUTHORIZED"

    # Cross-sample inhibitor cannot be borrowed (inhibitors belong to OTHER)
    wm_cross = wm_sub.copy()
    wm_cross.loc[wm_cross["well_role"] == "inhibitor_control", "sample_id"] = "OTHER"
    r4, _ = run_preset(PID, _write_inputs(tmp_path / "cross", kin_sub, wm_cross, cal, "cross"), _golden_params(), "cross_bg")
    assert r4["status"] == "failed" and r4["error"]["code"] == "INHIBITOR_BACKGROUND_MISSING"

    # Unmapped kinetics well default error, opt-in ignore with log
    kin_extra = kin.copy()
    extra_rows = pd.DataFrame([{"well": "Z99", "time": float(t), "fluorescence": 10.0 + t} for t in range(6)])
    kin_extra = pd.concat([kin_extra, extra_rows], ignore_index=True)
    r5, _ = run_preset(PID, _write_inputs(tmp_path / "unm", kin_extra, wm, cal, "unm"), _golden_params(), "unmapped_err")
    assert r5["status"] == "failed" and r5["error"]["code"] == "WELL_ROLE_UNDECLARED"
    r6, od6 = run_preset(PID, _write_inputs(tmp_path / "unm2", kin_extra, wm, cal, "unm2"), _golden_params(unmapped_kinetics_well_policy="ignore_with_log"), "unmapped_ok")
    assert r6["status"] == "succeeded"
    assert "Z99" in read_output_json(r6, od6, "method_report_json")["exclusions"]["unmapped_kinetics_wells_ignored"]

    # Skill CLI preflight subprocess gates
    env = _cli_env()
    r_cli = subprocess.run(["/usr/bin/python3", "-B", "-S", str(SKILL_CLI), "preflight", "--preset", PID,
                            "--inputs", json.dumps(inputs), "--params", json.dumps({"soil_dry_mass_g": 0.02})],
                           capture_output=True, text=True, env=env, cwd=str(tmp_path), timeout=60)
    obj = json.loads(r_cli.stdout)
    assert r_cli.returncode == 2 and obj["runnable"] is False
    assert any(b["code"] == "INHIBITOR_BACKGROUND_MISSING" for b in obj["blocks"])

    r_cli2 = subprocess.run(["/usr/bin/python3", "-B", "-S", str(SKILL_CLI), "preflight", "--preset", PID,
                             "--inputs", json.dumps({"kinetics_table": inputs["kinetics_table"]})],
                            capture_output=True, text=True, env=env, cwd=str(tmp_path), timeout=60)
    obj2 = json.loads(r_cli2.stdout)
    assert obj2["runnable"] is False and any(b["code"] == "MISSING_REQUIRED_INPUT" for b in obj2["blocks"])


def test_spectra__plate_fluor__enzyme_kinetics_reject_calibration_and_units(run_preset, tmp_path):
    t = np.linspace(0.0, 5.0, 6)
    kin = pd.DataFrame(
        [{"well": "A01", "time": float(ti), "fluorescence": 50 + 6 * float(ti)} for ti in t]
        + [{"well": "B01", "time": float(ti), "fluorescence": 30 + 1 * float(ti)} for ti in t]
    )
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    # Negative slope calibration
    cal_neg = pd.DataFrame({"concentration": [0, 2, 4, 8, 10], "signal": [50 - 2 * c for c in [0, 2, 4, 8, 10]]})
    rn, odn = run_preset(PID, _write_inputs(tmp_path / "neg", kin, wm, cal_neg, "neg"), _golden_params(cal_sample_id_column=None), "cal_neg")
    assert rn["status"] == "succeeded"
    wn = _well_df(rn, odn).iloc[0]
    assert pd.isna(wn["activity_value"]) and wn["status"] == "NOT_EVALUABLE"
    pcs = {p["code"]: p["status"] for p in rn["diagnostics"]["postchecks"]}
    assert pcs["cal_slope_positive_and_r2_ok"] == "FAIL"

    # High-concentration curvature: auto-prefix cuts high levels cleanly; auto_prefix=False rejects whole curve
    conc = [0, 1, 2, 3, 4, 5, 6, 8, 10, 20, 30, 40]
    sig = [5.0 + 2.0 * c for c in conc]
    sig[-3] = 5.0 + 2.0 * 10 - 18.0
    sig[-2] = 5.0 + 2.0 * 20 - 90.0
    sig[-1] = 5.0 + 2.0 * 40 - 350.0
    cal_bent = pd.DataFrame({"concentration": conc, "signal": sig})
    p_common = dict(_golden_params(cal_sample_id_column=None, soil_dry_mass_g=0.01, dilution_factor=1.0))
    ra, oda = run_preset(PID, _write_inputs(tmp_path / "cp", kin, wm, cal_bent, "cp"), p_common, "cal_auto_prefix")
    assert ra["status"] == "succeeded"
    rep_a = read_output_json(ra, oda, "calibration_report_json")["groups"]["global"]
    assert rep_a["status"] == "OK" and rep_a["r_squared"] >= 0.99 and rep_a["b_cal"] == pytest.approx(2.0, rel=0.02)
    drop_vals = set(round(d["concentration_nmol_ml"], 8) for d in rep_a["dropped_points_sample"])
    assert len(rep_a["dropped_points_sample"]) > 0
    assert rep_a["conc_max_used"] < max(drop_vals)
    # Whole concentration levels kept or dropped together (no duplicate-level splitting)
    cal_bent_rep = pd.concat([cal_bent.assign(r=1), cal_bent.assign(r=2)], ignore_index=True).drop(columns=["r"])
    cal_rep_p = tmp_path / "cp_rep.csv"; cal_bent_rep.to_csv(cal_rep_p, index=False)
    in_cpr = _write_inputs(tmp_path / "cpr", kin, wm, cal_bent, "cpr")
    rb, odb = run_preset(PID, {**in_cpr, "standard_curve": str(cal_rep_p)}, p_common, "cal_rep_levels")
    rep_b = read_output_json(rb, odb, "calibration_report_json")["groups"]["global"]
    used_min, used_max = rep_b["conc_min_used"], rep_b["conc_max_used"]
    kept_concs = set(round(float(c), 8) for c in conc if used_min - 1e-9 <= float(c) <= used_max + 1e-9)
    dropped_concs = set(round(d["concentration_nmol_ml"], 8) for d in rep_b["dropped_points_sample"])
    assert kept_concs.isdisjoint(dropped_concs), (kept_concs, dropped_concs)

    r_noauto, od_na = run_preset(PID, _write_inputs(tmp_path / "cnp", kin, wm, cal_bent, "cnp"), dict(p_common, cal_auto_prefix=False), "cal_no_prefix")
    rep_na = read_output_json(r_noauto, od_na, "calibration_report_json")["groups"]["global"]
    assert rep_na["status"] == "NOT_EVALUABLE"
    assert pd.isna(_well_df(r_noauto, od_na).iloc[0]["activity_value"])

    # extract_aliquot missing parameters blocks
    rex, _ = run_preset(PID, _write_inputs(tmp_path / "exbad", kin, wm, cal_bent, "exbad"),
                        dict(p_common, normalization_mode="extract_aliquot"), "ex_bad")
    assert rex["status"] == "failed" and rex["error"]["code"] == "EXTRACT_PARAMETERS_REQUIRED"

    # require_sample_matched_cal without sample-matched curves blocks
    r_mm, _ = run_preset(PID, _write_inputs(tmp_path / "mmreq", kin, wm, cal_bent, "mmr"),
                         dict(p_common, require_sample_matched_cal=True), "mm_required")
    assert r_mm["status"] == "failed" and r_mm["error"]["code"] == "SAMPLE_MATCHED_CAL_MISSING"


def test_spectra__plate_fluor__enzyme_kinetics_reject_windows_and_time_gates(run_preset, tmp_path):
    t = np.linspace(0.0, 15.0, 61)
    f_curve = 100.0 + 20.0 * t - 2.0 * t * t
    kin_c = pd.DataFrame(
        [{"well": "A01", "time": float(ti), "fluorescence": float(f_curve[i])} for i, ti in enumerate(t)]
        + [{"well": "B01", "time": float(ti), "fluorescence": 20.0 + 0.5 * float(ti)} for ti in t]
    )
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    cal = pd.DataFrame({"concentration": [0, 5, 10, 20, 40], "signal": [10 + 2 * c for c in [0, 5, 10, 20, 40]]})
    p_base = dict(_golden_params(cal_sample_id_column=None, soil_dry_mass_g=0.01, dilution_factor=1.0),
                  min_window_points=8, min_window_duration_min=5.0, n_bootstrap=0)
    inputs = _write_inputs(tmp_path, kin_c, wm, cal, "curv")

    r1, od1 = run_preset(PID, inputs, p_base, "no_lin_win")
    assert r1["status"] == "succeeded"
    w1 = _well_df(r1, od1).iloc[0]
    assert w1["window_status"] == "NOT_EVALUABLE" and pd.isna(w1["activity_value"])
    assert "NO_LINEAR_WINDOW_PASSED_GATES" in w1["reason_codes"]
    pcs1 = {p["code"]: p["status"] for p in r1["diagnostics"]["postchecks"]}
    assert pcs1["selected_windows_meet_linearity_gates"] == "NOT_EVALUABLE"

    r2, od2 = run_preset(PID, inputs, dict(p_base, allow_fallback_window=True), "fallback_win")
    w2 = _well_df(r2, od2).iloc[0]
    assert w2["window_selection_source"] == "exploratory_fallback_unvalidated"
    assert w2["status"] == "OK_WITH_WARNINGS"
    pcs2 = {p["code"]: p["status"] for p in r2["diagnostics"]["postchecks"]}
    assert pcs2["selected_windows_meet_linearity_gates"] == "WARN"

    # manual_fixed missing bounds blocked in plugin preflight
    r3, _ = run_preset(PID, inputs, dict(p_base, window_strategy="manual_fixed"), "man_missing")
    assert r3["status"] == "failed" and r3["error"]["code"] == "MANUAL_WINDOW_BOUNDS_REQUIRED"

    # manual_fixed window too narrow (only 1 point inside [2.0, 2.3] with step 0.25 -> 2 points)
    r4, _ = run_preset(PID, inputs, dict(p_base, window_strategy="manual_fixed", manual_t_start=2.0, manual_t_end=2.2, min_window_duration_min=None), "man_few")
    assert r4["status"] == "failed" and r4["error"]["code"] == "MANUAL_WINDOW_INSUFFICIENT_POINTS"

    # Duplicate time point policy error vs mean
    kin_dup = pd.concat([kin_c, pd.DataFrame([{"well": "A01", "time": 3.0, "fluorescence": float(f_curve[np.argmin(np.abs(t - 3.0))])}])], ignore_index=True)
    in_dup = _write_inputs(tmp_path / "dup", kin_dup, wm, cal, "dup")
    r5, _ = run_preset(PID, in_dup, p_base, "dup_err")
    assert r5["status"] == "failed" and r5["error"]["code"] == "DUPLICATE_TIME_POINT"
    r6, od6 = run_preset(PID, in_dup, dict(p_base, duplicate_time_policy="mean", window_min_r2=0.5, allow_fallback_window=True, min_window_duration_min=None, min_window_points=5), "dup_mean")
    assert r6["status"] == "succeeded"
    mr6 = read_output_json(r6, od6, "method_report_json")
    assert mr6["exclusions"]["duplicate_time_points_averaged"] == 1


def test_spectra__plate_fluor__enzyme_kinetics_negative_rate_photobleaching_and_nonfinite(run_preset, tmp_path):
    t = np.linspace(0.0, 8.0, 9)
    # Sample slope 0.5, inhibitor slope 2.0 -> net negative slope -1.5 RFU/min retained (not clamped)
    kin = pd.DataFrame(
        [{"well": "A01", "time": float(ti), "fluorescence": 50.0 + 0.5 * float(ti)} for ti in t]
        + [{"well": "B01", "time": float(ti), "fluorescence": 20.0 + 2.0 * float(ti)} for ti in t]
    )
    # Add nonfinite fluorescence point outside window at end with huge outlier to test exclusion
    extra = pd.DataFrame([
        {"well": "A01", "time": 9.0, "fluorescence": float("nan")},
        {"well": "A01", "time": 10.0, "fluorescence": 99999.0},
    ])
    kin_all = pd.concat([kin, extra], ignore_index=True)
    wm = pd.DataFrame([
        {"well": "A01", "well_role": "sample", "sample_id": "S1"},
        {"well": "B01", "well_role": "inhibitor_control", "sample_id": "S1"},
    ])
    cal = pd.DataFrame({"concentration": [0, 2, 4, 8, 10, 20], "signal": [10 + 2 * c for c in [0, 2, 4, 8, 10, 20]]})
    params = dict(_golden_params(cal_sample_id_column=None, soil_dry_mass_g=0.02, dilution_factor=1.0), n_bootstrap=20)
    rr, od = run_preset(PID, _write_inputs(tmp_path, kin_all, wm, cal, "neg"), params, "neg_retained")
    assert rr["status"] == "succeeded"
    w = _well_df(rr, od).iloc[0]
    # Window [0..8] slope 0.5 net (0.5-2.0)/2 = -0.75 nmol/mL/min * 0.2 mL = -0.15 nmol/min /0.02 g = -7.5 nmol/g/min -> -450 umol/kg/h
    assert w["window_t_start_min"] == pytest.approx(0.0) and w["window_t_end_min"] == pytest.approx(8.0)
    assert w["activity_value"] == pytest.approx(-450.0, rel=1e-12)
    assert str(w["negative_net_rate"]).lower() == "true"
    assert w["status"] == "OK_WITH_WARNINGS"
    pcs = {p["code"]: p["status"] for p in rr["diagnostics"]["postchecks"]}
    assert pcs["negative_or_nonsignificant_or_cal_span_flags_surfaced"] == "WARN"
    mr = read_output_json(rr, od, "method_report_json")
    assert mr["exclusions"]["nonfinite_signal_points_excluded"] == 1

    # Photobleaching background negative slope k_I = -1.0, sample k_S = 4.0 -> net = 5.0 RFU/min (higher after drift correction)
    kin_pb = pd.DataFrame(
        [{"well": "A01", "time": float(ti), "fluorescence": 50.0 + 4.0 * float(ti)} for ti in t]
        + [{"well": "B01", "time": float(ti), "fluorescence": 200.0 - 1.0 * float(ti)} for ti in t]
    )
    rpb, odpb = run_preset(PID, _write_inputs(tmp_path / "pb", kin_pb, wm, cal, "pb"), params, "photobleach")
    wpb = _well_df(rpb, odpb).iloc[0]
    assert wpb["k_I_per_min"] == pytest.approx(-1.0, rel=1e-12)
    assert wpb["rC_net_nmol_ml_min"] == pytest.approx(2.5, rel=1e-12)


def test_spectra__plate_fluor__enzyme_kinetics_x_axis_mode_non_rate_index_isolated(run_preset, tmp_path):
    kin, wm, cal = _golden_tables()
    inputs = _write_inputs(tmp_path, kin, wm, cal, "xax")
    p_time = _golden_params()
    rt, odt = run_preset(PID, inputs, p_time, "x_time")
    ri, odi = run_preset(PID, inputs, dict(p_time, x_axis_mode="intensity_change_vs_intensity"), "x_intens")
    wt = _well_df(rt, odt).set_index("well")
    wi = _well_df(ri, odi).set_index("well")
    for w in ("A01", "A02", "A03"):
        assert wi.loc[w, "activity_value"] == pytest.approx(wt.loc[w, "activity_value"], rel=1e-12)
        assert pd.isna(wt.loc[w, "relative_fluor_change_slope"])
        assert np.isfinite(float(wi.loc[w, "relative_fluor_change_slope"]))
    rel_metrics = [m for m in ri["metrics"] if str(m["metric_id"]).startswith("relative_fluor_change_index__")]
    assert len(rel_metrics) == 3
    for m in rel_metrics:
        assert m["unit"] == "RFU_per_RFU" and m["status"] == "WARN"
        assert m["details"]["is_time_rate"] is False and m["details"]["convertible_to_enzyme_activity"] is False


def test_spectra__plate_fluor__enzyme_kinetics_reject_skill_plan_binding_and_review_outcomes(tmp_path):
    env = _cli_env()
    kin, wm, cal = _golden_tables()
    in_base = _write_inputs(tmp_path / "e2e_data", kin, wm, cal, "e2e")

    def run_full(label: str, params: dict, expected_review: str):
        sdir = tmp_path / label
        sdir.mkdir(parents=True, exist_ok=True)
        req = {"preset_id": PID, "inputs": in_base, "parameters": params}
        req_p = sdir / "req.json"
        req_p.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
        _, pf = _run_cli(["preflight", "--request", str(req_p)], env, sdir, expected_rc=0)
        assert pf["ok"] is True and pf["runnable"] is True, pf
        _, pl = _run_cli(["plan", "--request", str(req_p), "--work-dir", str(sdir / "work"), "--runner-config", str(DEFAULT_RUNNER_CFG)], env, sdir, expected_rc=0)
        plan_path = pl["plan_path"]
        rc_un, un_obj = _run_cli(["run", "--plan", plan_path, "--work-dir", str(sdir / "work"), "--runner-config", str(DEFAULT_RUNNER_CFG)], env, sdir)
        assert rc_un != 0 and (un_obj.get("error") or {}).get("code") == "HUMAN_APPROVAL_REQUIRED_OR_INVALID"
        for gate in pl["human_gates_required"]:
            _run_cli(["approve", "--plan", plan_path, "--gate", gate, "--option-id", "approve_reviewed_plan",
                      "--choice", "approve", "--actor-type", "test_automation_approver",
                      "--rationale", f"plate fluor {label} reviewed"], env, sdir, expected_rc=0)
        rc_r, r_obj = _run_cli(["run", "--plan", plan_path, "--work-dir", str(sdir / "work"), "--runner-config", str(DEFAULT_RUNNER_CFG)], env, sdir)
        assert rc_r == 0 and r_obj.get("status") == "succeeded", r_obj
        rr_path = Path(r_obj["run_result_path"])
        res_dir = Path(r_obj["result_dir"])
        _, rev = _run_cli(["review", "--plan", plan_path, "--run-result", str(rr_path), "--result-dir", str(res_dir),
                           "--out-dir", str(sdir / "review")], env, sdir, expected_rc=0)
        rev_doc = json.loads((sdir / "review" / "review_report.json").read_text(encoding="utf-8"))
        assert rev_doc["outcome"] == expected_review, (label, rev_doc["outcome"], rev_doc["summary_zh"])
        _, ev = _run_cli(["export-evidence", "--plan", plan_path, "--run-result", str(rr_path), "--review", str(sdir / "review" / "review_report.json"),
                          "--result-dir", str(res_dir), "--out-dir", str(sdir / "evidence")], env, sdir, expected_rc=0)
        eb = json.loads((sdir / "evidence" / "evidence-bundle.json").read_text(encoding="utf-8"))
        validate_instance(eb, "evidence-bundle-v1")
        validate_instance(json.loads((sdir / "review" / "review_report.json").read_text(encoding="utf-8")), "review-report-v1")
        validate_instance(json.loads((sdir / "evidence" / "provenance.json").read_text(encoding="utf-8")), "provenance-bundle-v1")
        confs = [c["confidence"] for c in eb["claims"]]
        if expected_review == "PASS":
            assert "tentative" not in confs and "downgraded" not in confs
        else:
            assert all(c in ("tentative", "downgraded", "low") for c in confs), confs
        return rev_doc

    clean_p = _golden_params(n_bootstrap=20)
    run_full("clean_verified", clean_p, "PASS")

    default_unver = _golden_params(n_bootstrap=20, inhibition_efficiency=None, inhibition_efficiency_verified=False, inhibitor_quenching_checked=False)
    run_full("default_unverified", default_unver, "WARN_HUMAN")
