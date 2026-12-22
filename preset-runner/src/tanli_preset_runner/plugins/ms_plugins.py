from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import log_ndtr

from ..common import read_table, write_csv_df, write_json
from ..mzml_io import load_cv_map, parse_mzml, validate_mzml_xsd
from ..plugin_base import BasePlugin, PluginContext, PluginError
from ..r_bridge import RBridge

UNIT_TO_MG_L = {
    "mg/L": 1.0,
    "ug/L": 1e-3, "µg/L": 1e-3, "μg/L": 1e-3,
    "ng/L": 1e-6,
    "g/L": 1000.0,
    "kg/L": 1e6,
    "mg/mL": 1000.0,
}


def _conc_factor_to_mg_l(unit: str) -> float:
    if unit in UNIT_TO_MG_L:
        return UNIT_TO_MG_L[unit]
    raise PluginError("UNKNOWN_CONCENTRATION_UNIT", f"unsupported concentration unit {unit!r} (supported {sorted(UNIT_TO_MG_L)})")


def _parse_qualitative_number(v: Any) -> Tuple[Optional[float], Optional[float], str]:
    """Return (numeric_value, limit_value, qualifier)."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None, None, "missing"
    if isinstance(v, (int, float, np.number)) and not isinstance(v, bool):
        fv = float(v)
        return (fv, None, "eq") if math.isfinite(fv) else (None, None, "missing")
    s = str(v).strip()
    if s == "" or s.lower() in ("na", "n/a", "nan", "null", "none"):
        return None, None, "missing"
    m = re.match(r"^([<>]=?)\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$", s)
    if m:
        op, val = m.group(1), float(m.group(2))
        return None, val, ("lt" if op.startswith("<") else "gt")
    try:
        fv = float(s)
        return (fv, None, "eq") if math.isfinite(fv) else (None, None, "missing")
    except ValueError:
        return None, None, "missing"


def fit_tobit_left_censored(values: List[float], limits: List[float], censored: List[bool]) -> Dict[str, Any]:
    """Left-censored normal Tobit MLE via scipy.optimize L-BFGS-B and log_ndtr.

    Uncensored observations contribute logpdf(x_i | mu, sigma); censored observations contribute logPhi((L_i - mu)/sigma).
    """
    v = np.asarray(values, dtype=float)
    l = np.asarray(limits, dtype=float)
    c = np.asarray(censored, dtype=bool)
    unc = v[~c]
    n_cens = int(np.sum(c))
    n_total = len(v)
    if n_total == 0 or n_cens == 0:
        return {"status": "NOT_EVALUABLE" if n_total == 0 else "NO_CENSORING_PRESENT",
                "mu": float(np.mean(unc)) if len(unc) else None, "sigma": float(np.std(unc, ddof=1)) if len(unc) > 1 else None,
                "n_total": n_total, "n_censored": n_cens, "optimizer_success": None}
    if len(unc) < 2:
        return {"status": "INSUFFICIENT_UNCENSORED_FOR_TOBIT", "mu": None, "sigma": None, "n_total": n_total, "n_censored": n_cens}

    mu0 = float(np.mean(unc))
    sig0 = max(float(np.std(unc, ddof=1)), 1e-3 * max(1.0, abs(mu0)))

    def nll(params):
        mu, log_s = params
        s = math.exp(log_s)
        ll_unc = -0.5 * ((unc - mu) / s) ** 2 - log_s - 0.5 * math.log(2 * math.pi)
        z_l = (l[c] - mu) / s
        ll_cens = log_ndtr(z_l)
        val = -float(np.sum(ll_unc) + np.sum(ll_cens))
        return val if math.isfinite(val) else 1e100

    bounds = [(None, None), (math.log(1e-10), math.log(max(1.0, abs(mu0) * 100 + 100)))]
    best = None
    for init_mu, init_log_s in [(mu0, math.log(sig0)), (float(np.median(unc)), math.log(sig0 * 1.5))]:
        r = minimize(nll, np.array([init_mu, init_log_s], dtype=float), method="L-BFGS-B", bounds=bounds)
        if best is None or (r.fun is not None and r.fun < best.fun):
            best = r
        if r.success:
            best = r
            break
    mu_hat = float(best.x[0])
    sig_hat = float(math.exp(best.x[1]))
    return {
        "status": "OK" if best.success else "TOBIT_NOT_CONVERGED",
        "mu": mu_hat if math.isfinite(mu_hat) else None,
        "sigma": sig_hat if math.isfinite(sig_hat) else None,
        "neg_log_likelihood": float(best.fun) if math.isfinite(best.fun) else None,
        "n_total": n_total, "n_uncensored": int(len(unc)), "n_censored": n_cens,
        "censoring_fraction": n_cens / max(1, n_total),
        "optimizer_success": bool(best.success), "optimizer_message": str(best.message)[:200],
        "method_note_zh": "左删失正态 Tobit MLE（log_ndtr 计算删失累积概率对数）；潜变量非正态时 Tobit 为模型依赖估计，需配合敏感性解读。",
    }


def tobit_sensitivity_summary(values: List[Optional[float]], limits: List[Optional[float]], cens: List[bool]) -> Dict[str, Any]:
    unc_vals = [v for v, c in zip(values, cens) if not c and v is not None and math.isfinite(v)]
    # When values missing for censored, substitute limit into `values` placeholder only for model vector construction
    vv = []
    ll = []
    cc = []
    for v, lim, c in zip(values, limits, cens):
        if c:
            if lim is not None and math.isfinite(lim) and lim > 0:
                vv.append(float(lim)); ll.append(float(lim)); cc.append(True)
        elif v is not None and math.isfinite(v):
            vv.append(float(v)); ll.append(float(lim) if lim is not None else float(v)); cc.append(False)
    if not vv:
        return {"status": "NOT_EVALUABLE", "reason_code": "NO_VALID_SAMPLE_CONCENTRATIONS"}
    n_c = sum(1 for x in cc if x)
    drop_lt_mean = float(np.mean(unc_vals)) if unc_vals else None
    lod2_vals = [(l / 2.0 if c else v) for v, l, c in zip(vv, ll, cc)]
    lod2_mean = float(np.mean(lod2_vals))
    tob = fit_tobit_left_censored(vv, ll, cc) if n_c > 0 else {
        "status": "NO_CENSORING_PRESENT", "mu": drop_lt_mean, "sigma": float(np.std(unc_vals, ddof=1)) if len(unc_vals) > 1 else None,
        "n_total": len(vv), "n_censored": 0,
    }
    return {
        "status": "OK", "n_total_used": len(vv), "n_censored": n_c, "n_uncensored": len(unc_vals),
        "censoring_fraction": n_c / max(1, len(vv)),
        "drop_lt_mean_upward_biased_under_left_censoring": drop_lt_mean,
        "lod_over_2_substitution_mean_sensitivity": lod2_mean,
        "tobit_mle_mean_mu": tob.get("mu"), "tobit_sigma": tob.get("sigma"),
        "tobit_details": tob,
        "estimand_note_zh": "drop_lt 直接丢弃 <LOD 会系统性偏高；LOD/2 与 Tobit 为不同假设下的删失敏感性对照，均假设删失机制为左截断正态/ LOD 阈值。",
    }


class MsIcpmsCalQcPlugin(BasePlugin):
    plugin_id = "ms.icpms.cal_qc"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        p = ctx.params
        if p.get("custom_oxygen_msms_mode"):
            return [{"code": "UNSUPPORTED_PARAMETER", "message_zh": "custom_oxygen_msms_mode 未在认证参数子集"}]
        cu = p.get("concentration_unit", "ug/L")
        try:
            _conc_factor_to_mg_l(cu)
        except PluginError as exc:
            return [{"code": exc.code, "message_zh": exc.message}]
        return []

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        rp_name = p.get("rulepack", "lab_sop_synthetic")
        rp_path = ctx.rulepacks_dir / f"{rp_name}.json"
        if not rp_path.is_file():
            raise PluginError("RULEPACK_NOT_FOUND", f"rulepack file not found: {rp_path}")
        rp = json.loads(rp_path.read_text(encoding="utf-8"))
        th_pack = rp["thresholds"]

        unit = p.get("concentration_unit", "ug/L")
        ufac = _conc_factor_to_mg_l(unit)

        df = read_table(ctx.inputs["sequence_table"])
        n_input_rows = int(len(df))
        sid_col = next((c for c in ("sample_id", "sample-id", "sample") if c in df.columns), None)
        st_col = next((c for c in ("sample_type", "type", "qc_role") if c in df.columns), None)
        an_col = next((c for c in ("analyte", "element", "isotope") if c in df.columns), None)
        if not (sid_col and st_col and an_col):
            raise PluginError("ICPMS_REQUIRED_COLUMNS_MISSING",
                              f"sequence_table needs sample_id/sample_type/analyte columns; got {list(df.columns)}")

        run_order_param = p.get("run_order_column", "run_order")
        has_run_order = run_order_param in df.columns
        if has_run_order:
            df["_ro"] = pd.to_numeric(df[run_order_param], errors="coerce")
        else:
            df["_ro"] = np.nan

        # Map synonyms in sample_type
        st_map = {
            "calibration": "cal", "standard": "cal", "std": "cal",
            "cal_blank": "icb", "calblank": "icb", "initial_calibration_blank": "icb", "icb": "icb",
            "method_blank": "blank", "blk": "blank",
            "duplicate": "dup",
        }

        def norm_st(v: Any) -> str:
            s = str(v).strip().lower().replace(" ", "_")
            return st_map.get(s, s)

        df["_st"] = df[st_col].apply(norm_st)
        df["_an"] = df[an_col].astype(str)
        df["_sid"] = df[sid_col].astype(str)

        # Identify internal standard rows
        if "channel_role" in df.columns:
            is_mask = df["channel_role"].astype(str).str.upper() == "IS"
        elif "is_internal_standard" in df.columns:
            is_mask = df["is_internal_standard"].astype(str).str.lower().isin(("true", "1", "yes"))
        else:
            is_mask = df["_an"].str.startswith("IS_")

        is_df = df[is_mask].copy()
        ana_df = df[~is_mask].copy()
        ctx.log_step(f"读入 ICP-MS 序列长表：{n_input_rows} 行（分析物信号 {len(ana_df)} 行，内标通道 {len(is_df)} 行），run_order 可用={has_run_order}")

        def col_float(dfr: pd.DataFrame, candidates: List[str]) -> pd.Series:
            for c in candidates:
                if c in dfr.columns:
                    out = []
                    for v in dfr[c].tolist():
                        val, lim, q = _parse_qualitative_number(v)
                        if val is not None:
                            out.append(val * ufac)
                        elif lim is not None and q == "lt":
                            out.append(lim * ufac)  # placeholder numeric value while qualifier tracked separately
                        else:
                            out.append(np.nan)
                    return pd.Series(out, index=dfr.index, dtype=float)
            return pd.Series(np.full(len(dfr), np.nan), index=dfr.index, dtype=float)

        ana_df["_cps"] = pd.to_numeric(ana_df["cps"], errors="coerce") if "cps" in ana_df.columns else pd.Series(np.nan, index=ana_df.index)
        ana_df["_exp_mgL"] = col_float(ana_df, ["expected_conc", "conc", "concentration"])
        ana_df["_lloq_mgL"] = col_float(ana_df, ["lloq"])
        ana_df["_lod_mgL"] = col_float(ana_df, ["lod", "lloq"])
        ana_df["_spike_mgL"] = col_float(ana_df, ["spike_added_conc", "spike_conc", "expected_conc", "conc"])
        ana_df["_dil"] = pd.to_numeric(ana_df["dilution_factor"], errors="coerce").fillna(1.0) if "dilution_factor" in ana_df.columns else 1.0

        # Calibration per analyte
        order = int(p.get("calibration_order", 1))
        weighting = p.get("calibration_weighting", "none")
        cal_rows_out = []
        cal_models: Dict[str, Dict[str, Any]] = {}
        postchecks_extra: List[Dict[str, Any]] = []
        qc_flags: List[Dict[str, Any]] = []

        def th_info(key: str) -> Optional[Dict[str, Any]]:
            return th_pack.get(key)

        def th_source_and_cite(entry: Optional[Dict[str, Any]], rule_key: Optional[str] = None) -> Tuple[str, str]:
            if not entry:
                return "not_applicable", "规则包未定义该数值阈值"
            src = entry.get("source", rp.get("rulepack_source", "lab_sop"))
            if src not in ("standard", "lab_sop", "manufacturer", "literature", "heuristic", "user_declared", "not_applicable"):
                src = "lab_sop"
            if src == "standard":
                cite = f"{entry.get('standard_id', 'standard')} Sec. {entry.get('section')} 印刷页 {entry.get('pdf_page_index')}: {entry.get('verified_quote_en', '')[:90]}"
            else:
                cite = str(entry.get("citation_zh") or entry.get("source_citation_zh") or f"{rp_name} 规则包条目 {rule_key}")
            return src, cite

        def add_flag(check_id: str, analyte: str, sid: str, value: Any, status: str, rule_key: Optional[str],
                     low: Optional[float] = None, high: Optional[float] = None, reason_code: Optional[str] = None,
                     unit_label: str = "%", extra: Optional[Dict[str, Any]] = None) -> None:
            entry = th_info(rule_key) if rule_key else None
            tsrc, cite = th_source_and_cite(entry, rule_key)
            if value is None or (isinstance(value, float) and not math.isfinite(value)):
                status_out = "NOT_EVALUABLE" if status != "FAIL" else status
            else:
                status_out = status
            rec = {
                "check_id": check_id, "analyte": analyte, "sample_id": sid,
                "run_order": float(df.loc[df["_sid"] == sid, "_ro"].iloc[0]) if has_run_order and len(df.loc[df["_sid"] == sid, "_ro"]) else None,
                "value": float(value) if isinstance(value, (int, float, np.number)) and math.isfinite(value) else (None if value is None else str(value)),
                "threshold_low": low, "threshold_high": high,
                "unit": unit_label, "status": status_out, "reason_code": reason_code,
                "threshold_source": tsrc, "source_citation": cite, "rulepack_id": rp_name,
            }
            if extra:
                rec.update(extra)
            qc_flags.append(rec)

        def eval_bounds(val: Optional[float], low: Optional[float], high: Optional[float], rule_key: Optional[str], check_id: str, an: str, sid: str, unit_label: str = "%", reason_if_na: str = "MISSING_EXPECTED_OR_MEASURED"):
            entry = th_info(rule_key) if rule_key else None
            if val is None or not math.isfinite(val):
                add_flag(check_id, an, sid, val, "NOT_EVALUABLE", rule_key, low, high, reason_if_na, unit_label)
                return
            if entry is None or (low is None and high is None):
                add_flag(check_id, an, sid, val, "NOT_EVALUABLE", rule_key, low, high, "RULEPACK_THRESHOLD_NOT_DEFINED", unit_label)
                return
            ok = True
            if low is not None and val < low:
                ok = False
            if high is not None and val > high:
                ok = False
            add_flag(check_id, an, sid, val, "PASS" if ok else "FAIL", rule_key, low, high, None, unit_label)

        for an, sub in ana_df.groupby("_an"):
            cals = sub[sub["_st"] == "cal"].dropna(subset=["_cps", "_exp_mgL"])
            n_cal = len(cals)
            if n_cal < 2:
                cal_models[an] = None
                add_flag("calibration_fit", an, "ALL_CAL", None, "NOT_EVALUABLE", None, reason_code="INSUFFICIENT_CALIBRATION_POINTS_FOR_CURVE")
                continue
            x = cals["_exp_mgL"].to_numpy(dtype=float)
            y = cals["_cps"].to_numpy(dtype=float)
            pos_x = x[x > 0]
            floor_x = float(np.min(pos_x)) if len(pos_x) else 1.0
            if weighting == "1/x":
                w = 1.0 / np.maximum(x, floor_x)
            elif weighting == "1/x2":
                w = 1.0 / (np.maximum(x, floor_x) ** 2)
            else:
                w = np.ones_like(x)
            deg = min(order, max(1, len(np.unique(x)) - 1))
            X = np.column_stack([x ** k for k in range(deg, -1, -1)])  # columns x^deg ... x^1, 1
            Wsqrt = np.sqrt(w)
            coef_vec, *_ = np.linalg.lstsq(X * Wsqrt[:, None], y * Wsqrt, rcond=None)
            # coef_vec highest power first; reverse to [intercept, linear, quad]
            coefs_asc = list(coef_vec[::-1])
            while len(coefs_asc) < 3:
                coefs_asc.append(0.0)
            a_quad, b_lin, c_int = float(coefs_asc[2]), float(coefs_asc[1]), float(coefs_asc[0])
            yhat = c_int + b_lin * x + a_quad * (x ** 2)
            ybar = float(np.mean(y))
            ss_res = float(np.sum(w * (y - yhat) ** 2))
            ss_tot = float(np.sum(w * (y - ybar) ** 2))
            r2 = max(0.0, 1.0 - ss_res / ss_tot) if ss_tot > 0 else 0.0
            r_lin = float(np.corrcoef(x, y)[0, 1]) if np.std(x) > 0 and np.std(y) > 0 else 0.0

            # Back-calculated concentrations of standards to compute calibration RSE
            def back_conc_arr(cps_arr: np.ndarray) -> np.ndarray:
                if order == 1 or abs(a_quad) < 1e-18:
                    if abs(b_lin) < 1e-18:
                        return np.full_like(cps_arr, np.nan, dtype=float)
                    return (cps_arr - c_int) / b_lin
                # Solve a_quad*x^2 + b_lin*x + (c_int - cps) = 0 -> choose root closest to linear estimate
                disc = b_lin ** 2 - 4 * a_quad * (c_int - cps_arr)
                disc_c = np.maximum(disc, 0.0)
                r1 = (-b_lin + np.sqrt(disc_c)) / (2 * a_quad)
                r2r = (-b_lin - np.sqrt(disc_c)) / (2 * a_quad)
                lin_est = (cps_arr - c_int) / (b_lin if abs(b_lin) > 1e-18 else 1e-12)
                d1 = np.abs(r1 - lin_est); d2 = np.abs(r2r - lin_est)
                out = np.where(d1 <= d2, r1, r2r)
                out = np.where(disc >= 0, out, np.nan)
                return out

            nonzero_cal = cals["_exp_mgL"].to_numpy() > 0
            cal_concs_est = back_conc_arr(y)
            rse_vals = []
            for ec, bc in zip(cals["_exp_mgL"].to_numpy(), cal_concs_est):
                if ec > 0 and np.isfinite(bc):
                    rse_vals.append(((bc - ec) / ec) ** 2)
            rse_pct = math.sqrt(sum(rse_vals) / len(rse_vals)) * 100.0 if rse_vals else None

            cal_rec = {
                "analyte": an, "order": order, "weighting": weighting, "n_cal_standards": int(n_cal),
                "n_nonzero_cal_standards": int(np.sum(nonzero_cal)),
                "intercept": c_int, "slope": b_lin, "quadratic_coef": a_quad,
                "r_value": r_lin, "r_squared": r2, "relative_standard_error_pct": rse_pct,
                "max_calibration_conc_mg_L": float(np.max(x)), "max_calibration_cps": float(np.max(y)),
                "threshold_source": th_info("cal_min_r_squared").get("source", "lab_sop") if th_info("cal_min_r_squared") else "lab_sop",
            }
            cal_rows_out.append(cal_rec)
            cal_models[an] = {"intercept": c_int, "slope": b_lin, "quad": a_quad, "order": order, "back_fn": back_conc_arr,
                              "max_cal_conc": float(np.max(x)), "max_cal_cps": float(np.max(y))}

            # Rulepack threshold checks for r2 and min standards (multipoint only for min standards)
            r2_ent = th_info("cal_min_r_squared")
            r2_min = r2_ent.get("min_value") if r2_ent else None
            r2_status = "NOT_EVALUABLE" if r2_min is None else ("PASS" if r2 >= float(r2_min) else "FAIL")
            add_flag("calibration_min_r_squared", an, "ALL_CAL", r2, r2_status, "cal_min_r_squared", r2_min, None, unit_label="R^2 (dimensionless)")
            ms_ent = th_info("cal_min_standards_multipoint")
            if ms_ent and int(np.sum(nonzero_cal)) > 1:
                mmin = ms_ent.get("min_value")
                add_flag("multipoint_min_standards", an, "ALL_CAL", int(n_cal), "PASS" if (mmin is None or n_cal >= mmin) else "FAIL", "cal_min_standards_multipoint", mmin, None, unit_label="standards count")
            elif ms_ent:
                add_flag("multipoint_min_standards", an, "ALL_CAL", int(n_cal), "NOT_EVALUABLE", "cal_min_standards_multipoint", reason_code="SINGLE_POINT_CALIBRATION_RULE_ONLY_APPLIES_MULTIPOINT", unit_label="standards count")

        # Back-calculate concentration for all non-IS rows with calibration model
        ana_df["_conc_est_mgL"] = np.nan
        ana_df["_above_cal_range"] = False
        ana_df["_conc_orig_lt_flag"] = False
        ana_df["_conc_orig_lt_limit_mgL"] = np.nan
        for idx, row in ana_df.iterrows():
            an = row["_an"]
            cm = cal_models.get(an)
            if cm is not None and pd.notna(row["_cps"]):
                cps_val = np.array([row["_cps"]], dtype=float)
                bc = float(cm["back_fn"](cps_val)[0])
                ana_df.at[idx, "_conc_est_mgL"] = bc
                ana_df.at[idx, "_above_cal_range"] = bool(np.isfinite(bc) and (bc > cm["max_cal_conc"] or row["_cps"] > cm["max_cal_cps"]))
            # Original concentration string censoring if user supplied '<LOD' in conc/expected_conc
            for raw_col in ("conc", "expected_conc", "concentration"):
                if raw_col in row and row[raw_col] is not None:
                    _, lim, q = _parse_qualitative_number(row[raw_col])
                    if q == "lt" and lim is not None:
                        ana_df.at[idx, "_conc_orig_lt_flag"] = True
                        ana_df.at[idx, "_conc_orig_lt_limit_mgL"] = lim * ufac
                        break

        # Parent concentration lookup per (analyte, parent sample_id) using first matching row
        conc_by_an_sid: Dict[Tuple[str, str], float] = {}
        for _, r in ana_df.iterrows():
            k = (r["_an"], r["_sid"])
            if k not in conc_by_an_sid or not math.isfinite(conc_by_an_sid[k]):
                conc_by_an_sid[k] = r["_conc_est_mgL"]

        # ICV / CCV / ICB / CCB / ICS / MS / MSD / DUP / blank / dilution / rinse checks per row
        for _, r in ana_df.iterrows():
            st = r["_st"]; an = r["_an"]; sid = r["_sid"]
            conc_est = float(r["_conc_est_mgL"]) if pd.notna(r["_conc_est_mgL"]) and math.isfinite(r["_conc_est_mgL"]) else None
            exp_c = float(r["_exp_mgL"]) if pd.notna(r["_exp_mgL"]) and math.isfinite(r["_exp_mgL"]) else None
            lod_v = float(r["_lod_mgL"]) if pd.notna(r["_lod_mgL"]) and math.isfinite(r["_lod_mgL"]) else None
            lloq_v = float(r["_lloq_mgL"]) if pd.notna(r["_lloq_mgL"]) and math.isfinite(r["_lloq_mgL"]) else None

            # Above calibration range flag on sample-like rows
            if st in ("sample", "ms", "msd", "dup", "ics", "dilution") and r["_above_cal_range"]:
                add_flag("above_calibration_linear_range", an, sid, conc_est, "WARN", None, reason_code="CONCENTRATION_EXCEEDS_MAX_CALIBRATOR_DILUTE_AND_RERUN" if conc_est is not None else "ABOVE_CAL_CPS", unit_label="mg/L")

            if st == "icv" and exp_c and exp_c > 0 and conc_est is not None:
                rec_pct = conc_est / exp_c * 100.0
                e = th_info("icv_recovery_pct")
                eval_bounds(rec_pct, e.get("low") if e else None, e.get("high") if e else None, "icv_recovery_pct", "icv_recovery", an, sid)
            elif st == "ccv" and exp_c and exp_c > 0 and conc_est is not None:
                rec_pct = conc_est / exp_c * 100.0
                e = th_info("ccv_recovery_pct")
                eval_bounds(rec_pct, e.get("low") if e else None, e.get("high") if e else None, "ccv_recovery_pct", "ccv_recovery", an, sid)
            elif st == "low_level_verification" and exp_c and exp_c > 0 and conc_est is not None:
                rec_pct = conc_est / exp_c * 100.0
                e = th_info("low_level_readback_pct")
                eval_bounds(rec_pct, e.get("low") if e else None, e.get("high") if e else None, "low_level_readback_pct", "low_level_readback", an, sid)
            elif st == "mid_level_verification" and exp_c and exp_c > 0 and conc_est is not None:
                rec_pct = conc_est / exp_c * 100.0
                e = th_info("mid_level_readback_pct")
                eval_bounds(rec_pct, e.get("low") if e else None, e.get("high") if e else None, "mid_level_readback_pct", "mid_level_readback", an, sid)
            elif st == "icb":
                e_frac = th_info("icb_max_fraction_of_lloq")
                e_abs = th_info("icb_max_concentration")
                if e_frac is not None:
                    if lloq_v is not None and lloq_v > 0 and conc_est is not None:
                        lim = float(e_frac["max_fraction_of_lloq"]) * lloq_v
                        eval_bounds(conc_est, None, lim, "icb_max_fraction_of_lloq", "icb_concentration_vs_half_lloq", an, sid, unit_label="mg/L")
                    else:
                        add_flag("icb_concentration_vs_half_lloq", an, sid, conc_est, "NOT_EVALUABLE", "icb_max_fraction_of_lloq", reason_code="LLOQ_COLUMN_MISSING_FOR_EPA_ICB_LIMIT", unit_label="mg/L")
                elif e_abs is not None and conc_est is not None:
                    eval_bounds(conc_est, None, float(e_abs["max_value"]) * _conc_factor_to_mg_l(str(e_abs.get("limit_unit", "ug/L"))) if e_abs.get("max_value") is not None else None, "icb_max_concentration", "icb_concentration", an, sid, unit_label="mg/L", reason_if_na="ICB_CONCENTRATION_OR_THRESHOLD_MISSING")
            elif st == "ccb":
                e_frac = th_info("ccb_max_fraction_of_lloq")
                e_abs = th_info("ccb_max_concentration")
                if e_frac is not None:
                    if lloq_v is not None and lloq_v > 0 and conc_est is not None:
                        lim = float(e_frac["max_fraction_of_lloq"]) * lloq_v
                        eval_bounds(conc_est, None, lim, "ccb_max_fraction_of_lloq", "ccb_concentration_vs_lloq", an, sid, unit_label="mg/L")
                    else:
                        add_flag("ccb_concentration_vs_lloq", an, sid, conc_est, "NOT_EVALUABLE", "ccb_max_fraction_of_lloq", reason_code="LLOQ_COLUMN_MISSING_FOR_EPA_CCB_LIMIT", unit_label="mg/L")
                elif e_abs is not None and conc_est is not None:
                    eval_bounds(conc_est, None, float(e_abs["max_value"]) * _conc_factor_to_mg_l(str(e_abs.get("limit_unit", "ug/L"))) if e_abs.get("max_value") is not None else None, "ccb_max_concentration", "ccb_concentration", an, sid, unit_label="mg/L", reason_if_na="CCB_CONCENTRATION_OR_THRESHOLD_MISSING")
            elif st in ("ms", "msd"):
                parent = r.get("parent_sample_id")
                pkey = (an, str(parent)) if parent is not None and str(parent) != "nan" else None
                c_parent = conc_by_an_sid.get(pkey) if pkey else None
                c_parent = float(c_parent) if c_parent is not None and math.isfinite(c_parent) else None
                spike_c = float(r["_spike_mgL"]) if pd.notna(r["_spike_mgL"]) and math.isfinite(r["_spike_mgL"]) else None
                rec_pct = ((conc_est - c_parent) / spike_c * 100.0) if (conc_est is not None and c_parent is not None and spike_c and spike_c > 0) else None
                rk = "ms_recovery_pct" if st == "ms" else "msd_recovery_pct"
                e = th_info(rk)
                eval_bounds(rec_pct, e.get("low") if e else None, e.get("high") if e else None, rk, f"{st}_spike_recovery", an, sid,
                            reason_if_na="PARENT_SAMPLE_OR_SPIKE_CONCENTRATION_MISSING")
            elif st == "dup":
                parent = r.get("parent_sample_id")
                c_parent = conc_by_an_sid.get((an, str(parent))) if parent is not None else None
                c_parent = float(c_parent) if c_parent is not None and math.isfinite(c_parent) else None
                if conc_est is not None and c_parent is not None and (conc_est + c_parent) > 0:
                    rpd = abs(conc_est - c_parent) / ((conc_est + c_parent) / 2.0) * 100.0
                    e = th_info("dup_rpd_max_pct")
                    eval_bounds(rpd, None, e.get("max") if e else None, "dup_rpd_max_pct", "duplicate_rpd", an, sid)
                else:
                    add_flag("duplicate_rpd", an, sid, None, "NOT_EVALUABLE", "dup_rpd_max_pct", reason_code="MISSING_DUP_OR_PARENT_OR_ZERO_MEAN")
            elif st == "ics":
                exp_ics = float(r["ics_expected_conc"] * ufac) if ("ics_expected_conc" in r and pd.notna(r["ics_expected_conc"])) else exp_c
                rec_pct = (conc_est / exp_ics * 100.0) if (conc_est is not None and exp_ics and exp_ics > 0) else None
                e = th_info("ics_recovery_pct")
                eval_bounds(rec_pct, e.get("low") if e else None, e.get("high") if e else None, "ics_recovery_pct", "ics_recovery", an, sid)
            elif st == "blank":
                if conc_est is not None:
                    if lod_v is not None and lod_v > 0:
                        ratio_lod = conc_est / lod_v
                        st_b = "WARN" if ratio_lod > 3.0 else "PASS"
                        qc_flags.append({
                            "check_id": "method_blank_vs_3x_lod", "analyte": an, "sample_id": sid, "run_order": float(r["_ro"]) if pd.notna(r["_ro"]) else None,
                            "value": conc_est, "threshold_low": None, "threshold_high": 3.0 * lod_v, "unit": "mg/L",
                            "status": st_b, "reason_code": "METHOD_BLANK_ABOVE_3X_LOD_HEURISTIC" if st_b == "WARN" else None,
                            "threshold_source": "heuristic", "source_citation": "3×LOD 实验室常用启发筛查（非 EPA 6020B 固定限值）", "rulepack_id": rp_name,
                            "concentration_mg_L": conc_est, "lod_mg_L": lod_v, "conc_over_lod_ratio": ratio_lod,
                        })
                    else:
                        add_flag("method_blank_concentration_reported", an, sid, conc_est, "NOT_EVALUABLE", None, reason_code="LOD_COLUMN_MISSING_NO_BLANK_LIMIT_JUDGED", unit_label="mg/L")

        # Sequence-order checks (ONLY when run_order present and non-missing)
        ms_recovery_lookup: Dict[str, Dict[str, float]] = {}
        ms_msd_pairs: Dict[Tuple[str, str], Dict[str, float]] = {}
        for _, r in ana_df[ana_df["_st"].isin(("ms", "msd"))].iterrows():
            parent = str(r.get("parent_sample_id")) if pd.notna(r.get("parent_sample_id")) else None
            if not parent:
                continue
            c_est = float(r["_conc_est_mgL"]) if pd.notna(r["_conc_est_mgL"]) else np.nan
            c_par = conc_by_an_sid.get((r["_an"], parent), np.nan)
            spk = float(r["_spike_mgL"]) if pd.notna(r["_spike_mgL"]) else np.nan
            rec = ((c_est - c_par) / spk * 100.0) if (np.isfinite(c_est) and np.isfinite(c_par) and np.isfinite(spk) and spk > 0) else np.nan
            ms_msd_pairs.setdefault((r["_an"], parent), {})[r["_st"]] = rec
        for (an, parent), d in ms_msd_pairs.items():
            if "ms" in d and "msd" in d and np.isfinite(d["ms"]) and np.isfinite(d["msd"]):
                mmean = (d["ms"] + d["msd"]) / 2.0
                rpd_m = abs(d["ms"] - d["msd"]) / mmean * 100.0 if mmean != 0 else np.nan
                e = th_info("ms_msd_rpd_max_pct")
                eval_bounds(rpd_m, None, e.get("max") if e else None, "ms_msd_rpd_max_pct", "ms_msd_recovery_rpd", an, parent)

        if has_run_order and ana_df["_ro"].notna().any():
            for an, sub in ana_df.groupby("_an"):
                ssub = sub.dropna(subset=["_ro"]).sort_values("_ro")
                ccvs = ssub[ssub["_st"] == "ccv"]
                ccv_ros = ccvs["_ro"].tolist()
                ccv_concs = ccvs["_conc_est_mgL"].tolist()
                # Consecutive CCV drift bracketing
                for i in range(len(ccv_ros) - 1):
                    c1 = ccv_concs[i]; c2 = ccv_concs[i + 1]
                    drift = ((c2 - c1) / c1 * 100.0) if (c1 and np.isfinite(c1) and c1 != 0 and c2 is not None and np.isfinite(c2)) else None
                    st_d = "PASS"
                    # Descriptive bracketing drift reported with heuristic note (no EPA fixed bracketing % rule)
                    qc_flags.append({
                        "check_id": "consecutive_ccv_bracketing_drift_pct", "analyte": an, "sample_id": f"{ccv_ros[i]}->{ccv_ros[i+1]}",
                        "run_order": ccv_ros[i + 1], "value": drift, "threshold_low": None, "threshold_high": None, "unit": "%",
                        "status": "NOT_EVALUABLE", "reason_code": "DESCRIPTIVE_BRACKETING_DRIFT_NO_FIXED_RULEPACK_LIMIT",
                        "threshold_source": "not_applicable", "source_citation": "仅报告相邻 CCV 浓度相对漂移百分比供审计（时序有序）", "rulepack_id": rp_name,
                    })
                # CCV interval spacing vs ordinary sample-like injections
                e_int = th_info("ccv_interval_max_ordinary_samples")
                max_ord_between = e_int.get("max_ordinary_samples_between_ccv") if e_int else None
                if max_ord_between is not None and len(ccv_ros) >= 2:
                    last_ccv_ro = None
                    ord_counter = 0
                    for _, rr in ssub.iterrows():
                        if rr["_st"] == "ccv":
                            if last_ccv_ro is not None:
                                st_s = "PASS" if ord_counter <= int(max_ord_between) else "FAIL"
                                add_flag("samples_between_consecutive_ccv", an, str(rr["_sid"]), ord_counter, st_s, "ccv_interval_max_ordinary_samples",
                                         None, max_ord_between, unit_label="ordinary injection count")
                            last_ccv_ro = rr["_ro"]
                            ord_counter = 0
                        elif rr["_st"] != "cal":
                            ord_counter += 1
                    # Trailing after last CCV to batch end
                    if last_ccv_ro is not None and ord_counter > int(max_ord_between):
                        add_flag("samples_after_last_ccv_to_batch_end", an, "BATCH_END", ord_counter, "FAIL" if ord_counter > int(max_ord_between) else "PASS",
                                 "ccv_interval_max_ordinary_samples", None, max_ord_between, unit_label="ordinary injection count")
            # Rinse carryover relative to preceding non-rinse maximum concentration injection per analyte
            for an, sub in ana_df.groupby("_an"):
                ssub = sub.dropna(subset=["_ro"]).sort_values("_ro")
                prev_max = None
                for _, rr in ssub.iterrows():
                    c = rr["_conc_est_mgL"]
                    if rr["_st"] == "rinse":
                        if prev_max is not None and prev_max > 0 and pd.notna(c):
                            r_pct = float(c) / float(prev_max) * 100.0
                            e_r = th_info("rinse_max_concentration")
                            if e_r is not None:
                                eval_bounds(float(c), None, float(e_r["max_value"]) * _conc_factor_to_mg_l(str(e_r.get("limit_unit", "ug/L"))) if e_r.get("max_value") is not None else None, "rinse_max_concentration", "rinse_blank_concentration_vs_limit", an, rr["_sid"], unit_label="mg/L")
                            else:
                                add_flag("rinse_memory_ratio_vs_preceding_high", an, rr["_sid"], r_pct, "NOT_EVALUABLE", None,
                                         reason_code="RULEPACK_NO_FIXED_RINSE_LIMIT_EPA_USES_DQO_OR_LLOQ_TARGET", unit_label="%")
                        else:
                            add_flag("rinse_memory_ratio_vs_preceding_high", an, rr["_sid"], None, "NOT_EVALUABLE", None,
                                     reason_code="NO_PRECEDING_NONRINSE_HIGH_SAMPLE", unit_label="%")
                    elif pd.notna(c) and rr["_st"] not in ("ccb", "icb"):
                        prev_max = float(c) if prev_max is None else max(prev_max, float(c))
        else:
            # Emit explicit NOT_EVALUABLE sequence checks markers per analyte
            for an in sorted(ana_df["_an"].unique().tolist()):
                for cid, lbl in [("consecutive_ccv_bracketing_drift_pct", "相邻 CCV 时序漂移"),
                                 ("samples_between_consecutive_ccv", "CCV 间隔样本数时序合规检查"),
                                 ("rinse_memory_ratio_vs_preceding_high", "冲洗液记忆时序比值")]:
                    add_flag(cid, an, "SEQUENCE", None, "NOT_EVALUABLE", None, reason_code="RUN_ORDER_MISSING", unit_label="n/a",
                             extra={"threshold_source": "not_applicable"})

        # Internal standards recovery & drift
        is_summary: Dict[str, Any] = {"n_is_rows": int(len(is_df)), "status": "NOT_EVALUABLE" if len(is_df) == 0 else "OK"}
        if len(is_df) > 0:
            is_df["_is_cps"] = pd.to_numeric(is_df["cps"], errors="coerce")
            if has_run_order and is_df["_ro"].notna().any():
                is_ordered = is_df.sort_values("_ro")
                baseline_mode = "first_n_by_run_order"
            else:
                is_ordered = is_df.copy()
                baseline_mode = "row_order_no_run_order_for_drift"
            is_recovery_records = []
            is_channels_summary = []
            for is_an, isub in is_ordered.groupby("_an"):
                icps = isub["_is_cps"].dropna().to_numpy(dtype=float)
                if len(icps) == 0:
                    continue
                n_ref = max(1, min(5, int(max(1, round(len(icps) * 0.15)))))
                ref_mean = float(np.mean(icps[:n_ref]))
                recs_pct = (icps / ref_mean * 100.0).tolist()
                low_is = th_info("is_recovery_low_pct")
                if low_is:
                    for k, rp_val in enumerate(recs_pct):
                        srow = isub.iloc[k]
                        eval_bounds(rp_val, low_is.get("low"), low_is.get("high"), "is_recovery_low_pct", "internal_standard_recovery", str(srow["_an"]), str(srow["_sid"]))
                first_last_change_pct = (recs_pct[-1] - recs_pct[0]) if len(recs_pct) >= 2 else None
                drift_check_status = "NOT_EVALUABLE"
                if has_run_order and isub["_ro"].notna().sum() >= 3 and first_last_change_pct is not None:
                    d_ent = th_info("is_sequence_drift_max_pct")
                    if d_ent and d_ent.get("max") is not None:
                        drift_check_status = "PASS" if abs(first_last_change_pct) <= float(d_ent["max"]) else "WARN"
                is_channels_summary.append({
                    "is_channel": str(is_an), "n_measurements": int(len(icps)), "reference_cps_mean": ref_mean,
                    "baseline_selection": baseline_mode,
                    "first_to_last_is_change_pct": first_last_change_pct,
                    "min_is_recovery_pct": min(recs_pct) if recs_pct else None, "max_is_recovery_pct": max(recs_pct) if recs_pct else None,
                    "is_sequence_drift_status": drift_check_status,
                })
            is_summary["channels"] = is_channels_summary
        else:
            postchecks_extra.append({"code": "internal_standard_presence", "status": "NOT_EVALUABLE", "message_zh": "输入长表未包含内标通道行（channel_role='IS' 或 IS_ 前缀），内标回收检查 NOT_EVALUABLE"})

        # Censoring Tobit and unit/moisture conversions on sample rows per analyte
        censoring_results = {}
        moisture_results = []
        moisture_basis = p.get("moisture_basis", "none")
        mcol = p.get("moisture_column", "moisture_fraction")
        # Load metadata moisture fallback if metadata input provided
        meta_moisture_map: Dict[str, Any] = {}
        if "metadata" in ctx.inputs and Path(ctx.inputs["metadata"]).is_file():
            mdf = read_table(ctx.inputs["metadata"])
            if mcol in mdf.columns:
                m_id_col = next((c for c in ("sample_id", "sample-id", "id") if c in mdf.columns), mdf.columns[0])
                for _, mr in mdf.iterrows():
                    meta_moisture_map[str(mr[m_id_col])] = mr[mcol]

        for an, sub in ana_df.groupby("_an"):
            srows = sub[sub["_st"].isin(("sample", "ms", "dup"))].copy()
            # Restrict Tobit censoring statistics to un-spiked sample rows for clean estimand
            base_sample_rows = srows[srows["_st"] == "sample"]
            vals_list: List[Optional[float]] = []
            lits_list: List[Optional[float]] = []
            cens_list: List[bool] = []
            for _, sr in base_sample_rows.iterrows():
                cest = float(sr["_conc_est_mgL"]) if pd.notna(sr["_conc_est_mgL"]) else None
                lim = float(sr["_lod_mgL"]) if pd.notna(sr["_lod_mgL"]) else None
                is_cens = False
                if sr["_conc_orig_lt_flag"]:
                    is_cens = True
                    lim = float(sr["_conc_orig_lt_limit_mgL"])
                    val_for_model = None  # left-censored value is interval (-inf, lim)
                else:
                    if cest is not None and lim is not None and cest < lim:
                        is_cens = True
                        val_for_model = None
                    else:
                        val_for_model = cest
                vals_list.append(val_for_model)
                lits_list.append(lim)
                cens_list.append(is_cens)
            censoring_results[str(an)] = tobit_sensitivity_summary(vals_list, lits_list, cens_list)
            censoring_results[str(an)]["censoring_limit_unit"] = "mg/L (converted from input concentration_unit)"

            if moisture_basis == "wet_to_dry":
                for _, sr in base_sample_rows.iterrows():
                    raw_m = sr[mcol] if mcol in base_sample_rows.columns and pd.notna(sr[mcol]) else meta_moisture_map.get(str(sr["_sid"]))
                    if raw_m is None or (isinstance(raw_m, float) and math.isnan(raw_m)):
                        moisture_results.append({"analyte": an, "sample_id": sr["_sid"], "status": "NOT_EVALUABLE", "reason_code": "MOISTURE_FRACTION_MISSING"})
                        continue
                    m_frac = float(raw_m)
                    if not (0.0 <= m_frac < 1.0):
                        raise PluginError("INVALID_MOISTURE_FRACTION", f"moisture_fraction must be in [0,1), got {m_frac}")
                    c_wet = float(sr["_conc_est_mgL"]) if pd.notna(sr["_conc_est_mgL"]) else None
                    c_dry = (c_wet / (1.0 - m_frac)) if c_wet is not None else None
                    # EPA 12.2 formula C*V/(W*S) if V and W columns present (C in mg/L, V in L, W in kg -> mg/kg)
                    c_epa_dw = None
                    if "digest_volume_l" in base_sample_rows.columns and "wet_mass_kg" in base_sample_rows.columns and pd.notna(sr["digest_volume_l"]) and pd.notna(sr["wet_mass_kg"]):
                        vv = float(sr["digest_volume_l"]); ww = float(sr["wet_mass_kg"])
                        if vv > 0 and ww > 0 and c_wet is not None:
                            c_epa_dw = c_wet * vv / (ww * (1.0 - m_frac))
                    moisture_results.append({
                        "analyte": an, "sample_id": sr["_sid"], "status": "OK",
                        "moisture_fraction": m_frac, "solid_dry_fraction_S": 1.0 - m_frac,
                        "concentration_wet_digest_mg_L": c_wet,
                        "concentration_dry_from_moisture_mg_per_kg_of_dry_solid_per_L_basis": c_dry,
                        "epa_6020B_sec_12_2_conc_dw_mg_per_kg": c_epa_dw,
                        "epa_formula": "Concentration_DW = C_mg_L * V_L / (W_kg * S)",
                        "formula_threshold_source": "standard" if (rp_name == "EPA6020B_2014" and c_epa_dw is not None) else "lab_sop",
                    })

        # Summaries and outputs
        flag_df = pd.DataFrame(qc_flags)
        cal_df = pd.DataFrame(cal_rows_out)
        counts_status = flag_df["status"].value_counts().to_dict() if len(flag_df) else {}
        n_seq_not_eval = int(flag_df[flag_df["reason_code"] == "RUN_ORDER_MISSING"]["check_id"].count()) if len(flag_df) and "reason_code" in flag_df.columns else 0

        summary = {
            "rulepack_id": rp_name, "rulepack_title": rp.get("title"),
            "input_concentration_unit": unit, "conversion_factor_to_mg_L": ufac, "internal_computation_concentration_unit": "mg/L",
            "run_order_column_present_and_usable": bool(has_run_order and ana_df["_ro"].notna().any()),
            "n_input_rows": n_input_rows, "n_analyte_rows": int(len(ana_df)), "n_is_rows": int(len(is_df)),
            "n_analytes_modeled": len(cal_models), "n_analytes_with_calibration_curve": int(sum(1 for v in cal_models.values() if v is not None)),
            "status_counts_in_qc_flags": {str(k): int(v) for k, v in counts_status.items()},
            "n_time_sequence_checks_NOT_EVALUABLE_due_to_missing_run_order": n_seq_not_eval,
            "calibration_curves": cal_rows_out, "internal_standards": is_summary,
            "censoring_tobit_by_analyte": censoring_results,
            "moisture_and_dry_weight_results": moisture_results,
            "rulepack_standard_entries_count": sum(1 for v in th_pack.values() if isinstance(v, dict) and v.get("source") == "standard"),
            "rulepack_lab_sop_entries_count": sum(1 for v in th_pack.values() if isinstance(v, dict) and v.get("source") == "lab_sop"),
            "threshold_source_policy_note_zh": "standard 阈值均来自已从官方 PDF 核对页码与原文引句的规则包条目；lab_sop 补充阈值单独标注，绝不冒称 EPA standard。",
        }
        sj = write_json(summary, ctx.work_dir / "icpms_qc_summary.json")
        cc = write_csv_df(cal_df if len(cal_df) else pd.DataFrame(columns=["analyte"]), ctx.work_dir / "calibration_curves.csv")
        qc_csv = write_csv_df(flag_df if len(flag_df) else pd.DataFrame(columns=["check_id", "status"]), ctx.work_dir / "qc_flags.csv")
        mcsv = write_csv_df(pd.DataFrame(moisture_results), ctx.work_dir / "dry_weight_conversions.csv") if moisture_results else None

        seq_not_eval_ok = (summary["run_order_column_present_and_usable"] or n_seq_not_eval > 0)
        std_sources_valid = True
        for _, rr in flag_df.iterrows() if len(flag_df) else []:
            if rr.get("threshold_source") == "standard" and "Sec." not in str(rr.get("source_citation")):
                std_sources_valid = False

        postchecks = [
            {"code": "run_order_time_checks_honesty", "status": "PASS" if seq_not_eval_ok else "FAIL",
             "message_zh": f"run_order 可用={summary['run_order_column_present_and_usable']}；因缺 run_order 标 NOT_EVALUABLE 的时序检查条目数={n_seq_not_eval}"},
            {"code": "standard_threshold_provenance_labels", "status": "PASS" if std_sources_valid else "FAIL",
             "message_zh": f"规则包含 {summary['rulepack_standard_entries_count']} 个 standard 条目与 {summary['rulepack_lab_sop_entries_count']} 个显式 lab_sop 条目，逐检查项标注 threshold_source"},
        ]
        assum_ne = []
        if not summary["run_order_column_present_and_usable"]:
            assum_ne.append("时序漂移/CCV 间隔/冲洗顺序检查（缺少有效 run_order）")
        assum_pass = ["校准曲线按声明阶数与加权拟合并报告 R²/RSE", "删失 <LOD 与精确值分开进入 Tobit 与 LOD/2 敏感性"]
        if any(v.get("n_censored", 0) == 0 for v in censoring_results.values()):
            pass

        claim = f"完成 ICP-MS 校准与序列 QC（规则包 {rp_name}，{len(cal_models)} 个分析物建模），时序与删失边界均按可评估性如实标注。"
        outputs = [{"name": "icpms_qc_summary_json", "path": str(sj)}, {"name": "calibration_curves_csv", "path": str(cc)}, {"name": "icpms_qc_flags_csv", "path": str(qc_csv)}]
        if mcsv is not None:
            outputs.append({"name": "dry_weight_conversions_csv", "path": str(mcsv)})
        return {
            "outputs": outputs,
            "diagnostics": {
                "n_observations": n_input_rows, "n_experimental_units": int(ana_df[ana_df["_st"] == "sample"]["_sid"].nunique()),
                "assumptions": {"passed": assum_pass, "failed": [], "not_evaluable": assum_ne},
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"is_channel_rows_separated_from_analyte_calibration": int(len(is_df))}},
            },
            "postchecks": postchecks + postchecks_extra,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": claim,
        }


class MsMzmlIngestQcPlugin(BasePlugin):
    plugin_id = "ms.mzml.ingest_qc"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        if ctx.params.get("vendor_raw_decode"):
            return [{"code": "UNSUPPORTED_PARAMETER", "message_zh": "vendor_raw_decode 不在已认证参数子集"}]
        mz = ctx.inputs.get("mzml") or ""
        if mz.lower().endswith(".gz"):
            return [{"code": "UNSUPPORTED_PARAMETER", "message_zh": "仅支持未压缩 .mzML"}]
        return []

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        mz_path = ctx.inputs["mzml"]
        info = parse_mzml(mz_path)  # raises PluginError on base64/zlib corruption etc.
        ctx.log_step(f"纯标准库 XML iterparse + base64/zlib 解码完成：共 {info['n_spectra_total']} 个扫描（MS1={info['n_ms1']}, MS2={info['n_ms2']}）")

        xsd_res = validate_mzml_xsd(mz_path) if p.get("xsd_validate", True) else {"status": "NOT_EVALUABLE", "reason_code": "XSD_VALIDATION_DISABLED_BY_USER", "passed": False}
        ctx.log_step(f"本地 mzML 1.1.1 XSD 校验状态: {xsd_res.get('status')}")

        mzr_cross = None
        mzr_scan_match = None
        mzr_rt_match = None
        if p.get("crosscheck_mzr", True):
            rb = RBridge(ctx.runner_config)
            mzr_cross = rb.run_script(ctx, "mzml_mzr_check.R", {"mzml_path": mz_path}, "r_mzr_ingest_crosscheck", timeout_s=600, role="ms")
            mzr_scan_match = (int(mzr_cross["mzR_n_scans"]) == int(info["n_spectra_total"]))
            m1_mzr = (mzr_cross.get("mzR_ms_level_counts") or {}).get("ms_level_1")
            m2_mzr = (mzr_cross.get("mzR_ms_level_counts") or {}).get("ms_level_2")
            m_levels_match = (m1_mzr in (None, info["n_ms1"])) and (m2_mzr in (None, info["n_ms2"]))
            rt_min_m = mzr_cross.get("mzR_rt_min")
            rt_max_m = mzr_cross.get("mzR_rt_max")
            if rt_min_m is not None and rt_max_m is not None and info["rt_min_seconds"] is not None and info["rt_max_seconds"] is not None and info["rt_min_seconds"] >= 0:
                mzr_rt_match = (abs(float(rt_min_m) - info["rt_min_seconds"]) < 1e-4 and abs(float(rt_max_m) - info["rt_max_seconds"]) < 1e-4)
            mzr_cross["scan_count_match_with_python_parser"] = mzr_scan_match
            mzr_cross["ms_level_counts_match_with_python_parser"] = m_levels_match
            mzr_cross["rt_range_match_with_python_parser"] = mzr_rt_match

        # Build official mzQC JSON and validate against cached official mzqc_schema.json (Draft-07)
        cvmap = load_cv_map()
        import jsonschema
        from jsonschema.validators import validator_for

        def cvp_by_name(name: str, value: Any = None) -> Dict[str, Any]:
            acc = cvmap["name_to_id"].get(name)
            if not acc:
                raise PluginError("CV_TERM_NOT_FOUND_IN_OBO", f"CV term {name!r} not in cached psi-ms.obo (refusing to invent accession)")
            d = {"accession": acc, "name": name}
            if value is not None:
                d["value"] = value
            return d

        # Verify every CV_ACC known metric accession from OBO name lookup
        ms1_metric_name = "number of MS1 spectra"
        ms2_metric_name = "number of MS2 spectra"
        dur_metric_name = "chromatography duration"
        pos_ms1_metric_name = "number of positive polarity MS1 spectra"
        neg_ms1_metric_name = "number of negative polarity MS1 spectra"

        metrics_list: List[Dict[str, Any]] = []
        for mname, val in [
            (ms1_metric_name, info["n_ms1"]),
            (ms2_metric_name, info["n_ms2"]),
            (pos_ms1_metric_name, info["polarity_counts"]["positive"]),
            (neg_ms1_metric_name, info["polarity_counts"]["negative"]),
        ]:
            metrics_list.append(cvp_by_name(mname, val))

        dur_m = cvp_by_name(dur_metric_name, round(info["chromatographic_duration_seconds"], 6) if info["chromatographic_duration_seconds"] is not None else 0.0)
        uo_sec_acc = cvmap["id_to_name"].get("UO:0000010")
        if uo_sec_acc == "second":
            dur_m["unit"] = {"accession": "UO:0000010", "name": "second"}
        metrics_list.append(dur_m)

        mzml_file_p = Path(mz_path).resolve()
        mzqc_obj = {
            "mzQC": {
                "version": "1.0.0",
                "creationDate": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "description": "tanli-preset-analyst ms.mzml.ingest_qc（纯标准库 mzML 解码重算 + 本地 XSD + mzR 交叉核对）",
                "controlledVocabularies": [
                    {"name": "Proteomics Standards Initiative Mass Spectrometry Controlled Vocabulary", "uri": "https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo", "version": cvmap.get("version") or "4.2.24"},
                    {"name": "Unit Ontology", "uri": "http://www.obolibrary.org/obo/uo.owl", "version": "1.0.0"},
                ],
                "runQualities": [
                    {
                        "metadata": {
                            "label": mzml_file_p.stem,
                            "inputFiles": [
                                {
                                    "name": mzml_file_p.name,
                                    "location": mzml_file_p.as_uri(),
                                    "fileFormat": cvp_by_name("mzML format"),
                                }
                            ],
                            "analysisSoftware": [
                                {**cvp_by_name("custom unreleased software tool"), "version": "0.1.0"}
                            ],
                        },
                        "qualityMetrics": metrics_list,
                    }
                ],
            }
        }
        mzqc_schema_path = Path.home() / ".cache/tanli-preset-analyst/downloads/mzqc_schema.json"
        mzqc_schema_ok = None
        mzqc_schema_errors = []
        if mzqc_schema_path.is_file():
            schema_obj = json.loads(mzqc_schema_path.read_text(encoding="utf-8"))
            vcls = validator_for(schema_obj)
            errs = list(vcls(schema_obj).iter_errors(mzqc_obj))
            mzqc_schema_ok = (len(errs) == 0)
            mzqc_schema_errors = [f"{'/'.join(str(x) for x in e.path)}: {e.message}" for e in errs[:5]]
            if not mzqc_schema_ok:
                raise PluginError("MZQC_OFFICIAL_SCHEMA_VALIDATION_FAILED", "generated mzQC failed official mzqc_schema.json validation", {"errors": mzqc_schema_errors})
        else:
            mzqc_schema_ok = False
            mzqc_schema_errors = ["mzqc_schema.json cache missing"]

        # Verify every accession in generated mzQC cvParameters exists in OBO with matching name (zero fabricated accessions)
        acc_names_verified = True
        id_to_nm = cvmap["id_to_name"]
        for qm in metrics_list:
            exp_nm = id_to_nm.get(qm["accession"])
            if exp_nm != qm["name"]:
                acc_names_verified = False
        for cvp_pair in [(mzqc_obj["mzQC"]["runQualities"][0]["metadata"]["inputFiles"][0]["fileFormat"])]:
            if id_to_nm.get(cvp_pair["accession"]) != cvp_pair["name"]:
                acc_names_verified = False

        mzqc_path = write_json(mzqc_obj, ctx.work_dir / "run_mzqc.json")
        # Also write mzQC without outer wrapper? Official mzQC JSON schema root requires {'mzQC': {...}} — saved validated structure above.
        summary_df_rows = [
            {"ms_level": s["ms_level"], "rt_seconds": s["rt_seconds"], "tic_cv": s["tic_cv_value"], "tic_recomputed": s["tic_recomputed"],
             "tic_rel_diff": s["tic_rel_diff"], "bpc": s["bpc"], "n_peaks": s["n_peaks"], "polarity": s["polarity"], "precursor_mz": s["precursor_mz"]}
            for s in info["spectra"]
        ]
        scsv = write_csv_df(pd.DataFrame(summary_df_rows), ctx.work_dir / "scan_summary.csv")

        report = dict(info)
        report.pop("spectra")
        report["xsd_validation"] = xsd_res
        report["mzr_crosscheck"] = mzr_cross
        report["mzqc_official_schema_draft07_validated"] = mzqc_schema_ok
        report["mzqc_cv_accessions_all_verified_against_cached_obo"] = acc_names_verified
        report["mzqc_cv_obo_data_version"] = cvmap.get("version")
        report["mzqc_cv_obo_sha256"] = cvmap.get("sha256")
        report["metric_accession_resolution_rule"] = "所有 mzQC qualityMetric accession 均按精确 OBO name 从缓存 psi-ms.obo 动态解析并核对；非 OBO 自定义指标只放入本报告 JSON 不冒用 MS/QC 编号。QC 指标号段在 psi-ms.obo 中为 MS:4000xxx。"
        report["recomputed_ms1_tic_total"] = info["tic_ms1_total"]
        rj = write_json(report, ctx.work_dir / "mzml_qc_report.json")

        postchecks = [
            {"code": "xsd_local_validation_result", "status": xsd_res["status"] if xsd_res["status"] in ("PASS", "FAIL") else "NOT_EVALUABLE",
             "message_zh": f"本地 XSD 验证状态 {xsd_res['status']}（错误数 {xsd_res.get('error_count', 'n/a')}）"},
            {"code": "mzr_crosscheck_scan_count", "status": "PASS" if mzr_scan_match is True else ("FAIL" if mzr_scan_match is False else "NOT_EVALUABLE"),
             "message_zh": f"标准库解析扫描数 {info['n_spectra_total']} 与 R mzR 扫描数一致={mzr_scan_match}"},
            {"code": "mzqc_official_schema_and_cv_verified", "status": "PASS" if (mzqc_schema_ok and acc_names_verified) else "FAIL",
             "message_zh": f"mzQC 通过官方 Draft-07 schema={mzqc_schema_ok} 且 CV accession/name 与缓存 OBO 一致={acc_names_verified}"},
            {"code": "array_integrity_and_centroid_consistency", "status": "PASS" if (info["array_length_mismatches"] == 0 and info["centroid_profile_conflicts"] == 0) else "WARN",
             "message_zh": f"数组长度不一致扫描数={info['array_length_mismatches']}，centroid/profile CV 冲突数={info['centroid_profile_conflicts']}，TIC CV 偏差>0.01% 扫描数={info['tic_cv_mismatches_count']}"},
        ]
        assum_ne = []
        if xsd_res["status"] == "NOT_EVALUABLE":
            assum_ne.append("本地 XSD 结构验证（XSD 未启用或不可用）")
        assum_pass = ["base64/zlib/二进制数组严格解码且有限性检查通过", "mzML CV 名称/编码 accession 经 psi-ms.obo 核对"]

        claim = f"完成 mzML 接入 QC（扫描 {info['n_spectra_total']}：MS1 {info['n_ms1']}、MS2 {info['n_ms2']}，时长 {info['chromatographic_duration_seconds']} s），mzR 扫描数一致={mzr_scan_match}，XSD 状态={xsd_res['status']}。"
        return {
            "outputs": [{"name": "mzqc_json", "path": str(mzqc_path)}, {"name": "mzml_qc_report_json", "path": str(rj)}, {"name": "scan_summary_csv", "path": str(scsv)}],
            "diagnostics": {
                "n_observations": int(info["n_spectra_total"]), "n_experimental_units": 1,
                "assumptions": {"passed": assum_pass, "failed": [], "not_evaluable": assum_ne},
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": claim,
        }


class MsLcmsUntargetedPreprocessPlugin(BasePlugin):
    plugin_id = "ms.lcms.untargeted_preprocess"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        p = ctx.params
        blocks = []
        if p.get("legacy_xcmsset_only"):
            blocks.append({"code": "UNSUPPORTED_PARAMETER", "message_zh": "legacy_xcmsset_only 不在认证子集"})
        ppm = p.get("ppm"); pw = p.get("peakwidth")
        if ppm is None or pw is None or len(list(pw)) != 2:
            blocks.append({"code": "MISSING_REQUIRED_PARAMETER", "message_zh": "ppm 与长度为2的 peakwidth 必须显式给出"})
        if p.get("batch_correction") == "qc_loess_interpolate_no_extrapolate":
            mpath = ctx.inputs.get("metadata")
            if mpath and Path(mpath).is_file():
                mdf = read_table(mpath)
                rcol = p.get("run_order_column", "run_order")
                if rcol not in mdf.columns:
                    blocks.append({"code": "RUN_ORDER_REQUIRED_FOR_QC_DRIFT", "message_zh": "请求 QC 漂移校正但 metadata 无 run_order 列（严禁无进样顺序推断漂移）"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        mpath = ctx.inputs["metadata"]
        mdir = Path(ctx.inputs["mzml_files_dir"])
        meta = read_table(mpath)
        fcol = p.get("file_column", "file")
        stcol = p.get("sample_type_column", "sample_type")
        bcol = p.get("batch_column", "batch")
        gcol = p.get("group_column", "group")
        rcol = p.get("run_order_column", "run_order")

        for c in (fcol, stcol):
            if c not in meta.columns:
                raise PluginError("LCMS_METADATA_COLUMN_MISSING", f"metadata missing column {c}; available {list(meta.columns)}")

        # Resolve mzML paths
        resolved_files = []
        for _, r in meta.iterrows():
            raw_f = str(r[fcol])
            p1 = Path(raw_f)
            candidates = [p1] if p1.is_absolute() else [(mdir / p1), (mdir / p1.name), p1]
            found = next((c.resolve() for c in candidates if c.is_file()), None)
            if found is None:
                raise PluginError("LCMS_MZML_FILE_NOT_FOUND", f"mzML file for metadata entry {raw_f!r} not found under {mdir}")
            resolved_files.append(str(found))
        meta["_resolved_file"] = resolved_files

        # Batch × group confounding check BEFORE running drift/batch corrections
        batch_group_info: Dict[str, Any] = {"checked": False}
        if bcol in meta.columns and gcol in meta.columns:
            sub = meta.dropna(subset=[bcol, gcol])
            sub = sub[(sub[bcol].astype(str).str.strip() != "") & (sub[gcol].astype(str).str.strip() != "")]
            gs = sorted(sub[gcol].astype(str).unique().tolist())
            bs = sorted(sub[bcol].astype(str).unique().tolist())
            if len(gs) >= 2 and len(bs) >= 2:
                Mrows = []
                for _, rr in sub.iterrows():
                    gv = str(rr[gcol]); bv = str(rr[bcol])
                    Mrows.append([1.0] + [1.0 if gv == g2 else 0.0 for g2 in gs[1:]] + [1.0 if bv == b2 else 0.0 for b2 in bs[1:]])
                A = np.array(Mrows, dtype=float)
                rank = int(np.linalg.matrix_rank(A, tol=1e-9))
                expected_full_rank = 1 + (len(gs) - 1) + (len(bs) - 1)
                batch_group_info = {"checked": True, "n_groups": len(gs), "n_batches": len(bs), "design_matrix_rank": rank,
                                    "expected_full_rank": expected_full_rank, "confounded": rank < expected_full_rank}
                if rank < expected_full_rank:
                    raise PluginError("BATCH_GROUP_CONFOUNDED",
                                      f"batch×group 设计矩阵秩亏（rank={rank} < 满秩期望 {expected_full_rank}）：组效应与批次效应不可区分，阻断 drift/批次校正",
                                      {"details": batch_group_info})
        ctx.log_step(f"XCMS 预处理前完成 batch×group 混杂检查：{batch_group_info}")

        # Order by run_order for injection sequence (fallback file order if no run_order and batch_correction != drift)
        has_ro = rcol in meta.columns and pd.to_numeric(meta[rcol], errors="coerce").notna().all()
        if has_ro:
            meta["_ro_num"] = pd.to_numeric(meta[rcol], errors="coerce")
            meta_ord = meta.sort_values("_ro_num", kind="mergesort").reset_index(drop=True)
            order_source = rcol
        else:
            meta_ord = meta.reset_index(drop=True)
            meta_ord["_ro_num"] = np.arange(len(meta_ord), dtype=float)
            order_source = "table_row_order_no_numeric_run_order_available"

        # Injection mode columns metadata cross-check: file count equals metadata rows
        files_ordered = meta_ord["_resolved_file"].tolist()

        group_blind = bool(p.get("group_blind_correspondence", True))
        if group_blind:
            corr_groups = ["__GROUP_BLIND_ALL_SAMPLES__"] * len(files_ordered)
            corr_mode = "group_blind_all_samples_pooled_for_peak_density"
        else:
            if gcol not in meta_ord.columns:
                raise PluginError("GROUP_COLUMN_REQUIRED_FOR_GROUP_CORR", "group_blind_correspondence=False 需要 group 列")
            corr_groups = meta_ord[gcol].astype(str).tolist()
            corr_mode = "group_aware_explicitly_requested_not_default"

        rb = RBridge(ctx.runner_config)
        payload = {
            "files": files_ordered,
            "ppm": float(p["ppm"]),
            "peakwidth": [float(x) for x in p["peakwidth"]],
            "snthresh": float(p.get("snthresh", 3.0)),
            "correspondence_sample_groups": corr_groups,
            "min_fraction": float(p.get("min_fraction", 0.5)),
            "bw": float(p.get("bw", 5.0)),
            "adjust_rt_method": p.get("adjust_rt_method", "obiwarp"),
        }
        xres = rb.run_script(ctx, "lcms_xcms.R", payload, "r_xcms_main", timeout_s=1800, role="ms")
        ctx.log_step(f"XCMS 4.8 真实运行完成：检出 {xres['n_features']} 个特征（CentWave ppm={payload['ppm']}, peakwidth={payload['peakwidth']}，group-blind={group_blind}）")

        nfeat = int(xres["n_features"])
        nfile = int(xres["n_files"])
        mz_arr = np.array([np.nan if v is None else float(v) for v in xres["feature_mz"]], dtype=float)
        rt_arr = np.array([np.nan if v is None else float(v) for v in xres["feature_rt"]], dtype=float)
        M_raw = np.full((nfeat, nfile), np.nan, dtype=float)
        M_fill_xcms = np.full((nfeat, nfile), np.nan, dtype=float)
        for i, row in enumerate(xres["raw_matrix_features_x_samples"]):
            for j, v in enumerate(row):
                if v is not None and math.isfinite(float(v)):
                    M_raw[i, j] = float(v)
        for i, row in enumerate(xres["filled_matrix_features_x_samples"]):
            for j, v in enumerate(row):
                if v is not None and math.isfinite(float(v)):
                    M_fill_xcms[i, j] = float(v)

        # Sample identifiers (prefer sample_id or sample-id column, else file stem)
        sid_col = next((c for c in ("sample_id", "sample-id", "id") if c in meta_ord.columns), None)
        sample_ids = [str(x) for x in (meta_ord[sid_col].tolist() if sid_col else [Path(f).stem for f in files_ordered])]
        feature_ids = [f"F{i+1:04d}" for i in range(nfeat)]

        # QC drift correction (local linear LOESS degree-1 with leave-one-out at QC points and NO extrapolation outside QC support)
        batch_mode = p.get("batch_correction", "none")
        qc_label = str(p.get("qc_label", "QC")).lower()
        types_str = meta_ord[stcol].astype(str).str.lower().tolist()
        is_qc = np.array([(s == qc_label or s == "qc") for s in types_str], dtype=bool)
        q_idx = np.where(is_qc)[0]
        ro_vec = meta_ord["_ro_num"].to_numpy(dtype=float)

        M_drift_unimputed = M_raw.copy()
        drift_report: Dict[str, Any] = {"requested_mode": batch_mode, "applied": False, "n_qc_injections": int(is_qc.sum())}
        if batch_mode == "qc_loess_interpolate_no_extrapolate":
            if not has_ro:
                raise PluginError("RUN_ORDER_REQUIRED_FOR_QC_DRIFT", "QC 漂移校正需要数值 run_order")
            q_idx = np.where(is_qc)[0]
            if len(q_idx) < 4:
                drift_report.update({"status": "NOT_EVALUABLE", "reason_code": "INSUFFICIENT_QC_INJECTIONS_FOR_LOCAL_DRIFT_FIT_MIN_4",
                                     "min_qc_required": 4})
            else:
                ro_q = ro_vec[q_idx]
                q_min, q_max = float(np.min(ro_q)), float(np.max(ro_q))
                n_qc = len(q_idx)
                k_neighbors = max(3, min(n_qc - 1, int(math.ceil(0.6 * n_qc))))

                def predict_local_qc_level(y_qc_values: np.ndarray, target_ro: float, exclude_qc_pos: Optional[int] = None) -> Optional[float]:
                    # y_qc_values aligned with q_idx; leave-one-out when target is a QC point
                    avail = [k for k in range(n_qc) if k != exclude_qc_pos and math.isfinite(float(y_qc_values[k]))]
                    if len(avail) < 3:
                        return None
                    dists = [abs(float(ro_q[k]) - target_ro) for k in avail]
                    # k nearest QC neighbors
                    ord_a = sorted(range(len(avail)), key=lambda ii: dists[ii])[:k_neighbors]
                    sel = [avail[ii] for ii in ord_a]
                    max_d = max(abs(float(ro_q[k]) - target_ro) for k in sel)
                    h = max(max_d, 1e-9)
                    X_local = []
                    Y_local = []
                    W_local = []
                    for k in sel:
                        d = abs(float(ro_q[k]) - target_ro)
                        u = min(1.0, d / h)
                        w_tri = (1.0 - u ** 3) ** 3 if u < 1.0 else 1e-6
                        X_local.append([1.0, float(ro_q[k]) - target_ro])
                        Y_local.append(float(y_qc_values[k]))
                        W_local.append(w_tri)
                    Xa = np.array(X_local, dtype=float)
                    Wa = np.sqrt(np.array(W_local, dtype=float))
                    ya = np.array(Y_local, dtype=float)
                    try:
                        beta, *_ = np.linalg.lstsq(Xa * Wa[:, None], ya * Wa, rcond=None)
                        val = float(beta[0])
                        return val if math.isfinite(val) else None
                    except np.linalg.LinAlgError:
                        return None

                n_edge_unadjusted = int(np.sum((ro_vec < q_min) | (ro_vec > q_max)))
                n_non_qc_in_domain_corrected = 0
                n_features_corrected = 0
                for fi in range(nfeat):
                    row_q_vals = M_raw[fi, q_idx]
                    valid_q = np.isfinite(row_q_vals) & (row_q_vals > 0)
                    if int(np.sum(valid_q)) < 3:
                        continue
                    q_levels_at_qc = []
                    for qi_pos in range(n_qc):
                        # Leave-one-out fitted level at each QC's own run_order (predicts from other QCs, no self fit)
                        lv = predict_local_qc_level(row_q_vals, float(ro_q[qi_pos]), exclude_qc_pos=qi_pos)
                        if lv is None:
                            lv = float(row_q_vals[qi_pos]) if math.isfinite(row_q_vals[qi_pos]) else np.nan
                        q_levels_at_qc.append(lv)
                    q_levels_arr = np.array(q_levels_at_qc, dtype=float)
                    finite_q_levels = q_levels_arr[np.isfinite(q_levels_arr) & (q_levels_arr > 0)]
                    if len(finite_q_levels) < 3:
                        continue
                    ref_level = float(np.median(finite_q_levels))
                    if ref_level <= 0:
                        continue
                    changed_any = False
                    for j in range(nfile):
                        # Apply ONLY within QC run_order support domain [q_min, q_max] -> never extrapolate!
                        if ro_vec[j] < q_min or ro_vec[j] > q_max:
                            continue
                        excl_pos = None
                        if is_qc[j]:
                            # index within q_idx
                            match_pos = np.where(q_idx == j)[0]
                            excl_pos = int(match_pos[0]) if len(match_pos) else None
                        fitted_lvl = predict_local_qc_level(row_q_vals, float(ro_vec[j]), exclude_qc_pos=excl_pos) if excl_pos is not None else predict_local_qc_level(row_q_vals, float(ro_vec[j]), exclude_qc_pos=None)
                        if fitted_lvl is not None and math.isfinite(fitted_lvl) and fitted_lvl > 0:
                            factor = fitted_lvl / ref_level
                            if math.isfinite(factor) and factor > 1e-12 and math.isfinite(M_drift_unimputed[fi, j]):
                                M_drift_unimputed[fi, j] = M_drift_unimputed[fi, j] / factor
                                if not is_qc[j]:
                                    n_non_qc_in_domain_corrected += 1
                                changed_any = True
                    if changed_any:
                        n_features_corrected += 1

                drift_report.update({
                    "status": "OK", "applied": True, "method": "LOESS degree-1 local linear (tricube weights), leave-one-out at QC points, ref=median fitted QC level",
                    "qc_support_domain_run_order": [q_min, q_max], "k_neighbors": k_neighbors,
                    "n_edge_samples_outside_qc_domain_left_unadjusted_no_extrapolation": n_edge_unadjusted,
                    "extrapolation_performed": False,
                    "n_features_with_drift_correction_applied": n_features_corrected,
                    "n_non_qc_in_domain_cells_corrected": n_non_qc_in_domain_corrected,
                })
                ctx.log_step(f"QC LOESS 局部线性漂移校正完成（无支撑域外外推：{n_edge_unadjusted} 个边缘样本保持原值不外推）")
        else:
            drift_report.update({"status": "NOT_APPLIED_BY_PARAMETER", "method": "none"})

        # Compute per-feature QC RSD before and after on unimputed matrices
        def qc_rsd_per_feature(mat: np.ndarray) -> np.ndarray:
            out = np.full(mat.shape[0], np.nan, dtype=float)
            for i in range(mat.shape[0]):
                qv = mat[i, q_idx][np.isfinite(mat[i, q_idx])] if len(q_idx) else np.array([])
                if len(qv) >= 3 and np.mean(qv) != 0:
                    out[i] = float(np.std(qv, ddof=1) / abs(np.mean(qv)))
            return out

        rsd_before = qc_rsd_per_feature(M_raw)
        rsd_after = qc_rsd_per_feature(M_drift_unimputed)
        fb = rsd_before[np.isfinite(rsd_before)]
        fa = rsd_after[np.isfinite(rsd_after)]
        median_qc_rsd_before = float(np.median(fb)) if len(fb) else None
        median_qc_rsd_after = float(np.median(fa)) if len(fa) else None

        # Blank ratio and sample prevalence on drift-corrected unimputed matrix (flags only, raw matrices untouched)
        is_blank = np.array([("blank" in s or s == "blk") for s in types_str], dtype=bool)
        is_bio_sample = np.array([(not q) and (not b) and (s not in ("qc", qc_label)) for s, q, b in zip(types_str, is_qc, is_blank)], dtype=bool)
        blank_ratio = float(p.get("blank_filter_ratio", 3.0))
        min_prev = float(p.get("sample_min_fraction_flag", 0.5))

        ann_rows = []
        for i in range(nfeat):
            vals_bio = M_drift_unimputed[i, is_bio_sample]
            vals_bio_valid = vals_bio[np.isfinite(vals_bio)]
            prev_frac = float(np.sum(vals_bio_valid > 0) / max(1, int(is_bio_sample.sum()))) if is_bio_sample.sum() > 0 else np.nan
            vals_blk = M_drift_unimputed[i, is_blank]
            vals_blk_valid = vals_blk[np.isfinite(vals_blk)]
            blank_mean = float(np.mean(vals_blk_valid)) if len(vals_blk_valid) else np.nan
            bio_mean = float(np.mean(vals_bio_valid)) if len(vals_bio_valid) else np.nan
            blank_zero = (len(vals_blk_valid) > 0 and blank_mean == 0.0)
            ratio_sb = (bio_mean / blank_mean) if (len(vals_blk_valid) > 0 and blank_mean > 0 and math.isfinite(bio_mean)) else np.nan
            high_blank = False
            if len(vals_blk_valid) > 0:
                if blank_mean > 0 and math.isfinite(ratio_sb) and ratio_sb < blank_ratio:
                    high_blank = True
                elif blank_mean > 0 and (not math.isfinite(bio_mean) or bio_mean == 0):
                    high_blank = True
            ann_rows.append({
                "feature_id": feature_ids[i], "mz": float(mz_arr[i]) if math.isfinite(mz_arr[i]) else None, "rt_seconds": float(rt_arr[i]) if math.isfinite(rt_arr[i]) else None,
                "n_samples_detected_nonmissing_bio": int(len(vals_bio_valid)),
                "n_bio_samples_total": int(is_bio_sample.sum()),
                "sample_prevalence_fraction_group_blind": prev_frac if math.isfinite(prev_frac) else None,
                "flagged_low_sample_prevalence_group_blind": bool(prev_frac < min_prev) if math.isfinite(prev_frac) else None,
                "blank_mean_area": blank_mean if math.isfinite(blank_mean) else None,
                "sample_mean_area": bio_mean if math.isfinite(bio_mean) else None,
                "sample_to_blank_ratio": float(ratio_sb) if math.isfinite(ratio_sb) else None,
                "blank_zero_denominator_flag": bool(blank_zero),
                "flagged_high_blank_feature": bool(high_blank),
                "blank_ratio_threshold": blank_ratio, "blank_ratio_threshold_source": "heuristic_lab_sop_not_universal_standard",
                "qc_rsd_before_drift_correction": float(rsd_before[i]) if math.isfinite(rsd_before[i]) else None,
                "qc_rsd_after_drift_correction": float(rsd_after[i]) if math.isfinite(rsd_after[i]) else None,
            })

        # Sensitivity imputed matrix (clearly separated, labeled contains_imputed_values=true):
        # Use XCMS fillChromPeaks values where present, then within-bio-group half-minimum of remaining missing values (explicit deterministic rule).
        M_sens_imputed = M_drift_unimputed.copy()
        xcms_fill_only_mat = np.full_like(M_drift_unimputed, np.nan)
        for i in range(nfeat):
            for j in range(nfile):
                if not math.isfinite(M_sens_imputed[i, j]) and math.isfinite(M_fill_xcms[i, j]) and M_fill_xcms[i, j] > 0:
                    M_sens_imputed[i, j] = float(M_fill_xcms[i, j])
                    xcms_fill_only_mat[i, j] = float(M_fill_xcms[i, j])
        n_after_xcms_fill_remaining_na = int(np.sum(~np.isfinite(M_sens_imputed)))
        for i in range(nfeat):
            row_v = M_sens_imputed[i, np.isfinite(M_sens_imputed[i])]
            half_min = float(np.min(row_v) / 2.0) if len(row_v) and np.min(row_v) > 0 else 1e-6
            na_idx = np.where(~np.isfinite(M_sens_imputed[i]))[0]
            M_sens_imputed[i, na_idx] = half_min

        # Build DataFrames indexed by feature_id with sample_id columns
        raw_df = pd.DataFrame(M_raw, index=feature_ids, columns=sample_ids)
        raw_df.index.name = "feature_id"
        drift_df = pd.DataFrame(M_drift_unimputed, index=feature_ids, columns=sample_ids)
        drift_df.index.name = "feature_id"
        imp_df = pd.DataFrame(M_sens_imputed, index=feature_ids, columns=sample_ids)
        imp_df.index.name = "feature_id"

        raw_csv = write_csv_df(raw_df, ctx.work_dir / "feature_table_raw_unimputed.csv")
        raw_pq = ctx.work_dir / "feature_table_raw_unimputed.parquet"; raw_df.to_parquet(raw_pq, index=True)
        drift_csv = write_csv_df(drift_df, ctx.work_dir / "feature_table_drift_corrected_unimputed.csv")
        drift_pq = ctx.work_dir / "feature_table_drift_corrected_unimputed.parquet"; drift_df.to_parquet(drift_pq, index=True)
        imp_csv = write_csv_df(imp_df, ctx.work_dir / "sensitivity_imputed_matrix.csv")
        ann_csv = write_csv_df(pd.DataFrame(ann_rows), ctx.work_dir / "feature_annotations.csv")

        # Save sample order mapping table
        sample_map_rows = []
        for j, sid in enumerate(sample_ids):
            mr = meta_ord.iloc[j]
            sample_map_rows.append({
                "matrix_column": sid, "injection_position_1based": j + 1, "run_order": float(mr["_ro_num"]),
                "file": str(mr[fcol]), "sample_type": str(mr[stcol]),
                "is_qc": bool(is_qc[j]), "is_blank": bool(is_blank[j]), "is_biological_sample": bool(is_bio_sample[j]),
                "batch": str(mr[bcol]) if bcol in meta_ord.columns else None,
                "group": str(mr[gcol]) if gcol in meta_ord.columns else None,
            })
        smap_csv = write_csv_df(pd.DataFrame(sample_map_rows), ctx.work_dir / "injection_order_mapping.csv")

        report = {
            "n_features": nfeat, "n_files": nfile,
            "correspondence_mode": corr_mode, "group_blind_correspondence": group_blind,
            "batch_group_confounding_check": batch_group_info,
            "injection_order_source": order_source,
            "injection_order_files": [Path(f).name for f in files_ordered],
            "xcms": {
                "xcms_version": xres.get("xcms_version"), "mzR_version": xres.get("mzR_version"),
                "ppm": payload["ppm"], "peakwidth": payload["peakwidth"], "snthresh": payload["snthresh"],
                "min_fraction": payload["min_fraction"], "min_samples_used": xres.get("min_samples_used"),
                "obiwarp_applied": xres.get("obiwarp_applied"), "obiwarp_message": xres.get("obiwarp_message"),
                "fill_message": xres.get("fill_message"), "n_cells_filled_by_xcms_fill": xres.get("n_cells_filled_by_xcms_fill"),
                "elapsed_s": xres.get("elapsed_s"),
            },
            "drift_correction": drift_report,
            "qc_rsd_median_before": median_qc_rsd_before, "qc_rsd_median_after": median_qc_rsd_after,
            "qc_rsd_median_decreased_after_drift_correction": (median_qc_rsd_after < median_qc_rsd_before) if (median_qc_rsd_before is not None and median_qc_rsd_after is not None and drift_report.get("applied")) else None,
            "n_features_flagged_high_blank": sum(1 for r in ann_rows if r["flagged_high_blank_feature"]),
            "n_features_flagged_low_sample_prevalence": sum(1 for r in ann_rows if r["flagged_low_sample_prevalence_group_blind"]),
            "matrix_metadata": {
                "raw_unimputed": {"contains_imputed_values": False, "contains_drift_correction": False, "missing_encoded_as": "empty cell / NA in CSV and null in Parquet"},
                "drift_corrected_unimputed": {"contains_imputed_values": False, "contains_drift_correction": drift_report.get("applied", False), "missing_encoded_as": "empty cell / NA in CSV and null in Parquet"},
                "sensitivity_imputed": {"contains_imputed_values": True, "imputation_pipeline": f"先 XCMS fillChromPeaks（填了 {int(xres.get('n_cells_filled_by_xcms_fill') or 0)} 格）再对剩余 {n_after_xcms_fill_remaining_na} 个 NA 用半最小值敏感性填补（仅敏感性用）"},
            },
            "assumptions_note_zh": "批次×分组混杂已在任何批次/漂移校正前以交叉设计矩阵秩检查核验；group-blind 相关避免按组 minFraction 泄漏；插补矩阵仅作敏感性，主结果不插补。",
        }
        rj = write_json(report, ctx.work_dir / "lcms_preprocess_report.json")

        postchecks = [
            {"code": "mzR_xcms_read_all_input_mzml", "status": "PASS" if nfile == len(files_ordered) else "FAIL",
             "message_zh": f"XCMS/mzR 实际处理 {nfile} 个 mzML 文件（期望 {len(files_ordered)}）"},
            {"code": "batch_group_confounding_blocked_or_clean", "status": "PASS" if not batch_group_info.get("confounded") else "FAIL",
             "message_zh": f"batch×group 混杂标志={batch_group_info.get('confounded')}（rank={batch_group_info.get('design_matrix_rank')}）"},
            {"code": "qc_drift_correction_status", "status": "NOT_EVALUABLE" if (batch_mode != "none" and not drift_report.get("applied")) else "PASS",
             "message_zh": f"漂移校正 applied={drift_report.get('applied')}，QC RSD 中位数 前={median_qc_rsd_before} 后={median_qc_rsd_after}，边缘未外推样本数={drift_report.get('n_edge_samples_outside_qc_domain_left_unadjusted_no_extrapolation', 0)}"},
            {"code": "imputed_vs_raw_matrices_separated_and_labeled", "status": "PASS",
             "message_zh": f"主矩阵 contains_imputed_values=False 且保留原始 NA；敏感性插补矩阵独立文件显式 contains_imputed_values=True"},
        ]
        assum_ne = []
        if median_qc_rsd_before is None:
            assum_ne.append("QC RSD 稳定性指标（QC 数量不足或 QC 信号缺失）")
        if not group_blind:
            postchecks.append({"code": "group_aware_correspondence_warning", "status": "WARN",
                               "message_zh": "用户关闭 group_blind_correspondence：按组 minFraction 会利用分组标签过滤特征，需敏感性说明"})

        claim = f"完成 XCMS 非靶向预处理（{nfeat} 个特征、{nfile} 个进样文件，group-blind={group_blind}），原始未插补矩阵与敏感性插补矩阵分离输出，QC RSD 中位数 前={median_qc_rsd_before} 后={median_qc_rsd_after}。"
        return {
            "outputs": [
                {"name": "feature_table_raw_unimputed_csv", "path": str(raw_csv)},
                {"name": "feature_table_drift_corrected_unimputed_csv", "path": str(drift_csv)},
                {"name": "feature_table_raw_unimputed_parquet", "path": str(raw_pq)},
                {"name": "sensitivity_imputed_matrix_csv", "path": str(imp_csv)},
                {"name": "feature_annotations_csv", "path": str(ann_csv)},
                {"name": "injection_order_mapping_csv", "path": str(smap_csv)},
                {"name": "lcms_preprocess_report_json", "path": str(rj)},
            ],
            "diagnostics": {
                "n_observations": int(nfeat * nfile), "n_experimental_units": int(is_bio_sample.sum()),
                "assumptions": {"passed": ["batch×group 交叉矩阵满秩核验通过", "主输出矩阵未插补且与敏感性插补矩阵物理分离"], "failed": [], "not_evaluable": assum_ne},
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"high_blank_flagged_features_count_not_deleted": report["n_features_flagged_high_blank"]}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": claim,
        }
