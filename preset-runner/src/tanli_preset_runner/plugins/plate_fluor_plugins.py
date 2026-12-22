from __future__ import annotations

import hashlib
import json
import math
import platform
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy
from scipy import stats

from ..common import read_table, sha256_file, write_csv_df, write_json
from ..plugin_base import BasePlugin, PluginContext, PluginError
from ._common_util import qm

TIME_TO_MIN = {"s": 1.0 / 60.0, "min": 1.0, "h": 60.0}
CAL_CONC_TO_NMOL_ML = {
    "nmol_per_mL": 1.0,
    "umol_per_L": 1.0,
    "pmol_per_uL": 1.0,
    "nmol_per_L": 0.001,
    "umol_per_mL": 1000.0,
}
UNIT_FROM_NMOL_G_MIN = {
    "nmol_per_g_per_min": 1.0,
    "umol_per_kg_per_min": 1.0,
    "nmol_per_g_per_h": 60.0,
    "umol_per_kg_per_h": 60.0,
}
WELL_ROLES = ("sample", "inhibitor_control", "abiotic_control", "substrate_blank", "reagent_blank")

_PARAM_DEFAULTS: Dict[str, Any] = {'input_layout': 'long',
 'well_column': 'well',
 'time_column': 'time',
 'signal_column': 'fluorescence',
 'time_header_prefix': '',
 'input_sheet': None,
 'time_unit': 'min',
 'duplicate_time_policy': 'error',
 'unmapped_kinetics_well_policy': 'error',
 'enzyme_label': 'BG',
 'fluorophore_label': '4-MU',
 'excitation_nm': 365.0,
 'emission_nm': 450.0,
 'temperature_c': None,
 'buffer_ph': None,
 'substrate_conc_um': None,
 'calibration_matrix_mode': 'matrix_matched',
 'require_sample_matched_cal': False,
 'cal_conc_column': 'concentration',
 'cal_signal_column': 'signal',
 'cal_sample_id_column': None,
 'cal_conc_unit': 'nmol_per_mL',
 'cal_weight_mode': 'none',
 'cal_exclude_zero_point': False,
 'min_cal_points': 4,
 'cal_min_r2': 0.99,
 'cal_auto_prefix': True,
 'cal_conc_min': None,
 'cal_conc_max': None,
 'well_role_column': 'well_role',
 'sample_id_column': 'sample_id',
 'pair_id_column': None,
 'normalization_mode': 'dry_soil_mass_per_well',
 'soil_dry_mass_g': None,
 'soil_mass_wet_g': None,
 'moisture_fraction': None,
 'moisture_basis': 'dry_weight',
 'extract_dry_soil_g': None,
 'extract_soil_mass_wet_g': None,
 'extract_volume_ml': None,
 'aliquot_volume_column': 'sample_aliquot_ul',
 'reaction_volume_ul': 200.0,
 'dilution_factor': 1.0,
 'output_unit': 'umol_per_kg_per_h',
 'background_mode': 'sample_matched_inhibitor',
 'allow_unsubtracted_fallback': False,
 'background_estimator': 'mean',
 'inhibition_efficiency': None,
 'inhibition_efficiency_verified': False,
 'inhibitor_quenching_checked': False,
 'x_axis_mode': 'time',
 'rate_fit_space': 'signal',
 'window_strategy': 'initial_preferred_longest',
 'search_t_min': None,
 'search_t_max': None,
 'min_window_points': 5,
 'min_window_duration_min': None,
 'window_min_r2': 0.98,
 'curvature_alpha': 0.1,
 'max_abs_curvature_ratio': 0.05,
 'min_durbin_watson': 0.8,
 'use_slope_plateau_gate': True,
 'slope_stability_tol': 0.15,
 'span_tie_tolerance_frac': 0.05,
 'allow_fallback_window': False,
 'manual_t_start': None,
 'manual_t_end': None,
 'warn_cal_span_exceeded': True,
 'alpha': 0.05,
 'n_bootstrap': 200,
 'random_seed': 42,
 'compute_early_window_sensitivity': True,
 'max_plot_panels': 12}
_NULLABLE_KEYS = frozenset(k for k, v in _PARAM_DEFAULTS.items() if v is None)
SENS_CONSISTENT_REL_DIFF = 0.35


def _clean(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return None
    return fv if math.isfinite(fv) else None


def _clean_deep(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _clean_deep(v) for k, v in obj.items() if not str(k).startswith("_plot_")}
    if isinstance(obj, (list, tuple)):
        return [_clean_deep(x) for x in obj]
    if isinstance(obj, (bool, np.bool_)) or obj is None or isinstance(obj, str):
        return bool(obj) if isinstance(obj, (bool, np.bool_)) else obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        fv = float(obj)
        return fv if math.isfinite(fv) else None
    return obj


def _resolve_params(raw: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(_PARAM_DEFAULTS)
    for k, v in (raw or {}).items():
        if k not in _PARAM_DEFAULTS:
            continue
        if v is None and k not in _NULLABLE_KEYS:
            continue
        out[k] = v
    return out


def _row_float(row: Dict[str, Any], col: str) -> Optional[float]:
    if col not in row or row[col] is None:
        return None
    try:
        if pd.isna(row[col]):
            return None
    except (TypeError, ValueError):
        pass
    fv = _clean(row[col])
    return fv


def _row_str(row: Dict[str, Any], col: str) -> Optional[str]:
    if col not in row or row[col] is None:
        return None
    try:
        if pd.isna(row[col]):
            return None
    except (TypeError, ValueError):
        pass
    s = str(row[col]).strip()
    return s if s else None


def _cell_text(v: Any) -> str:
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def _norm_well_series(s: pd.Series) -> pd.Series:
    return s.map(lambda x: "" if x is None or (isinstance(x, float) and math.isnan(x)) else str(x).strip())


def _derived_seed(base_seed: int, key: str) -> int:
    h = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
    return int((int(base_seed) + h) % (2 ** 32))


def _ols(t: np.ndarray, y: np.ndarray) -> Dict[str, Any]:
    t = np.asarray(t, dtype=float)
    y = np.asarray(y, dtype=float)
    n = int(len(t))
    if n < 2:
        return {"n_points": n, "degenerate": True, "slope": 0.0, "intercept_at_zero": None, "slope_se": None,
                "r_squared": 0.0, "sse": None, "durbin_watson": None, "slope_p_value": None,
                "quad_b2": None, "curvature_p_value": None, "curvature_ratio": None, "span_min": 0.0}
    xbar = float(np.mean(t))
    u = t - xbar
    s_uu = float(np.sum(u * u))
    ybar = float(np.mean(y))
    span = float(t[-1] - t[0]) if n >= 2 else 0.0
    if s_uu <= 1e-24:
        return {"n_points": n, "degenerate": True, "slope": 0.0, "intercept_at_zero": ybar, "slope_se": None,
                "r_squared": 0.0, "sse": None, "durbin_watson": None, "slope_p_value": None,
                "quad_b2": None, "curvature_p_value": None, "curvature_ratio": None, "span_min": span}
    sxy = float(np.sum(u * (y - ybar)))
    b1 = sxy / s_uu
    intercept0 = ybar - b1 * xbar
    e = y - (intercept0 + b1 * t)
    sse = float(np.sum(e * e))
    sst = float(np.sum((y - ybar) ** 2))
    r2 = max(0.0, 1.0 - sse / sst) if sst > 1e-24 else 0.0
    eps_sse = 1e-20 * max(1.0, float(np.sum(y * y)))
    df1 = max(1, n - 2)
    if sse <= eps_sse:
        slope_se = 0.0
        slope_p = 0.0 if abs(b1) > 0.0 else 1.0
        dw = 2.0
        b2 = 0.0
        curv_p = 1.0
        curv_ratio = 0.0
        return {"n_points": n, "degenerate": False, "slope": b1, "intercept_at_zero": intercept0,
                "slope_se": slope_se, "r_squared": r2,
                "sse": sse, "durbin_watson": dw, "slope_p_value": slope_p,
                "quad_b2": b2, "curvature_p_value": curv_p, "curvature_ratio": curv_ratio, "span_min": span}
    s2 = sse / df1
    slope_se = math.sqrt(max(0.0, s2 / s_uu))
    if slope_se <= 1e-300:
        slope_p = 0.0 if abs(b1) > 0 else 1.0
    else:
        slope_p = float(2.0 * stats.t.sf(abs(b1 / slope_se), df=df1))
    dw = float(np.sum(np.diff(e) ** 2) / sse) if sse > 0 else 2.0
    if n >= 4:
        X = np.column_stack([np.ones(n), u, u * u])
        coef, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
        res_q = y - X @ coef
        sse_q = float(np.sum(res_q ** 2))
        dfq = max(1, n - 3)
        s2q = sse_q / dfq
        cov = s2q * np.linalg.pinv(X.T @ X)
        se_b2 = math.sqrt(max(0.0, float(cov[2, 2])))
        b2 = float(coef[2])
        if se_b2 <= 1e-30:
            curv_p = 1.0 if abs(b2) <= 1e-12 else 0.0
        else:
            curv_p = float(2.0 * stats.t.sf(abs(b2 / se_b2), df=dfq))
        curv_ratio = abs(b2) * max(0.0, span) / max(abs(b1), 1e-30)
    else:
        b2, curv_p, curv_ratio = 0.0, 1.0, 0.0
    return {"n_points": n, "degenerate": False, "slope": float(b1), "intercept_at_zero": float(intercept0),
            "slope_se": float(slope_se), "r_squared": float(r2), "sse": sse, "durbin_watson": float(dw),
            "slope_p_value": float(slope_p), "quad_b2": float(b2), "curvature_p_value": float(curv_p),
            "curvature_ratio": float(curv_ratio), "span_min": span}


def _weighted_linear(c: np.ndarray, s: np.ndarray, weight_mode: str) -> Dict[str, Any]:
    c = np.asarray(c, dtype=float)
    s = np.asarray(s, dtype=float)
    n = int(len(c))
    c_floor = None
    floor_used = False
    if weight_mode == "none":
        w = np.ones(n, dtype=float)
    else:
        pos = c[c > 0]
        c_floor = float(0.5 * np.min(pos)) if len(pos) else 1.0
        x_eff = np.maximum(c, c_floor)
        floor_used = bool(np.any(c < c_floor))
        w = (1.0 / x_eff) if weight_mode == "inv_x" else (1.0 / (x_eff * x_eff))
    sw = float(np.sum(w))
    if n < 2 or sw <= 0:
        return {"a_cal": None, "b_cal": None, "b_cal_se": None, "r_squared": 0.0, "r_squared_unweighted": None,
                "weight_c_floor": _clean(c_floor), "zero_concentration_weight_floor_applied": False}
    xbar = float(np.sum(w * c) / sw)
    ybar = float(np.sum(w * s) / sw)
    sxx = float(np.sum(w * (c - xbar) ** 2))
    if sxx <= 1e-30:
        return {"a_cal": None, "b_cal": None, "b_cal_se": None, "r_squared": 0.0, "r_squared_unweighted": None,
                "weight_c_floor": _clean(c_floor), "zero_concentration_weight_floor_applied": floor_used}
    sxy = float(np.sum(w * (c - xbar) * (s - ybar)))
    b = sxy / sxx
    a = ybar - b * xbar
    e = s - (a + b * c)
    ss_res = float(np.sum(w * e * e))
    ss_tot = float(np.sum(w * (s - ybar) ** 2))
    r2 = max(0.0, 1.0 - ss_res / ss_tot) if ss_tot > 1e-24 else (1.0 if abs(b) > 0 and ss_res <= 1e-20 * max(1.0, float(np.sum(w * s * s))) else 0.0)
    df = max(1, n - 2)
    b_se = math.sqrt(max(0.0, (ss_res / df) / sxx))
    ubar = float(np.mean(c))
    usxx = float(np.sum((c - ubar) ** 2))
    if usxx > 1e-30:
        ub = float(np.sum((c - ubar) * (s - float(np.mean(s))))) / usxx
        ua = float(np.mean(s)) - ub * ubar
        ue = s - (ua + ub * c)
        ussr = float(np.sum(ue * ue))
        usst = float(np.sum((s - float(np.mean(s))) ** 2))
        r2_u = max(0.0, 1.0 - ussr / usst) if usst > 1e-24 else 0.0
    else:
        r2_u = None
    return {"a_cal": float(a), "b_cal": float(b), "b_cal_se": float(b_se), "r_squared": float(r2),
            "r_squared_unweighted": _clean(r2_u), "weight_c_floor": _clean(c_floor),
            "zero_concentration_weight_floor_applied": floor_used}


def _load_kinetics_table(ctx: PluginContext, p: Dict[str, Any]) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    path = ctx.inputs["kinetics_table"]
    kw: Dict[str, Any] = {}
    if p.get("input_sheet") is not None and Path(path).suffix.lower() in (".xlsx", ".xls"):
        kw["sheet_name"] = p["input_sheet"]
    df = read_table(path, **kw)
    layout = p["input_layout"]
    wcol, tcol, scol = p["well_column"], p["time_column"], p["signal_column"]
    meta: Dict[str, Any] = {"input_layout": layout, "n_rows_raw_input": int(len(df))}
    parts: List[pd.DataFrame] = []
    ignored_cols: List[str] = []
    if layout == "long":
        missing = [c for c in (wcol, tcol, scol) if c not in df.columns]
        if missing:
            raise PluginError("MISSING_KINETICS_COLUMN", f"kinetics_table 缺少列 {missing}（现有列 {list(df.columns)[:20]}）")
        sub = pd.DataFrame({
            "well": _norm_well_series(df[wcol]),
            "t_raw": pd.to_numeric(df[tcol], errors="coerce"),
            "f_raw": pd.to_numeric(df[scol], errors="coerce"),
        })
        parts.append(sub)
    elif layout == "wide_time_rows":
        if tcol not in df.columns:
            raise PluginError("MISSING_KINETICS_COLUMN", f"wide_time_rows 需要时间列 {tcol!r}")
        t_num = pd.to_numeric(df[tcol], errors="coerce")
        for c in df.columns:
            if str(c) == str(tcol):
                continue
            vals = pd.to_numeric(df[c], errors="coerce")
            if not bool(vals.notna().any()):
                ignored_cols.append(str(c))
                continue
            parts.append(pd.DataFrame({"well": str(c).strip(), "t_raw": t_num, "f_raw": vals}))
        meta["ignored_non_numeric_columns"] = ignored_cols
    elif layout == "wide_time_cols":
        if wcol not in df.columns:
            raise PluginError("MISSING_KINETICS_COLUMN", f"wide_time_cols 需要孔位列 {wcol!r}")
        wells = _norm_well_series(df[wcol]).to_numpy()
        prefix = str(p.get("time_header_prefix") or "")
        time_cols: List[Tuple[Any, float]] = []
        for c in df.columns:
            if str(c) == str(wcol):
                continue
            name = str(c).strip()
            if prefix:
                if not name.startswith(prefix):
                    ignored_cols.append(str(c))
                    continue
                name_t = name[len(prefix):].strip()
            else:
                name_t = name
            try:
                tv = float(name_t)
            except (TypeError, ValueError):
                ignored_cols.append(str(c))
                continue
            if math.isfinite(tv):
                time_cols.append((c, tv))
            else:
                ignored_cols.append(str(c))
        if not time_cols:
            raise PluginError("NO_TIME_COLUMNS_IN_WIDE_TABLE", "wide_time_cols 未解析到任何数值时间列")
        for c, tv in time_cols:
            parts.append(pd.DataFrame({
                "well": wells,
                "t_raw": np.full(len(wells), tv, dtype=float),
                "f_raw": pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float),
            }))
        meta["ignored_non_time_columns"] = ignored_cols
    else:
        raise PluginError("UNSUPPORTED_PARAMETER", f"input_layout 不支持 {layout!r}")
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["well", "t_raw", "f_raw"])
    out["orig_row_order"] = np.arange(len(out), dtype=int)
    meta["n_long_rows_melted"] = int(len(out))
    return out, meta


def _load_well_map_df(path: str, p: Dict[str, Any]) -> pd.DataFrame:
    df = read_table(path)
    wcol, rcol, scol = p["well_column"], p["well_role_column"], p["sample_id_column"]
    if wcol not in df.columns or rcol not in df.columns:
        raise PluginError("WELL_MAP_COLUMNS_MISSING", f"well_map 缺少 {wcol!r} 或 {rcol!r}")
    if scol not in df.columns:
        raise PluginError("WELL_MAP_SAMPLE_ID_COLUMN_MISSING", f"well_map 缺少样品标识列 {scol!r}")
    pcol = p.get("pair_id_column")
    if pcol is not None and pcol not in df.columns:
        raise PluginError("PAIR_ID_COLUMN_NOT_FOUND", f"指定 pair_id_column={pcol!r} 但不在 well_map 列中")
    out = df.copy()
    out["__well"] = _norm_well_series(out[wcol])
    out["__role"] = _norm_well_series(out[rcol])
    out["__sid"] = out[scol].map(_cell_text)
    if pcol is not None:
        out["__pair"] = out[pcol].map(_cell_text)
    else:
        out["__pair"] = ""
    return out


def _fit_single_calibration(sub: pd.DataFrame, group_key: str, p: Dict[str, Any]) -> Dict[str, Any]:
    ccol, scol = p["cal_conc_column"], p["cal_signal_column"]
    if ccol not in sub.columns or scol not in sub.columns:
        raise PluginError("CALIBRATION_COLUMNS_MISSING", f"standard_curve 缺少 {ccol!r} 或 {scol!r}")
    factor = CAL_CONC_TO_NMOL_ML[p["cal_conc_unit"]]
    c_raw = pd.to_numeric(sub[ccol], errors="coerce").to_numpy(dtype=float)
    s_raw = pd.to_numeric(sub[scol], errors="coerce").to_numpy(dtype=float)
    n_total = len(sub)
    finite_c = np.isfinite(c_raw)
    nonfinite_conc_excluded = int(np.sum(~finite_c))
    if np.any(finite_c & (c_raw < 0)):
        raise PluginError("NEGATIVE_CAL_CONCENTRATION", f"标曲组 {group_key} 含负浓度点，浓度必须 >= 0")
    base_keep = finite_c & np.isfinite(s_raw)
    nonfinite_signal_excluded = int(np.sum(finite_c & ~np.isfinite(s_raw)))
    idx0 = np.arange(n_total, dtype=int)
    keep = base_keep.copy()
    range_excl: List[float] = []
    zero_excl: List[float] = []

    c_all = c_raw * factor
    if p.get("cal_conc_min") is not None:
        cmin = float(p["cal_conc_min"])
        m_out = keep & (c_all < cmin - 1e-15)
        range_excl.extend(float(x) for x in c_all[m_out])
        keep &= ~m_out
    if p.get("cal_conc_max") is not None:
        cmax = float(p["cal_conc_max"])
        m_out = keep & (c_all > cmax + 1e-15)
        range_excl.extend(float(x) for x in c_all[m_out])
        keep &= ~m_out
    if bool(p.get("cal_exclude_zero_point", False)):
        m_zero = keep & (np.abs(c_all) <= 1e-15)
        zero_excl = [float(x) for x in c_all[m_zero]]
        keep &= ~m_zero

    sig_used_source = s_raw.copy()
    if p["calibration_matrix_mode"] == "external_buffer" and "a_ex" in sub.columns and "a_em" in sub.columns:
        a_ex = pd.to_numeric(sub["a_ex"], errors="coerce").to_numpy(dtype=float)
        a_em = pd.to_numeric(sub["a_em"], errors="coerce").to_numpy(dtype=float)
        has_a = np.isfinite(a_ex) | np.isfinite(a_em)
        neg_a = (np.isfinite(a_ex) & (a_ex < 0)) | (np.isfinite(a_em) & (a_em < 0))
        if np.any(neg_a):
            raise PluginError("NEGATIVE_IFE_ABSORBANCE", f"标曲组 {group_key} 含负吸光度，无法做 Beer-Lambert IFE 校正")
        ax = np.where(np.isfinite(a_ex), a_ex, 0.0)
        ae = np.where(np.isfinite(a_em), a_em, 0.0)
        mult = np.where(has_a, np.power(10.0, (ax + ae) / 2.0), 1.0)
        sig_used_source = s_raw * mult

    sel_idx = idx0[keep]
    if len(sel_idx):
        order = np.lexsort((sel_idx, c_all[sel_idx]))
        sel_idx = sel_idx[order]
    levels: List[List[int]] = []
    for ix in sel_idx:
        cv = float(c_all[ix])
        if levels:
            last_c = float(np.mean([c_all[j] for j in levels[-1]]))
            if abs(cv - last_c) <= 1e-12 * max(1.0, abs(last_c)):
                levels[-1].append(int(ix))
                continue
        levels.append([int(ix)])

    m_levels = len(levels)
    min_cal_points = int(p["min_cal_points"])
    cal_min_r2 = float(p["cal_min_r2"])
    weight_mode = p["cal_weight_mode"]
    auto_prefix = bool(p["cal_auto_prefix"])

    def eval_levels(k: int) -> Tuple[Dict[str, Any], np.ndarray]:
        row_ids: List[int] = []
        for lv in levels[:k]:
            row_ids.extend(lv)
        arr = np.array(sorted(row_ids), dtype=int)
        res = _weighted_linear(c_all[arr], sig_used_source[arr], weight_mode)
        return res, arr

    chosen_k: Optional[int] = None
    best_fit: Optional[Dict[str, Any]] = None
    best_arr: Optional[np.ndarray] = None
    best_k: Optional[int] = None
    prefix_rejections: List[Dict[str, Any]] = []

    if m_levels < 3 or len(sel_idx) < min_cal_points:
        status = "NOT_EVALUABLE"
        reason_code = "INSUFFICIENT_CAL_POINTS"
        if m_levels >= 1 and len(sel_idx) >= 2:
            best_fit, best_arr = eval_levels(m_levels)
            best_k = m_levels
    else:
        if auto_prefix:
            for k in range(m_levels, 2, -1):
                res, arr = eval_levels(k)
                if len(arr) < min_cal_points:
                    break
                b = res.get("b_cal")
                r2 = float(res.get("r_squared") or 0.0)
                ok = (b is not None and b > 0 and r2 >= cal_min_r2)
                if ok:
                    chosen_k = k
                    best_fit, best_arr, best_k = res, arr, k
                    break
                if len(prefix_rejections) < 30:
                    prefix_rejections.append({"n_conc_levels": k, "n_points": int(len(arr)),
                                             "b_cal": _clean(b), "r_squared": _clean(r2)})
            if chosen_k is None:
                status = "NOT_EVALUABLE"
                reason_code = "CALIBRATION_LINEARITY_GATE_FAILED"
                candidates = []
                for k in range(3, m_levels + 1):
                    res, arr = eval_levels(k)
                    if len(arr) >= min_cal_points:
                        candidates.append((float(res.get("r_squared") or 0.0), k, res, arr))
                if candidates:
                    candidates.sort(key=lambda x: (-round(x[0], 12), -x[1]))
                    _, best_k, best_fit, best_arr = candidates[0]
                else:
                    best_fit, best_arr, best_k = eval_levels(m_levels)
                    best_k = m_levels
        else:
            best_fit, best_arr = eval_levels(m_levels)
            best_k = m_levels
            b = best_fit.get("b_cal")
            r2 = float(best_fit.get("r_squared") or 0.0)
            if b is not None and b > 0 and r2 >= cal_min_r2:
                status = "OK"
                reason_code = None
                chosen_k = m_levels
            else:
                status = "NOT_EVALUABLE"
                reason_code = "CALIBRATION_LINEARITY_GATE_FAILED"

    if auto_prefix and chosen_k is not None:
        status = "OK"
        reason_code = None

    used_c: List[float] = []
    used_s: List[float] = []
    dropped_points: List[Dict[str, Any]] = []
    all_unused_plot: List[Tuple[float, float]] = []
    conc_min_used = conc_max_used = cal_span = signal_min_used = signal_max_used = None

    if best_arr is not None and len(best_arr) > 0 and best_fit is not None:
        used_c = [float(x) for x in c_all[best_arr]]
        used_s = [float(x) for x in sig_used_source[best_arr]]
        conc_min_used = float(np.min(used_c))
        conc_max_used = float(np.max(used_c))
        cal_span = float(conc_max_used - conc_min_used)
        signal_min_used = float(np.min(used_s))
        signal_max_used = float(np.max(used_s))
        used_set = set(int(x) for x in best_arr)
        cut_level_c = conc_max_used
        for lv_idx, lv in enumerate(levels):
            for j in lv:
                if j not in used_set:
                    cj = float(c_all[j])
                    sj = float(sig_used_source[j])
                    all_unused_plot.append((cj, sj))
                    reason = ("higher_prefix_failed_r2_or_slope_gate" if (auto_prefix and status == "OK" and cj > cut_level_c + 1e-15)
                              else "point_not_in_selected_calibration_fit")
                    dropped_points.append({"concentration_nmol_ml": cj, "signal_for_fit": sj, "reason": reason})

    a_cal = best_fit.get("a_cal") if best_fit else None
    b_cal = best_fit.get("b_cal") if best_fit else None
    r2_val = best_fit.get("r_squared") if best_fit else None
    return {
        "group_key": str(group_key), "status": status, "reason_code": reason_code,
        "a_cal": _clean(a_cal), "b_cal": _clean(b_cal),
        "b_cal_se": _clean(best_fit.get("b_cal_se")) if best_fit else None,
        "r_squared": _clean(r2_val),
        "r_squared_unweighted": _clean(best_fit.get("r_squared_unweighted")) if best_fit else None,
        "weight_mode": weight_mode, "weight_c_floor": best_fit.get("weight_c_floor") if best_fit else None,
        "zero_concentration_weight_floor_applied": bool(best_fit.get("zero_concentration_weight_floor_applied", False)) if best_fit else False,
        "cal_min_r2": cal_min_r2, "min_cal_points": min_cal_points, "cal_auto_prefix": auto_prefix,
        "n_rows_input_group": int(n_total),
        "n_points_used": int(len(best_arr)) if best_arr is not None else 0,
        "n_conc_levels_total_candidate": int(m_levels),
        "n_conc_levels_used": int(chosen_k if (status == "OK" and chosen_k is not None) else len(set(round(x, 12) for x in used_c))) if used_c else 0,
        "conc_min_used": _clean(conc_min_used), "conc_max_used": _clean(conc_max_used),
        "cal_linear_conc_span": _clean(cal_span),
        "signal_min_used": _clean(signal_min_used), "signal_max_used": _clean(signal_max_used),
        "concentration_unit_internal": "nmol/mL",
        "cal_conc_unit_input": p["cal_conc_unit"],
        "conc_unit_to_nmol_ml_factor": factor,
        "formula": "signal_for_fit = a_cal + b_cal * C_nmol_ml (OLS 或加权 WLS，权重见 weight_mode)",
        "nonfinite_conc_excluded": nonfinite_conc_excluded,
        "nonfinite_signal_excluded": nonfinite_signal_excluded,
        "points_excluded_by_conc_range_count": len(range_excl),
        "points_excluded_as_zero_conc_count": len(zero_excl),
        "n_points_not_in_selected_fit": len(dropped_points),
        "dropped_points_sample": dropped_points[:200],
        "prefix_rejections_sample": prefix_rejections,
        "_plot_used": list(zip(used_c, used_s)),
        "_plot_unused": all_unused_plot,
    }


def _window_metrics_full(t: np.ndarray, y: np.ndarray, i: int, j: int, p: Dict[str, Any]) -> Dict[str, Any]:
    tw = t[i:j + 1]
    yw = y[i:j + 1]
    st = _ols(tw, yw)
    m = j - i + 1
    n_dom = len(t)
    tol = float(p["slope_stability_tol"])
    rel_left = rel_right = None
    b_left = b_right = None
    if i - m >= 0:
        b_left = _ols(t[i - m:i], y[i - m:i])["slope"]
        rel_left = abs(st["slope"] - b_left) / max(abs(st["slope"]), abs(b_left), 1e-12)
    if j + m <= n_dom - 1:
        b_right = _ols(t[j + 1:j + m + 1], y[j + 1:j + m + 1])["slope"]
        rel_right = abs(st["slope"] - b_right) / max(abs(st["slope"]), abs(b_right), 1e-12)
    if rel_left is not None and rel_right is not None:
        plat_status = "both_compared"
        plat_ok = (rel_left <= tol) or (rel_right <= tol)
    elif rel_left is not None:
        plat_status = "left_only"
        plat_ok = rel_left <= tol
    elif rel_right is not None:
        plat_status = "right_only"
        plat_ok = rel_right <= tol
    else:
        plat_status = "no_neighbor_window"
        plat_ok = True

    r2_ok = (st["r_squared"] is not None and st["r_squared"] >= float(p["window_min_r2"]))
    curv_ok = (st["curvature_p_value"] is not None and st["curvature_p_value"] >= float(p["curvature_alpha"]))
    ratio_ok = (st["curvature_ratio"] is not None and st["curvature_ratio"] <= float(p["max_abs_curvature_ratio"]))
    dw_ok = (st["durbin_watson"] is not None and st["durbin_watson"] >= float(p["min_durbin_watson"]))
    nonzero_slope = bool(abs(st["slope"]) > 0.0 and not st["degenerate"])

    failed_gates: List[str] = []
    if not r2_ok:
        failed_gates.append("r_squared")
    if not curv_ok:
        failed_gates.append("curvature_p_value")
    if not ratio_ok:
        failed_gates.append("curvature_ratio")
    if not dw_ok:
        failed_gates.append("durbin_watson")
    if bool(p["use_slope_plateau_gate"]) and not plat_ok:
        failed_gates.append("slope_plateau")
    if not nonzero_slope:
        failed_gates.append("nonzero_slope")

    out = dict(st)
    out.update({
        "i_local": int(i), "j_local": int(j), "t_start_min": float(tw[0]), "t_end_min": float(tw[-1]),
        "span_min": float(tw[-1] - tw[0]),
        "plateau_rel_diff_left": _clean(rel_left), "plateau_rel_diff_right": _clean(rel_right),
        "plateau_neighbor_status": plat_status, "plateau_passed": bool(plat_ok),
        "r2_gate_passed": bool(r2_ok), "curvature_p_gate_passed": bool(curv_ok),
        "curvature_ratio_gate_passed": bool(ratio_ok), "durbin_watson_gate_passed": bool(dw_ok),
        "gates_passed": bool(len(failed_gates) == 0), "failed_gates": failed_gates,
    })
    return out


def _select_window(t_dom: np.ndarray, y_dom: np.ndarray, p: Dict[str, Any]) -> Dict[str, Any]:
    m_min = int(p["min_window_points"])
    n = int(len(t_dom))
    strategy = p["window_strategy"]
    base = {"n_domain_points": n, "profile_window_points": min(m_min, n)}

    def not_eval_out(reason_code: str, failed: List[str], fail_diag: Dict[str, Any]) -> Dict[str, Any]:
        return {
            **base, "selection_status": "NOT_EVALUABLE", "reason_code": reason_code,
            "window_status": "NOT_EVALUABLE", "n_points": 0, "slope": None, "slope_per_min": None,
            "intercept_at_zero": None, "slope_se": None, "slope_se_per_min": None, "r_squared": None,
            "t_start_min": None, "t_end_min": None, "span_min": 0.0, "gates_passed": False,
            "failed_gates": failed, "window_selection_source": strategy, "auto_gates_passed": False,
            "manual_window_gates_passed": None, "failure_diagnostics": fail_diag,
        }

    if strategy == "manual_fixed":
        factor = TIME_TO_MIN[p["time_unit"]]
        m_lo = float(p["manual_t_start"]) * factor
        m_hi = float(p["manual_t_end"]) * factor
        idxs = np.where((t_dom >= m_lo - 1e-12) & (t_dom <= m_hi + 1e-12))[0]
        if len(idxs) < m_min:
            raise PluginError("MANUAL_WINDOW_INSUFFICIENT_POINTS",
                              f"手动窗 [{p['manual_t_start']}, {p['manual_t_end']}] ({p['time_unit']}) 内有效点数 {len(idxs)} < min_window_points {m_min}")
        i0, j0 = int(idxs[0]), int(idxs[-1])
        wm = _window_metrics_full(t_dom, y_dom, i0, j0, p)
        wm["slope_per_min"] = wm["slope"]
        wm["slope_se_per_min"] = wm["slope_se"]
        wm.update(base)
        wm.update({
            "selection_status": "OK", "reason_code": None, "window_status": "OK",
            "window_selection_source": "user_manual_fixed", "auto_gates_passed": False,
            "manual_window_gates_passed": bool(wm["gates_passed"]),
            "min_window_duration_min_used": None,
        })
        return wm

    if n < m_min:
        return not_eval_out("INSUFFICIENT_POINTS_IN_SEARCH_DOMAIN", ["min_window_points"],
                            {"reason": "domain_points_below_min_window_points", "n_domain_points": n, "min_window_points": m_min})

    dts = np.diff(t_dom)
    pos_dts = dts[dts > 1e-12]
    if len(pos_dts) == 0:
        min_span = float("inf")
    elif p.get("min_window_duration_min") is not None:
        min_span = float(p["min_window_duration_min"])
    else:
        min_span = max(float((m_min - 1) * float(np.median(pos_dts))), float(np.min(pos_dts)))

    if math.isinf(min_span) or min_span <= 0:
        return not_eval_out("INSUFFICIENT_POINTS_IN_SEARCH_DOMAIN", ["positive_time_spacing"],
                            {"reason": "non_positive_min_span_or_time_spacing"})

    ii = np.arange(n, dtype=int)
    ig, jg = np.meshgrid(ii, ii, indexing="ij")
    pair_mask = (jg - ig + 1 >= m_min) & (t_dom[jg] - t_dom[ig] >= min_span - 1e-12)
    I, J = np.nonzero(pair_mask)
    if len(I) == 0:
        return not_eval_out("NO_LINEAR_WINDOW_PASSED_GATES", ["min_span_or_points"],
                            {"reason": "no_window_met_min_points_and_min_span", "min_span_min": min_span})

    P_t = np.concatenate([[0.0], np.cumsum(t_dom)])
    P_tt = np.concatenate([[0.0], np.cumsum(t_dom * t_dom)])
    P_ttt = np.concatenate([[0.0], np.cumsum(t_dom ** 3)])
    P_t4 = np.concatenate([[0.0], np.cumsum(t_dom ** 4)])
    P_y = np.concatenate([[0.0], np.cumsum(y_dom)])
    P_yy = np.concatenate([[0.0], np.cumsum(y_dom * y_dom)])
    P_ty = np.concatenate([[0.0], np.cumsum(t_dom * y_dom)])
    P_t2y = np.concatenate([[0.0], np.cumsum(t_dom * t_dom * y_dom)])

    def winsum(P: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return P[b + 1] - P[a]

    cnt = (J - I + 1).astype(float)
    st = winsum(P_t, I, J)
    stt = winsum(P_tt, I, J)
    syt = winsum(P_ty, I, J)
    sy = winsum(P_y, I, J)
    syy = winsum(P_yy, I, J)
    s_uu = stt - st * st / cnt
    vu = s_uu > 1e-24
    if not np.any(vu):
        return not_eval_out("NO_LINEAR_WINDOW_PASSED_GATES", ["time_variance_nonpositive"],
                            {"reason": "all_candidate_windows_time_degenerate"})
    I, J, cnt, st, stt, syt, sy, syy, s_uu = [arr[vu] for arr in (I, J, cnt, st, stt, syt, sy, syy, s_uu)]

    sxy = syt - st * sy / cnt
    sst = np.maximum(0.0, syy - sy * sy / cnt)
    b1_all = np.where(s_uu > 0, sxy / np.maximum(s_uu, 1e-300), 0.0)
    sse_lin_all = np.maximum(0.0, sst - b1_all * sxy)
    r2_all = np.where(sst > 1e-24, np.maximum(0.0, 1.0 - sse_lin_all / np.maximum(sst, 1e-300)), 0.0)

    min_r2 = float(p["window_min_r2"])
    pre_mask = (r2_all >= min_r2) & (np.abs(b1_all) > 0.0)
    near_miss_top: List[Tuple[float, int, int]] = []
    if np.any(~pre_mask):
        fail_r2_indices = np.nonzero(~pre_mask)[0]
        order_near = fail_r2_indices[np.argsort(-r2_all[fail_r2_indices], kind="mergesort")][:4000]
        near_miss_top = [(float(r2_all[k]), int(I[k]), int(J[k])) for k in order_near]

    Ip, Jp, cntp, stp, sp1 = I[pre_mask], J[pre_mask], cnt[pre_mask], st[pre_mask], s_uu[pre_mask]
    r2p = r2_all[pre_mask]
    b1p = b1_all[pre_mask]
    sse_linp = sse_lin_all[pre_mask]
    syyp = syy[pre_mask]
    syp = sy[pre_mask]
    sytp = syt[pre_mask]
    sytp = sytp

    if len(Ip) == 0:
        full_cands_n = 0
        pass_mask = np.zeros(0, dtype=bool)
        tbar_p = np.zeros(0)
        span_p = np.zeros(0)
        curv_ratio_p = np.zeros(0)
        r2_pass_arr = np.zeros(0)
        I_pass = np.zeros(0, dtype=int)
        J_pass = np.zeros(0, dtype=int)
        fail_gate_counts: Dict[str, int] = {"r_squared_or_zero_slope_pregate": int(len(I))}
    else:
        tbar_p = stp / cntp
        span_p = t_dom[Jp] - t_dom[Ip]

        st3 = winsum(P_ttt, Ip, Jp)
        st4 = winsum(P_t4, Ip, Jp)
        st2 = winsum(P_tt, Ip, Jp)
        st2y = winsum(P_t2y, Ip, Jp)
        s2u = sp1
        s3u = st3 - 3.0 * tbar_p * st2 + 2.0 * cntp * (tbar_p ** 3)
        s4u = st4 - 4.0 * tbar_p * st3 + 6.0 * (tbar_p ** 2) * st2 - 3.0 * cntp * (tbar_p ** 4)
        su_y = sytp - stp * syp / cntp
        su2_y = st2y - 2.0 * tbar_p * sytp + (tbar_p ** 2) * syp

        m_c = len(Ip)
        A = np.zeros((m_c, 3, 3), dtype=float)
        A[:, 0, 0] = cntp
        A[:, 0, 2] = A[:, 2, 0] = s2u
        A[:, 1, 1] = s2u
        A[:, 1, 2] = A[:, 2, 1] = s3u
        A[:, 2, 2] = s4u
        rhs = np.zeros((m_c, 3), dtype=float)
        rhs[:, 0] = syp
        rhs[:, 1] = su_y
        rhs[:, 2] = su2_y
        A_inv = np.linalg.pinv(A)
        beta = np.einsum("mij,mj->mi", A_inv, rhs)
        b2p = beta[:, 2]
        sse_qp = np.maximum(0.0, syyp - np.sum(beta * rhs, axis=1))
        dfq = np.maximum(1.0, cntp - 3.0)
        var_b2 = np.maximum(0.0, sse_qp / dfq) * np.maximum(0.0, A_inv[:, 2, 2])
        se_b2 = np.sqrt(var_b2)
        curv_p_vec = np.where(se_b2 > 1e-30,
                              2.0 * stats.t.sf(np.abs(b2p / np.maximum(se_b2, 1e-300)), df=dfq),
                              np.where(np.abs(b2p) <= 1e-12, 1.0, 0.0))
        curv_ratio_vec = np.abs(b2p) * np.maximum(0.0, span_p) / np.maximum(np.abs(b1p), 1e-30)

        dy = np.diff(y_dom)
        dt = np.diff(t_dom)
        P_dyy = np.concatenate([[0.0], np.cumsum(dy * dy)])
        P_dydt = np.concatenate([[0.0], np.cumsum(dy * dt)])
        P_dtt = np.concatenate([[0.0], np.cumsum(dt * dt)])
        s_dyy = P_dyy[Jp] - P_dyy[Ip]
        s_dydt = P_dydt[Jp] - P_dydt[Ip]
        s_dtt = P_dtt[Jp] - P_dtt[Ip]
        sse_diff_e = np.maximum(0.0, s_dyy - 2.0 * b1p * s_dydt + (b1p ** 2) * s_dtt)
        eps_sse_p = 1e-20 * np.maximum(1.0, syyp)
        exact_line = sse_linp <= eps_sse_p
        dw_vec = np.where(exact_line, 2.0, sse_diff_e / np.maximum(sse_linp, 1e-300))
        curv_p_vec = np.where(exact_line, 1.0, curv_p_vec)
        curv_ratio_vec = np.where(exact_line, 0.0, curv_ratio_vec)

        r2_ok_p = r2p >= float(p["window_min_r2"])
        curv_ok_p = curv_p_vec >= float(p["curvature_alpha"])
        ratio_ok_p = curv_ratio_vec <= float(p["max_abs_curvature_ratio"])
        dw_ok_p = dw_vec >= float(p["min_durbin_watson"])

        m_int = (Jp - Ip + 1).astype(int)
        tol = float(p["slope_stability_tol"])
        left_ex = (Ip - m_int) >= 0
        right_ex = (Jp + m_int) <= (n - 1)
        la = np.maximum(0, Ip - m_int)
        lb = np.maximum(0, Ip - 1)
        lc = lb + 1 - la
        lcnt_c = np.maximum(1.0, lc.astype(float))
        lt = winsum(P_t, la, lb)
        ltt = winsum(P_tt, la, lb)
        ly = winsum(P_y, la, lb)
        lty = winsum(P_ty, la, lb)
        luu = np.maximum(0.0, ltt - lt * lt / lcnt_c)
        b_left_vec = np.where(left_ex & (luu > 1e-24), (lty - lt * ly / lcnt_c) / np.maximum(luu, 1e-30), 0.0)
        rel_left_vec = np.where(left_ex, np.abs(b1p - b_left_vec) / np.maximum(np.maximum(np.abs(b1p), np.abs(b_left_vec)), 1e-12), 0.0)
        left_ok_vec = left_ex & (rel_left_vec <= tol)

        ra = np.minimum(n - 1, Jp + 1)
        rb = np.minimum(n - 1, Jp + m_int)
        rcnt = np.maximum(1.0, (rb + 1 - ra).astype(float))
        rt = winsum(P_t, ra, rb)
        rtt = winsum(P_tt, ra, rb)
        ry = winsum(P_y, ra, rb)
        rty = winsum(P_ty, ra, rb)
        ruu = np.maximum(0.0, rtt - rt * rt / rcnt)
        b_right_vec = np.where(right_ex & (ruu > 1e-24), (rty - rt * ry / rcnt) / np.maximum(ruu, 1e-30), 0.0)
        rel_right_vec = np.where(right_ex, np.abs(b1p - b_right_vec) / np.maximum(np.maximum(np.abs(b1p), np.abs(b_right_vec)), 1e-12), 0.0)
        right_ok_vec = right_ex & (rel_right_vec <= tol)

        if bool(p["use_slope_plateau_gate"]):
            any_neighbor = left_ex | right_ex
            plat_ok_p = np.where(any_neighbor, left_ok_vec | right_ok_vec, True)
        else:
            plat_ok_p = np.ones(m_c, dtype=bool)

        pass_mask = r2_ok_p & curv_ok_p & ratio_ok_p & dw_ok_p & plat_ok_p
        fail_gate_counts = {
            "curvature_p_value": int(np.sum(~curv_ok_p)),
            "curvature_ratio": int(np.sum(~ratio_ok_p)),
            "durbin_watson": int(np.sum(~dw_ok_p)),
            "slope_plateau": int(np.sum(~plat_ok_p)) if bool(p["use_slope_plateau_gate"]) else 0,
            "n_windows_passing_pregate_r2": int(m_c),
        }
        I_pass = Ip[pass_mask]
        J_pass = Jp[pass_mask]
        r2_pass_arr = r2p[pass_mask]
        span_pass_arr = span_p[pass_mask]
        curv_ratio_pass = curv_ratio_vec[pass_mask]
        full_cands_n = m_c

    if len(I_pass) > 0:
        if strategy == "initial_preferred_longest":
            max_span = float(np.max(span_pass_arr))
            tol_frac = float(p["span_tie_tolerance_frac"])
            band_local = np.nonzero(span_pass_arr >= max_span * (1.0 - tol_frac) - 1e-12)[0]
            items = [(int(I_pass[k]), int(J_pass[k]), float(r2_pass_arr[k]), float(t_dom[I_pass[k]])) for k in band_local]
            items.sort(key=lambda x: (round(x[3], 12), -round(x[2], 12), x[0]))
            i_sel, j_sel = items[0][0], items[0][1]
        else:
            items = [(int(I_pass[k]), int(J_pass[k]), float(r2_pass_arr[k]), float(span_pass_arr[k]), float(t_dom[I_pass[k]])) for k in range(len(I_pass))]
            items.sort(key=lambda x: (-round(x[3], 12), -round(x[2], 12), round(x[4], 12), x[0]))
            i_sel, j_sel = items[0][0], items[0][1]
        wm = _window_metrics_full(t_dom, y_dom, i_sel, j_sel, p)
        wm["slope_per_min"] = wm["slope"]
        wm["slope_se_per_min"] = wm["slope_se"]
        wm.update(base)
        wm.update({
            "selection_status": "OK", "reason_code": None, "window_status": "OK",
            "window_selection_source": "auto_" + strategy, "auto_gates_passed": bool(wm["gates_passed"]),
            "manual_window_gates_passed": None, "profile_window_points": int(wm["n_points"]),
            "min_window_duration_min_used": _clean(min_span), "n_windows_passing_all_gates": int(len(I_pass)),
        })
        return wm

    if bool(p["allow_fallback_window"]):
        if len(Ip) > 0:
            order_pool = sorted(range(len(Ip)),
                                key=lambda k: (-round(float(r2p[k]), 10), float(curv_ratio_vec[k]), int(Ip[k])))
            i_sel, j_sel = int(Ip[order_pool[0]]), int(Jp[order_pool[0]])
        else:
            i_sel, j_sel = 0, m_min - 1
        wm = _window_metrics_full(t_dom, y_dom, i_sel, j_sel, p)
        wm["slope_per_min"] = wm["slope"]
        wm["slope_se_per_min"] = wm["slope_se"]
        wm.update(base)
        wm.update({
            "selection_status": "OK", "reason_code": None, "window_status": "FALLBACK_WARN",
            "window_selection_source": "exploratory_fallback_unvalidated", "auto_gates_passed": False,
            "manual_window_gates_passed": None, "profile_window_points": int(wm["n_points"]),
            "min_window_duration_min_used": _clean(min_span),
        })
        return wm

    best_diag: Dict[str, Any] = dict(fail_gate_counts)
    if full_cands_n > 0 and len(Ip) > 0:
        shortlist = sorted(range(len(Ip)), key=lambda k: (float(curv_ratio_vec[k]), -round(float(r2p[k]), 12)))[:25]
        exact_near = []
        for k in shortlist:
            c = _window_metrics_full(t_dom, y_dom, int(Ip[k]), int(Jp[k]), p)
            exact_near.append(c)
        exact_near.sort(key=lambda c: (len(c["failed_gates"]), -round(float(c["r_squared"] or 0.0), 12), c["i_local"]))
        c0 = exact_near[0]
        best_diag["best_near_candidate"] = {
            "t_start_min": c0["t_start_min"], "t_end_min": c0["t_end_min"], "n_points": c0["n_points"],
            "span_min": c0["span_min"], "slope_per_min": c0["slope"], "r_squared": c0["r_squared"],
            "curvature_p_value": c0["curvature_p_value"], "curvature_ratio": c0["curvature_ratio"],
            "durbin_watson": c0["durbin_watson"], "plateau_passed": c0["plateau_passed"],
            "failed_gates": c0["failed_gates"],
        }
    elif near_miss_top:
        r2b, ib, jb = near_miss_top[0]
        c_nb = _window_metrics_full(t_dom, y_dom, ib, jb, p)
        best_diag["best_pregate_r2_candidate"] = {
            "t_start_min": c_nb["t_start_min"], "t_end_min": c_nb["t_end_min"], "n_points": c_nb["n_points"],
            "r_squared": c_nb["r_squared"], "window_min_r2": min_r2, "failed_gates": c_nb["failed_gates"],
        }
    return not_eval_out("NO_LINEAR_WINDOW_PASSED_GATES", ["auto_no_qualified_window"], best_diag)


class PlateFluorEnzymeKineticsPlugin(BasePlugin):
    plugin_id = "spectra.plate_fluor.enzyme_kinetics"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        p = _resolve_params(ctx.params)
        blocks: List[Dict[str, Any]] = []

        def block(code: str, msg: str) -> None:
            blocks.append({"code": code, "message_zh": msg})

        try:
            if float(p["reaction_volume_ul"]) <= 0 or float(p["dilution_factor"]) <= 0:
                block("INVALID_VOLUME_OR_DILUTION", "reaction_volume_ul 与 dilution_factor 必须 > 0")
        except (TypeError, ValueError):
            block("INVALID_VOLUME_OR_DILUTION", "reaction_volume_ul 与 dilution_factor 必须为数值且 > 0")
        if int(p["min_window_points"]) < 5:
            block("INVALID_MIN_WINDOW_POINTS", "min_window_points 必须 >= 5（保证二次曲率检验自由度 >= 2）")
        if p.get("inhibition_efficiency") is not None:
            try:
                eta = float(p["inhibition_efficiency"])
                if not (0.0 < eta <= 1.0):
                    block("INVALID_INHIBITION_EFFICIENCY", "inhibition_efficiency 必须在 (0, 1] 区间内")
            except (TypeError, ValueError):
                block("INVALID_INHIBITION_EFFICIENCY", "inhibition_efficiency 必须为 (0, 1] 数值或 null")
        if p["window_strategy"] == "manual_fixed":
            if p.get("manual_t_start") is None or p.get("manual_t_end") is None:
                block("MANUAL_WINDOW_BOUNDS_REQUIRED", "window_strategy=manual_fixed 时必须显式给出 manual_t_start 与 manual_t_end")
            else:
                try:
                    if float(p["manual_t_start"]) >= float(p["manual_t_end"]):
                        block("INVALID_MANUAL_WINDOW_BOUNDS", "manual_t_start 必须严格小于 manual_t_end")
                except (TypeError, ValueError):
                    block("INVALID_MANUAL_WINDOW_BOUNDS", "manual_t_start/manual_t_end 必须为数值")
        if p.get("search_t_min") is not None and p.get("search_t_max") is not None:
            try:
                if float(p["search_t_min"]) >= float(p["search_t_max"]):
                    block("INVALID_SEARCH_TIME_BOUNDS", "search_t_min 必须小于 search_t_max（单位随 time_unit）")
            except (TypeError, ValueError):
                block("INVALID_SEARCH_TIME_BOUNDS", "search_t_min/search_t_max 必须为数值或 null")
        if p.get("cal_conc_min") is not None and p.get("cal_conc_max") is not None:
            try:
                if float(p["cal_conc_min"]) >= float(p["cal_conc_max"]):
                    block("INVALID_CAL_CONC_BOUNDS", "cal_conc_min 必须小于 cal_conc_max")
            except (TypeError, ValueError):
                block("INVALID_CAL_CONC_BOUNDS", "cal_conc_min/cal_conc_max 必须为数值或 null")
        mf_param = p.get("moisture_fraction")
        if mf_param is not None:
            try:
                mf_v = float(mf_param)
                if p["moisture_basis"] == "wet_weight" and not (0.0 <= mf_v < 1.0):
                    block("INVALID_MOISTURE_FRACTION", "moisture_basis=wet_weight 时含水率须在 [0, 1) 内")
                if p["moisture_basis"] == "dry_weight" and mf_v < 0.0:
                    block("INVALID_MOISTURE_FRACTION", "moisture_basis=dry_weight 时含水率须 >= 0")
            except (TypeError, ValueError):
                block("INVALID_MOISTURE_FRACTION", "moisture_fraction 必须为数值或 null")
        if p["normalization_mode"] == "dry_soil_mass_per_well":
            for k in ("soil_dry_mass_g", "soil_mass_wet_g"):
                if p.get(k) is not None:
                    try:
                        if float(p[k]) <= 0:
                            block("INVALID_SOIL_MASS_PARAMETER", f"{k} 若给定必须 > 0")
                    except (TypeError, ValueError):
                        block("INVALID_SOIL_MASS_PARAMETER", f"{k} 必须为数值")
        elif p["normalization_mode"] == "extract_aliquot":
            ev = p.get("extract_volume_ml")
            ed = p.get("extract_dry_soil_g")
            ew = p.get("extract_soil_mass_wet_g")
            bad = False
            try:
                if ev is None or float(ev) <= 0:
                    bad = True
                if ed is None and ew is None:
                    bad = True
                if ed is not None and float(ed) <= 0:
                    bad = True
                if ew is not None and float(ew) <= 0:
                    bad = True
                if ed is None and ew is not None and mf_param is None:
                    bad = True
            except (TypeError, ValueError):
                bad = True
            if bad:
                block("EXTRACT_PARAMETERS_REQUIRED", "extract_aliquot 模式须给正 extract_volume_ml 与正 extract_dry_soil_g（或 extract_soil_mass_wet_g 且给含水率 moisture_fraction）")
        if p["background_mode"] == "unsubtracted_only_if_authorized" and not bool(p["allow_unsubtracted_fallback"]):
            block("UNSUBTRACTED_MODE_NOT_AUTHORIZED", "选择 unsubtracted_only_if_authorized 必须同时显式设 allow_unsubtracted_fallback=true")

        try:
            wm = _load_well_map_df(ctx.inputs["well_map"], p)
        except PluginError as exc:
            block(exc.code, exc.message)
            return blocks
        except Exception as exc:
            block("WELL_MAP_READ_FAILED", f"well_map 读取失败: {exc}")
            return blocks

        if bool((wm["__well"] == "").any()):
            block("EMPTY_WELL_ID_IN_WELL_MAP", "well_map 中存在空白孔位 ID")
        if int(wm["__well"].duplicated().sum()) > 0:
            block("DUPLICATE_WELL_IN_WELL_MAP", "well_map 中 well 列存在重复孔位")
        bad_roles = sorted(set(r for r in wm["__role"] if r not in WELL_ROLES))
        if bad_roles:
            block("INVALID_WELL_ROLE", f"well_role 含未支持角色 {bad_roles}，允许值 {list(WELL_ROLES)}")
        s_mask = wm["__role"] == "sample"
        i_mask = wm["__role"] == "inhibitor_control"
        if not bool(s_mask.any()):
            block("NO_SAMPLE_WELLS_IN_WELL_MAP", "well_map 中没有任何 well_role=sample 的样品孔")
        if bool(((wm["__sid"] == "") & (s_mask | i_mask)).any()):
            block("SAMPLE_ID_MISSING_FOR_ROLE", "sample 或 inhibitor_control 行的 sample_id 不能为空（抑制剂行 sample_id 指明对应样品）")
        if p["background_mode"] == "sample_matched_inhibitor" and not bool(p["allow_unsubtracted_fallback"]):
            sample_sids = sorted(set(s for s in wm.loc[s_mask, "__sid"] if s))
            inh_sids = set(s for s in wm.loc[i_mask, "__sid"] if s)
            missing_sids = [s for s in sample_sids if s not in inh_sids]
            if missing_sids:
                block("INHIBITOR_BACKGROUND_MISSING",
                      f"样品 {missing_sids[:10]} 缺少同样品 sample_id 的 inhibitor_control 背景孔；默认禁止跨样品借背景，确认接受未扣背景风险须显式设 allow_unsubtracted_fallback=true")
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = _resolve_params(ctx.params)
        out_unit = p["output_unit"]
        unit_factor = UNIT_FROM_NMOL_G_MIN[out_unit]
        time_factor = TIME_TO_MIN[p["time_unit"]]
        ctx.log_step("读取并规范化孔位映射 well_map")

        wm = _load_well_map_df(ctx.inputs["well_map"], p)
        wm_by_well: Dict[str, Dict[str, Any]] = {}
        for row in wm.to_dict(orient="records"):
            wm_by_well[str(row["__well"])] = row

        kin_long, kin_meta = _load_kinetics_table(ctx, p)
        ctx.log_step(f"动力学读数整理为长表 {len(kin_long)} 行（input_layout={p['input_layout']}）")

        exclusions: Dict[str, Any] = {
            "nonfinite_time_points_excluded": 0,
            "nonfinite_signal_points_excluded": 0,
            "duplicate_time_points_averaged": 0,
            "unmapped_kinetics_wells_ignored": [],
            "mapped_wells_missing_kinetics": [],
        }

        k_wells = set(str(w) for w in kin_long["well"].unique()) if len(kin_long) else set()
        map_wells = set(wm_by_well.keys())
        unmapped_kin = sorted(k_wells - map_wells)
        if unmapped_kin:
            if p["unmapped_kinetics_well_policy"] == "error":
                raise PluginError("WELL_ROLE_UNDECLARED",
                                  f"动力学表含未在 well_map 声明角色的孔位 {unmapped_kin[:12]}（共 {len(unmapped_kin)} 个）；可显式设 unmapped_kinetics_well_policy='ignore_with_log'")
            exclusions["unmapped_kinetics_wells_ignored"] = unmapped_kin
            kin_long = kin_long[~kin_long["well"].isin(unmapped_kin)].copy()

        map_missing_kin = sorted(w for w in (map_wells - k_wells) if wm_by_well[w]["__role"] == "sample")
        exclusions["mapped_wells_missing_kinetics"] = map_missing_kin

        grouped_kin: Dict[str, pd.DataFrame] = {}
        for w, g in kin_long.groupby("well", sort=True):
            grouped_kin[str(w)] = g.sort_values(["t_raw", "orig_row_order"], kind="mergesort")

        ife_map: Dict[str, Tuple[float, float]] = {}
        if "ife_absorbance_table" in ctx.inputs and ctx.inputs.get("ife_absorbance_table"):
            idf = read_table(ctx.inputs["ife_absorbance_table"])
            wcol_i = p["well_column"] if p["well_column"] in idf.columns else "well"
            if wcol_i not in idf.columns or "a_ex" not in idf.columns or "a_em" not in idf.columns:
                raise PluginError("IFE_TABLE_COLUMNS_MISSING", "ife_absorbance_table 须含孔位列与 a_ex、a_em 列")
            for _, r in idf.iterrows():
                w_id = str(r[wcol_i]).strip()
                ax = _clean(r["a_ex"])
                ae = _clean(r["a_em"])
                if ax is not None and ae is not None:
                    if ax < 0 or ae < 0:
                        raise PluginError("NEGATIVE_IFE_ABSORBANCE", f"孔 {w_id} 的 a_ex/a_em 存在负吸光度，IFE 公式要求非负十进制吸光度")
                    ife_map[w_id] = (ax, ae)

        cal_df = read_table(ctx.inputs["standard_curve"])
        gcol: Optional[str] = None
        if p.get("cal_sample_id_column") is not None:
            gcol = str(p["cal_sample_id_column"])
            if gcol not in cal_df.columns:
                raise PluginError("CAL_GROUP_COLUMN_NOT_FOUND", f"指定 cal_sample_id_column={gcol!r} 不在 standard_curve 列中")
        elif "curve_group" in cal_df.columns:
            gcol = "curve_group"

        cal_groups: Dict[str, pd.DataFrame] = {}
        if gcol is not None:
            keys_series = cal_df[gcol].map(lambda x: _cell_text(x) or "global")
            keys_series = keys_series.map(lambda s: "global" if s == "__global__" else s)
            for gk, sub in cal_df.groupby(keys_series, sort=True):
                cal_groups[str(gk)] = sub
        else:
            cal_groups["global"] = cal_df

        ctx.log_step(f"拟合 {len(cal_groups)} 组荧光标曲（cal_conc_unit={p['cal_conc_unit']}，内部浓度单位 nmol/mL）")
        cal_results: Dict[str, Dict[str, Any]] = {}
        for gk in sorted(cal_groups.keys()):
            cal_results[gk] = _fit_single_calibration(cal_groups[gk], gk, p)

        sample_wells_rows = [r for w, r in wm_by_well.items() if r["__role"] == "sample"]
        sample_sids = sorted({r["__sid"] for r in sample_wells_rows})
        sample_to_cal: Dict[str, Dict[str, Any]] = {}
        cal_assignments: List[Dict[str, Any]] = []
        for sid in sample_sids:
            if sid in cal_results:
                gk = sid
                scope = "sample_matched" if p.get("cal_sample_id_column") is not None else "matched_named_group"
            elif "global" in cal_results:
                gk = "global"
                has_specific = bool(p.get("cal_sample_id_column") is not None) or any(k != "global" for k in cal_results.keys())
                scope = "fallback_global_not_sample_matched" if has_specific else "global_common"
            else:
                gk = None
                scope = "missing_calibration"
            sample_to_cal[sid] = cal_results[gk] if gk is not None else {}
            cal_assignments.append({"sample_id": sid, "cal_group_key": gk, "calibration_scope": scope,
                                    "calibration_status": sample_to_cal[sid].get("status")})

        if bool(p["require_sample_matched_cal"]):
            missing_mm = [a["sample_id"] for a in cal_assignments
                          if p.get("cal_sample_id_column") is None or a["cal_group_key"] != a["sample_id"]]
            if missing_mm:
                raise PluginError("SAMPLE_MATCHED_CAL_MISSING",
                                  f"require_sample_matched_cal=true 但样品 {missing_mm[:10]} 无专属样品分组标曲（且不回退公共标曲）")

        if p["normalization_mode"] == "extract_aliquot":
            extract_dry_mass_total: Optional[float] = _clean(p.get("extract_dry_soil_g"))
            if extract_dry_mass_total is None:
                ew = _clean(p.get("extract_soil_mass_wet_g"))
                mfp = _clean(p.get("moisture_fraction"))
                if ew is not None and mfp is not None:
                    extract_dry_mass_total = ew / (1.0 + mfp) if p["moisture_basis"] == "dry_weight" else ew * (1.0 - mfp)
        else:
            extract_dry_mass_total = None

        all_series: Dict[str, Dict[str, Any]] = {}
        well_fit_rows: List[Dict[str, Any]] = []
        profile_rows: List[Dict[str, Any]] = []

        wells_to_fit = sorted([w for w in wm_by_well.keys() if w in grouped_kin or wm_by_well[w]["__role"] == "sample"])

        ctx.log_step(f"对 {len(wells_to_fit)} 个已声明孔执行预处理与线性窗选择（策略 {p['window_strategy']}）")
        for w in wells_to_fit:
            role = wm_by_well[w]["__role"]
            sid = wm_by_well[w]["__sid"]
            if w not in grouped_kin or len(grouped_kin[w]) == 0:
                fit_row = {
                    "well": w, "well_role": role, "sample_id": sid or None, "window_status": "NOT_EVALUABLE",
                    "reason_code": "MISSING_KINETICS_TRACE", "n_points": 0, "t_start_min": None, "t_end_min": None,
                    "window_selection_source": p["window_strategy"],
                    "failure_diagnostics_json": "{}",
                }
                well_fit_rows.append(fit_row)
                all_series[w] = {"available": False, "fit_row": fit_row}
                continue

            gdf = grouped_kin[w]
            t_num = pd.to_numeric(gdf["t_raw"], errors="coerce").to_numpy(dtype=float)
            f_num = pd.to_numeric(gdf["f_raw"], errors="coerce").to_numpy(dtype=float)
            fin_t = np.isfinite(t_num)
            exclusions["nonfinite_time_points_excluded"] += int(np.sum(~fin_t))
            t1, f1 = t_num[fin_t], f_num[fin_t]
            fin_f = np.isfinite(f1)
            exclusions["nonfinite_signal_points_excluded"] += int(np.sum(fin_t & ~np.isfinite(f_num)))
            t2, f2 = t1[fin_f], f1[fin_f]
            t_min_raw = t2 * time_factor
            order = np.argsort(t_min_raw, kind="mergesort")
            t_s = t_min_raw[order]
            f_s = f2[order]

            if len(t_s):
                dts = np.diff(t_s)
                dup_mask = dts <= 1e-9
                if np.any(dup_mask):
                    if p["duplicate_time_policy"] == "error":
                        raise PluginError("DUPLICATE_TIME_POINT", f"孔 {w} 存在重复时间戳（容差 1e-9 min）；可显式设 duplicate_time_policy='mean' 聚合")
                    new_t: List[float] = []
                    new_f: List[float] = []
                    k_idx = 0
                    n_s = len(t_s)
                    while k_idx < n_s:
                        j_end = k_idx
                        while j_end + 1 < n_s and (t_s[j_end + 1] - t_s[k_idx]) <= 1e-9:
                            j_end += 1
                        new_t.append(float(np.mean(t_s[k_idx:j_end + 1])))
                        new_f.append(float(np.mean(f_s[k_idx:j_end + 1])))
                        exclusions["duplicate_time_points_averaged"] += (j_end - k_idx)
                        k_idx = j_end + 1
                    t_s = np.array(new_t, dtype=float)
                    f_s = np.array(new_f, dtype=float)

            ife_applied = False
            ife_mult = 1.0
            mean_a_sum = None
            if w in ife_map:
                ax, ae = ife_map[w]
                mean_a_sum = ax + ae
                if p["calibration_matrix_mode"] == "external_buffer":
                    ife_mult = float(10.0 ** (mean_a_sum / 2.0))
                    f_corr = f_s * ife_mult
                    ife_applied = True
                else:
                    f_corr = f_s.copy()
            else:
                f_corr = f_s.copy()

            if p.get("search_t_min") is not None or p.get("search_t_max") is not None:
                s_lo = float(p["search_t_min"]) * time_factor if p.get("search_t_min") is not None else -float("inf")
                s_hi = float(p["search_t_max"]) * time_factor if p.get("search_t_max") is not None else float("inf")
            else:
                s_lo, s_hi = -float("inf"), float("inf")
            dom_mask = (t_s >= s_lo - 1e-12) & (t_s <= s_hi + 1e-12)
            t_dom = t_s[dom_mask]
            y_dom = f_corr[dom_mask]

            sel = _select_window(t_dom, y_dom, p)
            sel_clean = _clean_deep(sel)

            fr: Dict[str, Any] = {
                "well": w, "well_role": role, "sample_id": sid or None,
                "window_status": sel_clean["window_status"],
                "reason_code": sel_clean.get("reason_code"),
                "window_selection_source": sel_clean["window_selection_source"],
                "auto_gates_passed": bool(sel_clean.get("auto_gates_passed", False)),
                "manual_window_gates_passed": sel_clean.get("manual_window_gates_passed"),
                "t_start_min": _clean(sel_clean.get("t_start_min")),
                "t_end_min": _clean(sel_clean.get("t_end_min")),
                "span_min": _clean(sel_clean.get("span_min")),
                "n_points": int(sel_clean.get("n_points") or 0),
                "slope_rfu_per_min": _clean(sel_clean.get("slope_per_min")),
                "intercept_at_zero_rfu": _clean(sel_clean.get("intercept_at_zero")),
                "slope_se_rfu_per_min": _clean(sel_clean.get("slope_se_per_min")),
                "r_squared": _clean(sel_clean.get("r_squared")),
                "quad_b2_rfu_per_min2": _clean(sel_clean.get("quad_b2")),
                "curvature_p_value": _clean(sel_clean.get("curvature_p_value")),
                "curvature_ratio": _clean(sel_clean.get("curvature_ratio")),
                "durbin_watson": _clean(sel_clean.get("durbin_watson")),
                "plateau_rel_diff_left": _clean(sel_clean.get("plateau_rel_diff_left")),
                "plateau_rel_diff_right": _clean(sel_clean.get("plateau_rel_diff_right")),
                "plateau_neighbor_status": sel_clean.get("plateau_neighbor_status"),
                "plateau_passed": sel_clean.get("plateau_passed"),
                "failed_gates": json.dumps(sel_clean.get("failed_gates") or [], ensure_ascii=False),
                "failure_diagnostics_json": json.dumps(_clean_deep(sel_clean.get("failure_diagnostics") or {}), ensure_ascii=False),
                "n_domain_points": int(sel_clean.get("n_domain_points") or 0),
                "n_total_valid_points_well": int(len(t_s)),
                "ife_applied": bool(ife_applied),
                "ife_multiplier": float(ife_mult) if ife_applied else None,
            }
            well_fit_rows.append(fr)

            w_pts_prof = int(min(max(int(p["min_window_points"]), int(sel.get("profile_window_points") or int(p["min_window_points"]))), len(t_dom)))
            if len(t_dom) >= w_pts_prof and w_pts_prof >= 2:
                t_lo_sel = sel.get("t_start_min")
                t_hi_sel = sel.get("t_end_min")
                for i0 in range(0, len(t_dom) - w_pts_prof + 1):
                    tw_s = t_dom[i0:i0 + w_pts_prof]
                    yw_s = y_dom[i0:i0 + w_pts_prof]
                    u = tw_s - np.mean(tw_s)
                    suu = float(np.sum(u * u))
                    if suu <= 1e-24:
                        continue
                    b_sl = float(np.sum(u * (yw_s - np.mean(yw_s))) / suu)
                    r_ss = float(np.sum((yw_s - np.mean(yw_s)) ** 2))
                    e_ss = yw_s - (np.mean(yw_s) + b_sl * u)
                    r2_sl = max(0.0, 1.0 - float(np.sum(e_ss * e_ss)) / r_ss) if r_ss > 1e-24 else 0.0
                    tc = float(0.5 * (tw_s[0] + tw_s[-1]))
                    profile_rows.append({
                        "well": w, "well_role": role, "sample_id": sid or None,
                        "window_index": i0, "t_center_min": tc,
                        "window_start_min": float(tw_s[0]), "window_end_min": float(tw_s[-1]),
                        "window_span_min": float(tw_s[-1] - tw_s[0]), "n_points": w_pts_prof,
                        "slope_rfu_per_min": b_sl, "r_squared": r2_sl,
                        "is_selected_window": bool(t_lo_sel is not None and t_hi_sel is not None
                                                  and float(t_lo_sel) - 1e-9 <= tc <= float(t_hi_sel) + 1e-9),
                    })

            all_series[w] = {
                "available": True, "t_s": t_s, "f_corr": f_corr, "t_dom": t_dom, "y_dom": y_dom,
                "sel": sel, "fit_row": fr, "ife_applied": ife_applied, "ife_mult": ife_mult,
                "mean_a_sum": mean_a_sum,
            }

        fit_by_well = {r["well"]: r for r in well_fit_rows}
        inh_rows_all = [r for r in wm_by_well.values() if r["__role"] == "inhibitor_control"]

        def get_matched_inhibitors(sample_row: Dict[str, Any]) -> List[str]:
            sid = sample_row["__sid"]
            pair_val = sample_row.get("__pair", "")
            cands = []
            for r in inh_rows_all:
                if r["__sid"] != sid:
                    continue
                if pair_val and p.get("pair_id_column") is not None:
                    if r.get("__pair", "") != pair_val:
                        continue
                cands.append(r["__well"])
            return sorted(cands)

        def background_in_interval(bg_wells: List[str], t_lo: float, t_hi: float, b_cal: float
                                   ) -> Dict[str, Any]:
            k_list: List[float] = []
            rc_list: List[float] = []
            se_list: List[float] = []
            r2_list: List[float] = []
            used_wells: List[str] = []
            cov_issues: List[str] = []
            m_min = int(p["min_window_points"])
            for bw in bg_wells:
                bs = all_series.get(bw, {})
                if not bs.get("available"):
                    cov_issues.append(f"{bw}:MISSING_KINETICS_TRACE")
                    continue
                ts_full = bs["t_s"]
                fc_full = bs["f_corr"]
                m = (ts_full >= t_lo - 1e-12) & (ts_full <= t_hi + 1e-12)
                n_in = int(np.sum(m))
                if n_in < m_min:
                    cov_issues.append(f"{bw}:only_{n_in}_points_in_interval")
                    continue
                o = _ols(ts_full[m], fc_full[m])
                if o["degenerate"] or o["slope"] is None:
                    cov_issues.append(f"{bw}:degenerate_time_interval")
                    continue
                kb = float(o["slope"])
                k_list.append(kb)
                rc_list.append(kb / b_cal)
                if o["slope_se"] is not None:
                    se_list.append(float(o["slope_se"]) / b_cal)
                else:
                    se_list.append(0.0)
                if o["r_squared"] is not None:
                    r2_list.append(float(o["r_squared"]))
                used_wells.append(bw)
            if not rc_list:
                return {"usable": False, "used_wells": [], "cov_issues": cov_issues, "n_candidate_bg_wells": len(bg_wells)}
            est = p["background_estimator"]
            if est == "mean":
                k_agg = float(np.mean(k_list))
                rc_agg = float(np.mean(rc_list))
            else:
                k_agg = float(np.median(k_list))
                rc_agg = float(np.median(rc_list))
            if se_list and len(se_list) == len(rc_list):
                var_mean = float(np.sum(np.square(se_list))) / (len(se_list) ** 2)
                rc_se_agg = math.sqrt(max(0.0, var_mean))
            else:
                rc_se_agg = None
            return {
                "usable": True, "used_wells": used_wells, "cov_issues": cov_issues,
                "n_candidate_bg_wells": len(bg_wells), "n_bg_wells_used": len(used_wells),
                "k_I_per_min": k_agg, "rC_I": rc_agg, "rC_I_se_approx": _clean(rc_se_agg),
                "inhibitor_slope_sd_rfu_min": float(np.std(k_list, ddof=1)) if len(k_list) >= 2 else None,
                "background_interval_min_r2": min(r2_list) if r2_list else None,
            }

        ctx.log_step("按同样品抑制剂背景与标曲换算样品孔酶活并执行量纲自检")
        well_results: List[Dict[str, Any]] = []
        roundtrip_errs: List[float] = []
        n_bg_quench_assumption_checked = bool(p["inhibitor_quenching_checked"])

        for srow in sorted(sample_wells_rows, key=lambda r: (r["__sid"], r["__well"])):
            w = srow["__well"]
            sid = srow["__sid"]
            srow_dict = dict(srow)
            w_info = all_series.get(w, {"available": False, "fit_row": fit_by_well.get(w, {})})
            fit_r = w_info["fit_row"]
            cal_info = sample_to_cal.get(sid, {})
            cal_scope = next((a["calibration_scope"] for a in cal_assignments if a["sample_id"] == sid), "missing_calibration")
            b_cal = _clean(cal_info.get("b_cal"))
            a_cal = _clean(cal_info.get("a_cal"))
            cal_ok = (cal_info.get("status") == "OK" and b_cal is not None and b_cal > 0)

            v_w_col = _row_float(srow_dict, "reaction_volume_ul")
            v_well_ul = v_w_col if v_w_col is not None else float(p["reaction_volume_ul"])
            dil = float(p["dilution_factor"])
            eta = 1.0 if p.get("inhibition_efficiency") is None else float(p["inhibition_efficiency"])

            m_dry_eq: Optional[float] = None
            dry_mass_source = ""
            if p["normalization_mode"] == "dry_soil_mass_per_well":
                md_col = _row_float(srow_dict, "soil_dry_mass_g")
                mw_col = _row_float(srow_dict, "soil_mass_wet_g")
                mf_col = _row_float(srow_dict, "moisture_fraction")
                if md_col is not None:
                    m_dry_eq = md_col
                    dry_mass_source = "well_map.soil_dry_mass_g"
                elif p.get("soil_dry_mass_g") is not None:
                    m_dry_eq = float(p["soil_dry_mass_g"])
                    dry_mass_source = "param.soil_dry_mass_g"
                else:
                    mw = mw_col if mw_col is not None else (_clean(p.get("soil_mass_wet_g")))
                    mf = mf_col if mf_col is not None else (_clean(p.get("moisture_fraction")))
                    if mw is not None and mf is not None:
                        m_dry_eq = mw / (1.0 + mf) if p["moisture_basis"] == "dry_weight" else mw * (1.0 - mf)
                        dry_mass_source = f"wet_mass_with_{p['moisture_basis']}_moisture"
            else:
                al_col = p["aliquot_volume_column"]
                v_al = _row_float(srow_dict, al_col)
                if v_al is not None and v_al > 0 and extract_dry_mass_total is not None and p.get("extract_volume_ml") is not None:
                    m_dry_eq = extract_dry_mass_total * ((v_al / 1000.0) / float(p["extract_volume_ml"]))
                    dry_mass_source = "extract_dry_mass_times_aliquot_fraction"

            res: Dict[str, Any] = {
                "well": w, "sample_id": sid, "well_role": "sample",
                "replicate": _row_str(srow_dict, "replicate"), "pair_id": srow_dict.get("__pair") or None,
                "enzyme_label": p["enzyme_label"], "fluorophore_label": p["fluorophore_label"],
                "status": "NOT_EVALUABLE", "reason_codes": "[]", "warn_reasons": "[]",
                "window_status": fit_r.get("window_status", "NOT_EVALUABLE"),
                "window_selection_source": fit_r.get("window_selection_source"),
                "auto_gates_passed": bool(fit_r.get("auto_gates_passed", False)),
                "manual_window_gates_passed": fit_r.get("manual_window_gates_passed"),
                "window_t_start_min": fit_r.get("t_start_min"), "window_t_end_min": fit_r.get("t_end_min"),
                "window_span_min": fit_r.get("span_min"), "window_n_points": fit_r.get("n_points", 0),
                "window_r_squared": fit_r.get("r_squared"), "window_curvature_p_value": fit_r.get("curvature_p_value"),
                "window_durbin_watson": fit_r.get("durbin_watson"),
                "slope_rfu_per_min": fit_r.get("slope_rfu_per_min"),
                "slope_se_rfu_per_min": fit_r.get("slope_se_rfu_per_min"),
                "relative_fluor_change_slope": None,
                "background_corrected": False, "unsubtracted_background_used": False,
                "matched_inhibitor_wells": "", "inhibitor_wells_used": "", "n_inhibitor_wells_used": 0,
                "k_I_per_min": None, "inhibitor_slope_sd_rfu_min": None, "background_interval_min_r2": None,
                "eta_used": eta, "inhibition_efficiency_input": p.get("inhibition_efficiency"),
                "inhibition_efficiency_verified": bool(p["inhibition_efficiency_verified"]),
                "b_cal": b_cal, "a_cal": a_cal, "cal_group_key": cal_info.get("group_key"),
                "calibration_scope": cal_scope, "cal_status": cal_info.get("status"),
                "rC_S_nmol_ml_min": None, "rC_I_nmol_ml_min": None, "rC_net_nmol_ml_min": None,
                "rC_net_se_approx": None, "net_rate_p_value": None, "rate_significance_status": None,
                "reaction_volume_ul": v_well_ul if v_well_ul > 0 else None,
                "m_dry_eq_g": m_dry_eq if (m_dry_eq is not None and m_dry_eq > 0) else None,
                "dry_mass_source": dry_mass_source or None, "dilution_factor": dil,
                "rate_nmol_per_min_well": None, "activity_nmol_per_g_per_min": None,
                "activity_umol_per_kg_per_h": None, "activity_value": None, "activity_unit": out_unit,
                "activity_ci_low": None, "activity_ci_high": None, "ci_method": "not_computed",
                "negative_net_rate": False, "not_significant_from_zero": False,
                "cal_linear_span_exceeded": False, "window_fallback_used": fit_r.get("window_status") == "FALLBACK_WARN",
                "manual_window_used": fit_r.get("window_selection_source") == "user_manual_fixed",
            }

            reasons: List[str] = []
            warns: List[str] = []

            if not w_info.get("available") or fit_r.get("window_status") == "NOT_EVALUABLE":
                reasons.append(fit_r.get("reason_code") or "WINDOW_NOT_EVALUABLE")
            if not cal_ok:
                reasons.append("CALIBRATION_NOT_EVALUABLE_OR_MISSING")
            if v_well_ul <= 0:
                reasons.append("INVALID_REACTION_VOLUME")
            if m_dry_eq is None or m_dry_eq <= 0:
                reasons.append("DRY_SOIL_MASS_UNAVAILABLE_OR_NONPOSITIVE")

            bg_info: Optional[Dict[str, Any]] = None
            unsub_mode = False
            rC_net: Optional[float] = None
            rC_I: Optional[float] = None
            rC_I_se: Optional[float] = None

            if not reasons:
                assert b_cal is not None and a_cal is not None and m_dry_eq is not None
                t_lo = float(fit_r["t_start_min"])
                t_hi = float(fit_r["t_end_min"])
                k_s_slope = float(fit_r["slope_rfu_per_min"])
                ts_all = w_info["t_s"]
                fc_all = w_info["f_corr"]
                m_win = (ts_all >= t_lo - 1e-12) & (ts_all <= t_hi + 1e-12)
                t_sel = ts_all[m_win]
                f_sel = fc_all[m_win]

                if p["rate_fit_space"] == "concentration":
                    c_sel = (f_sel - a_cal) / b_cal
                    rC_S = float(_ols(t_sel, c_sel)["slope"])
                else:
                    rC_S = k_s_slope / b_cal

                if p["background_mode"] == "unsubtracted_only_if_authorized" and p["allow_unsubtracted_fallback"]:
                    unsub_mode = True
                else:
                    bg_wells = get_matched_inhibitors(srow_dict)
                    res["matched_inhibitor_wells"] = ";".join(bg_wells)
                    if not bg_wells:
                        if p["allow_unsubtracted_fallback"]:
                            unsub_mode = True
                            warns.append("PAIR_BACKGROUND_MISSING_FALLBACK_UNSUBTRACTED")
                        else:
                            reasons.append("INHIBITOR_PAIR_BACKGROUND_MISSING")
                    else:
                        bg_info = background_in_interval(bg_wells, t_lo, t_hi, b_cal)
                        if not bg_info.get("usable"):
                            if p["allow_unsubtracted_fallback"]:
                                unsub_mode = True
                                warns.append("BACKGROUND_WINDOW_COVERAGE_INSUFFICIENT_FALLBACK_UNSUBTRACTED")
                            else:
                                reasons.append("BACKGROUND_WINDOW_COVERAGE_INSUFFICIENT")
                        else:
                            rC_I = float(bg_info["rC_I"])
                            rC_I_se = _clean(bg_info.get("rC_I_se_approx"))
                            res["inhibitor_wells_used"] = ";".join(bg_info["used_wells"])
                            res["n_inhibitor_wells_used"] = int(bg_info["n_bg_wells_used"])
                            res["k_I_per_min"] = _clean(bg_info["k_I_per_min"])
                            res["inhibitor_slope_sd_rfu_min"] = _clean(bg_info.get("inhibitor_slope_sd_rfu_min"))
                            res["background_interval_min_r2"] = _clean(bg_info.get("background_interval_min_r2"))

                if not reasons:
                    if unsub_mode:
                        res["unsubtracted_background_used"] = True
                        res["background_corrected"] = False
                        rC_I_val = 0.0
                        warns.append("UNSUBTRACTED_BACKGROUND_USER_AUTHORIZED")
                    else:
                        res["background_corrected"] = True
                        rC_I_val = float(rC_I)
                    rC_net = (rC_S - rC_I_val) / eta
                    res["rC_S_nmol_ml_min"] = _clean(rC_S)
                    res["rC_I_nmol_ml_min"] = _clean(rC_I_val)
                    res["rC_net_nmol_ml_min"] = _clean(rC_net)

                    rC_S_se = float(fit_r.get("slope_se_rfu_per_min") or 0.0) / b_cal
                    if rC_I_se is not None and not unsub_mode:
                        rC_net_se = math.sqrt(rC_S_se ** 2 + rC_I_se ** 2) / eta
                    else:
                        rC_net_se = rC_S_se / eta
                    res["rC_net_se_approx"] = _clean(rC_net_se)
                    if rC_net_se <= 1e-30:
                        p_net = 0.0 if abs(rC_net) > 0 else 1.0
                    else:
                        df_net = max(1, int(res["window_n_points"]) - 2)
                        p_net = float(2.0 * stats.t.sf(abs(rC_net / rC_net_se), df=df_net))
                    res["net_rate_p_value"] = _clean(p_net)
                    sig_status = "not_significant_from_zero" if p_net >= float(p["alpha"]) else ("significant_positive" if rC_net > 0 else "significant_negative")
                    res["rate_significance_status"] = sig_status

                    r_nmol_min = rC_net * (v_well_ul / 1000.0)
                    act_nmol_g_min = r_nmol_min * dil / m_dry_eq
                    act_out = act_nmol_g_min * unit_factor
                    res["rate_nmol_per_min_well"] = _clean(r_nmol_min)
                    res["activity_nmol_per_g_per_min"] = _clean(act_nmol_g_min)
                    res["activity_umol_per_kg_per_h"] = _clean(act_nmol_g_min * 60.0)
                    res["activity_value"] = _clean(act_out)

                    act_back = act_out / unit_factor
                    rC_back = (act_back * m_dry_eq / dil) / (v_well_ul / 1000.0)
                    rel_err = abs(rC_back - rC_net) / max(abs(rC_net), 1e-12)
                    roundtrip_errs.append(float(rel_err))

                    n_boot = int(p["n_bootstrap"])
                    if n_boot > 0:
                        seed = _derived_seed(int(p["random_seed"]), f"{sid}:{w}")
                        rng = np.random.default_rng(seed)
                        m_s = len(t_sel)
                        idx_s = rng.integers(0, m_s, size=(n_boot, m_s))
                        xb = t_sel[idx_s]
                        yb = f_sel[idx_s]
                        xm = xb.mean(axis=1, keepdims=True)
                        ym = yb.mean(axis=1, keepdims=True)
                        sxx_b = np.sum((xb - xm) ** 2, axis=1)
                        bS_star = np.where(sxx_b > 1e-24, np.sum((xb - xm) * (yb - ym), axis=1) / np.maximum(sxx_b, 1e-30), k_s_slope)
                        rCS_star = bS_star / b_cal
                        if not unsub_mode and bg_info is not None and bg_info.get("used_wells"):
                            bI_mat = []
                            for bw in bg_info["used_wells"]:
                                ts_b = all_series[bw]["t_s"]
                                fc_b = all_series[bw]["f_corr"]
                                mb = (ts_b >= t_lo - 1e-12) & (ts_b <= t_hi + 1e-12)
                                tb_b = ts_b[mb]
                                fb_b = fc_b[mb]
                                m_b = len(tb_b)
                                idx_b = rng.integers(0, m_b, size=(n_boot, m_b))
                                xb_i = tb_b[idx_b]
                                yb_i = fb_b[idx_b]
                                xmi = xb_i.mean(axis=1, keepdims=True)
                                ymi = yb_i.mean(axis=1, keepdims=True)
                                sxx_i = np.sum((xb_i - xmi) ** 2, axis=1)
                                bI_i = np.where(sxx_i > 1e-24, np.sum((xb_i - xmi) * (yb_i - ymi), axis=1) / np.maximum(sxx_i, 1e-30),
                                                float(_ols(tb_b, fb_b)["slope"]))
                                bI_mat.append(bI_i)
                            Bmat = np.column_stack(bI_mat)
                            bI_star = np.mean(Bmat, axis=1) if p["background_estimator"] == "mean" else np.median(Bmat, axis=1)
                            rCI_star = bI_star / b_cal
                        else:
                            rCI_star = np.zeros(n_boot, dtype=float)
                        rC_net_star = (rCS_star - rCI_star) / eta
                        act_star = rC_net_star * (v_well_ul / 1000.0) * dil / m_dry_eq * unit_factor
                        alpha = float(p["alpha"])
                        res["activity_ci_low"] = _clean(np.percentile(act_star, 100.0 * alpha / 2.0))
                        res["activity_ci_high"] = _clean(np.percentile(act_star, 100.0 * (1.0 - alpha / 2.0)))
                        res["ci_method"] = "window_pairs_bootstrap_percentile"

                    if res["negative_net_rate"] is False and rC_net < 0:
                        res["negative_net_rate"] = True
                    if rC_net < 0:
                        warns.append("NEGATIVE_NET_RATE_RETAINED_NOT_CLAMPED")
                    if p_net >= float(p["alpha"]):
                        res["not_significant_from_zero"] = True
                        warns.append("NET_RATE_NOT_SIGNIFICANT_FROM_ZERO")

                    cal_span = _clean(cal_info.get("cal_linear_conc_span"))
                    if cal_span is not None and abs(k_s_slope) * float(fit_r["span_min"] or 0.0) / b_cal > cal_span:
                        res["cal_linear_span_exceeded"] = True
                        if p["warn_cal_span_exceeded"]:
                            warns.append("WINDOW_CONCENTRATION_SPAN_EXCEEDS_CAL_LINEAR_SPAN")

                    if (not unsub_mode and bg_info is not None and bg_info.get("background_interval_min_r2") is not None
                            and float(bg_info["background_interval_min_r2"]) < float(p["window_min_r2"])):
                        warns.append("BACKGROUND_INTERVAL_NONLINEAR_HEURISTIC")

                    if res["window_fallback_used"]:
                        warns.append("EXPLORATORY_FALLBACK_WINDOW_USED")
                    if res["manual_window_used"] and res["manual_window_gates_passed"] is False:
                        warns.append("MANUAL_WINDOW_FAILED_LINEARITY_GATES")

                    if p["x_axis_mode"] == "intensity_change_vs_intensity" and len(f_sel) >= 2:
                        df_step = np.diff(f_sel)
                        f_at_t = f_sel[1:]
                        if float(np.std(f_at_t)) > 0:
                            res["relative_fluor_change_slope"] = _clean(np.polyfit(f_at_t, df_step, 1)[0])

                    res["status"] = "OK_WITH_WARNINGS" if warns else "OK"

            if reasons and res["activity_value"] is None:
                res["status"] = "NOT_EVALUABLE"
            res["reason_codes"] = json.dumps(reasons, ensure_ascii=False)
            res["warn_reasons"] = json.dumps(warns, ensure_ascii=False)
            res["_warn_list"] = warns
            res["_reason_list"] = reasons
            well_results.append(res)

        ctx.log_step("按样品汇总技术重复并执行前段参考窗敏感性对照")
        summary_rows: List[Dict[str, Any]] = []
        for sid in sample_sids:
            sub = [r for r in well_results if r["sample_id"] == sid]
            vals = [_clean(r["activity_value"]) for r in sub if _clean(r["activity_value"]) is not None]
            vals_clean = [float(v) for v in vals if v is not None]
            n_q = len(vals_clean)
            mean_v = float(np.mean(vals_clean)) if n_q else None
            sd_v = float(np.std(vals_clean, ddof=1)) if n_q >= 2 else None
            med_v = float(np.median(vals_clean)) if n_q else None
            min_v = float(np.min(vals_clean)) if n_q else None
            max_v = float(np.max(vals_clean)) if n_q else None
            any_warn = any(r["status"] == "OK_WITH_WARNINGS" for r in sub)
            some_ne = n_q < len(sub)
            if n_q == 0:
                s_status = "NOT_EVALUABLE"
            elif any_warn or some_ne:
                s_status = "OK_WITH_WARNINGS"
            else:
                s_status = "OK"
            ci_lows = [r["activity_ci_low"] for r in sub if r["status"] != "NOT_EVALUABLE" and r["activity_ci_low"] is not None]
            ci_highs = [r["activity_ci_high"] for r in sub if r["status"] != "NOT_EVALUABLE" and r["activity_ci_high"] is not None]
            summary_rows.append({
                "sample_id": sid, "enzyme_label": p["enzyme_label"], "fluorophore_label": p["fluorophore_label"],
                "activity_unit": out_unit, "sample_status": s_status,
                "mean_activity": _clean(mean_v), "sd_between_technical_wells": _clean(sd_v),
                "between_well_sd_status": "OK" if n_q >= 2 else "NOT_EVALUABLE_SINGLE_OR_NO_WELL",
                "median_activity": _clean(med_v), "min_activity": _clean(min_v), "max_activity": _clean(max_v),
                "mean_ci_low_across_wells": _clean(min(ci_lows)) if ci_lows else None,
                "mean_ci_high_across_wells": _clean(max(ci_highs)) if ci_highs else None,
                "n_quantified_wells": n_q, "n_sample_wells_total": len(sub),
                "n_technical_replicate_wells": len(sub),
                "mean_activity_nmol_per_g_per_min": _clean(mean_v / unit_factor) if mean_v is not None else None,
                "mean_activity_umol_per_kg_per_h": _clean(mean_v / unit_factor * 60.0) if mean_v is not None else None,
                "background_corrected_for_all_quantified": bool(n_q > 0 and all(r["background_corrected"] for r in sub if r["activity_value"] is not None)),
                "calibration_scopes": ";".join(sorted({str(r["calibration_scope"]) for r in sub})),
                "any_window_fallback": any(r["window_fallback_used"] and r["activity_value"] is not None for r in sub),
                "any_cal_linear_span_exceeded": any(r["cal_linear_span_exceeded"] and r["activity_value"] is not None for r in sub),
                "well_activity_values_json": json.dumps(vals_clean, ensure_ascii=False),
                "well_ids_quantified": ";".join(r["well"] for r in sub if r["activity_value"] is not None),
            })

        sens_consistency = "not_applicable"
        sens_records: List[Dict[str, Any]] = []
        if bool(p["compute_early_window_sensitivity"]):
            well_outcomes: List[str] = []
            for r in well_results:
                w = r["well"]
                if r["activity_value"] is None:
                    continue
                ws = all_series.get(w, {})
                if not ws.get("available"):
                    continue
                t_dom = ws["t_dom"]
                y_dom = ws["y_dom"]
                m_min = int(p["min_window_points"])
                m_ref = min(max(m_min, int(r["window_n_points"])), len(t_dom))
                if m_ref < m_min:
                    continue
                t_ref = t_dom[:m_ref]
                y_ref = y_dom[:m_ref]
                o_ref = _ols(t_ref, y_ref)
                if o_ref["degenerate"]:
                    continue
                sid = r["sample_id"]
                cal_info = sample_to_cal.get(sid, {})
                b_cal = _clean(cal_info.get("b_cal"))
                if b_cal is None or b_cal <= 0:
                    continue
                eta = float(r["eta_used"])
                k_ref = float(o_ref["slope"])
                rCS_ref = k_ref / b_cal
                srow_dict = wm_by_well[w]
                bg_ref = None
                if not r["unsubtracted_background_used"]:
                    bg_wells = get_matched_inhibitors(srow_dict)
                    bg_ref = background_in_interval(bg_wells, float(t_ref[0]), float(t_ref[-1]), b_cal)
                    if not bg_ref.get("usable"):
                        sens_records.append({"well": w, "sample_id": sid, "sensitivity_status": "background_unavailable_in_early_window"})
                        continue
                rCI_ref = 0.0 if r["unsubtracted_background_used"] or bg_ref is None else float(bg_ref["rC_I"])
                rCnet_ref = (rCS_ref - rCI_ref) / eta
                v_w = r["reaction_volume_ul"]
                m_d = r["m_dry_eq_g"]
                dil = float(r["dilution_factor"])
                act_ref_nmol_g = rCnet_ref * (v_w / 1000.0) * dil / m_d
                act_auto_nmol_g = float(r["activity_nmol_per_g_per_min"])
                rel_diff = abs(act_auto_nmol_g - act_ref_nmol_g) / max(abs(act_auto_nmol_g), abs(act_ref_nmol_g), 1e-30)
                same_sign = (act_auto_nmol_g * act_ref_nmol_g) >= 0 or max(abs(act_auto_nmol_g), abs(act_ref_nmol_g)) <= 1e-12
                rC_S_se_ref = (float(o_ref["slope_se"]) / b_cal) if o_ref["slope_se"] is not None else 0.0
                if bg_ref is not None and bg_ref.get("rC_I_se_approx") is not None and not r["unsubtracted_background_used"]:
                    rC_se_ref = math.sqrt(rC_S_se_ref ** 2 + float(bg_ref["rC_I_se_approx"]) ** 2) / eta
                else:
                    rC_se_ref = rC_S_se_ref / eta
                if rC_se_ref <= 1e-30:
                    p_ref = 0.0 if abs(rCnet_ref) > 0 else 1.0
                else:
                    p_ref = float(2.0 * stats.t.sf(abs(rCnet_ref / rC_se_ref), df=max(1, m_ref - 2)))
                both_sig = (r["net_rate_p_value"] is not None and float(r["net_rate_p_value"]) < float(p["alpha"]) and p_ref < float(p["alpha"]))
                if not same_sign and both_sig:
                    oc = "direction_disagrees"
                elif rel_diff <= SENS_CONSISTENT_REL_DIFF and same_sign:
                    oc = "consistent"
                else:
                    oc = "direction_consistent_magnitude_varies"
                well_outcomes.append(oc)
                sens_records.append({
                    "well": w, "sample_id": sid, "sensitivity_status": oc,
                    "auto_window_activity_nmol_per_g_per_min": act_auto_nmol_g,
                    "early_ref_window_activity_in_output_unit": act_ref_nmol_g * unit_factor,
                    "early_ref_window_unit": out_unit,
                    "early_ref_t_start_min": float(t_ref[0]), "early_ref_t_end_min": float(t_ref[-1]),
                    "early_ref_n_points": m_ref, "relative_diff_abs": _clean(rel_diff),
                })
            if well_outcomes:
                if "direction_disagrees" in well_outcomes:
                    sens_consistency = "direction_disagrees"
                elif all(o == "consistent" for o in well_outcomes):
                    sens_consistency = "consistent"
                else:
                    sens_consistency = "direction_consistent_magnitude_varies"

        roundtrip_max = max(roundtrip_errs) if roundtrip_errs else None
        n_quantified_wells = sum(1 for r in well_results if r["activity_value"] is not None)
        n_unsub_q = sum(1 for r in well_results if r["activity_value"] is not None and r["unsubtracted_background_used"])
        n_bg_fail_w = sum(1 for r in well_results if r["status"] == "NOT_EVALUABLE"
                          and any(rc in ("BACKGROUND_WINDOW_COVERAGE_INSUFFICIENT", "INHIBITOR_PAIR_BACKGROUND_MISSING") for rc in r["_reason_list"]))
        n_win_fail_w = sum(1 for r in well_results if r["window_status"] == "NOT_EVALUABLE")
        n_fallback_q = sum(1 for r in well_results if r["window_fallback_used"] and r["activity_value"] is not None)
        n_manual_bad_q = sum(1 for r in well_results if r["manual_window_used"] and r["manual_window_gates_passed"] is False and r["activity_value"] is not None)
        n_neg = sum(1 for r in well_results if r["activity_value"] is not None and r["negative_net_rate"])
        n_nonsig = sum(1 for r in well_results if r["activity_value"] is not None and r["not_significant_from_zero"])
        n_cal_span = sum(1 for r in well_results if r["activity_value"] is not None and r["cal_linear_span_exceeded"] and p["warn_cal_span_exceeded"])

        cal_ts = "user_declared" if float(p["cal_min_r2"]) != 0.99 else "literature"
        metrics: List[Dict[str, Any]] = []
        for gk in sorted(cal_results.keys()):
            cr = cal_results[gk]
            c_ok = cr["status"] == "OK" and (cr["b_cal"] is not None and cr["b_cal"] > 0)
            metrics.append(qm(f"cal_slope_b_cal__{gk}", f"标曲斜率 b_cal ({gk})", cr["b_cal"], "RFU/(nmol/mL)",
                              "PASS" if c_ok else "WARN", cal_ts, "batch", ctx,
                              reason_code=None if c_ok else (cr["reason_code"] or "CAL_SLOPE_NONPOSITIVE"),
                              source_citation="https://doi.org/10.3389/fclim.2026.1973949",
                              n=cr["n_points_used"], details={"group_key": gk, "r_squared": cr["r_squared"], "a_cal": cr["a_cal"], "weight_mode": cr["weight_mode"]}))
            metrics.append(qm(f"cal_r_squared__{gk}", f"标曲线性 R² ({gk})", cr["r_squared"], "dimensionless",
                              "PASS" if c_ok else "WARN", cal_ts, "batch", ctx,
                              reason_code=None if c_ok else "CALIBRATION_LINEARITY_GATE_FAILED",
                              source_citation="https://doi.org/10.3389/fclim.2026.1973949",
                              n=cr["n_points_used"], details={"group_key": gk, "cal_min_r2": cr["cal_min_r2"]}))

        for r in well_results:
            m_status = "PASS" if r["status"] == "OK" else ("WARN" if r["status"] == "OK_WITH_WARNINGS" else "NOT_EVALUABLE")
            metrics.append(qm(f"enzyme_activity__{r['well']}", f"{p['enzyme_label']} 潜在酶活 {r['sample_id']}/{r['well']}",
                              r["activity_value"], out_unit, m_status, "not_applicable", "sample", ctx,
                              reason_code=(";".join(r["_reason_list"]) if r["_reason_list"] else (";".join(r["_warn_list"][:2]) if r["_warn_list"] else None)),
                              n=int(r["window_n_points"] or 0),
                              details={"sample_id": r["sample_id"], "well": r["well"],
                                       "window_t_start_min": r["window_t_start_min"], "window_t_end_min": r["window_t_end_min"],
                                       "r_squared": r["window_r_squared"], "background_corrected": r["background_corrected"],
                                       "eta_used": r["eta_used"], "window_selection_source": r["window_selection_source"]}))
            if p["x_axis_mode"] == "intensity_change_vs_intensity" and r["activity_value"] is not None:
                metrics.append(qm(f"relative_fluor_change_index__{r['well']}", f"非速率相对荧光变化斜率 {r['well']}",
                                  r["relative_fluor_change_slope"], "RFU_per_RFU", "WARN", "not_applicable", "sample", ctx,
                                  reason_code="NON_RATE_INDEX_NOT_FOR_ACTIVITY_CONVERSION",
                                  details={"is_time_rate": False, "convertible_to_enzyme_activity": False,
                                           "definition": "OLS slope of dF_step = F(t_i)-F(t_{i-1}) versus F(t_i) within selected window"}))

        rt_status = "NOT_EVALUABLE" if roundtrip_max is None else ("PASS" if roundtrip_max < 1e-9 else "FAIL")
        metrics.append(qm("dimensional_roundtrip_max_rel_err", "酶活量纲逆换算最大相对误差", roundtrip_max, "dimensionless",
                          rt_status, "not_applicable", "run", ctx, details={"tolerance": 1e-9, "n_wells_checked": len(roundtrip_errs)}))

        postchecks: List[Dict[str, Any]] = []
        sample_cal_scopes_ok = []
        for a in cal_assignments:
            ci = sample_to_cal.get(a["sample_id"], {})
            sample_cal_scopes_ok.append(ci.get("status") == "OK" and (ci.get("b_cal") is not None and ci["b_cal"] > 0))
        n_cal_ok_samples = sum(1 for x in sample_cal_scopes_ok if x)
        if sample_cal_scopes_ok and all(sample_cal_scopes_ok):
            postchecks.append({"code": "cal_slope_positive_and_r2_ok", "status": "PASS",
                               "message_zh": f"全部 {len(sample_cal_scopes_ok)} 个样品映射到的标曲均满足 b_cal>0 与 R²>={p['cal_min_r2']}"})
        elif n_cal_ok_samples > 0:
            failed_sids = [a["sample_id"] for a, ok in zip(cal_assignments, sample_cal_scopes_ok) if not ok]
            postchecks.append({"code": "cal_slope_positive_and_r2_ok", "status": "WARN",
                               "message_zh": f"部分样品标曲未过门控（样品 {failed_sids} 活性标为 NOT_EVALUABLE，未硬凑标曲斜率）"})
        else:
            postchecks.append({"code": "cal_slope_positive_and_r2_ok", "status": "FAIL",
                               "message_zh": "全部样品所需标曲均未通过 b_cal>0 与 R² 门控或缺失，无样品可换算酶活"})

        if n_unsub_q == 0 and n_bg_fail_w == 0:
            postchecks.append({"code": "inhibitor_background_paired_or_explicitly_flagged", "status": "PASS",
                               "message_zh": "所有定量样品孔均使用同样品抑制剂背景同窗斜率扣除（未叠加底物空白双重扣除）"})
        else:
            postchecks.append({"code": "inhibitor_background_paired_or_explicitly_flagged", "status": "WARN",
                               "message_zh": f"未扣背景定量孔 {n_unsub_q} 个、因背景窗覆盖不足/配对缺失不可估孔 {n_bg_fail_w} 个（均已显式标旗标，未冒充已扣背景）"})

        if n_quantified_wells == 0 and n_win_fail_w > 0:
            postchecks.append({"code": "selected_windows_meet_linearity_gates", "status": "NOT_EVALUABLE",
                               "message_zh": f"全部 {n_win_fail_w} 个样品孔均未获得可拟合线性窗，未强行给出斜率活性"})
        elif n_fallback_q == 0 and n_manual_bad_q == 0 and n_win_fail_w == 0:
            postchecks.append({"code": "selected_windows_meet_linearity_gates", "status": "PASS",
                               "message_zh": f"全部 {len(well_results)} 个样品孔均获得通过线性门控的拟合窗"})
        else:
            postchecks.append({"code": "selected_windows_meet_linearity_gates", "status": "WARN",
                               "message_zh": f"回退窗定量孔 {n_fallback_q}、手动未过门定量孔 {n_manual_bad_q}、无窗不可估样品孔 {n_win_fail_w}（详见逐孔状态列）"})

        if n_neg + n_nonsig + n_cal_span > 0:
            postchecks.append({"code": "negative_or_nonsignificant_or_cal_span_flags_surfaced", "status": "WARN",
                               "message_zh": f"负净速率孔 {n_neg}、净速率与0不可区分孔 {n_nonsig}、超线性标曲跨度孔 {n_cal_span}：全部保留原值/显式标旗标，未截为0"})
        else:
            postchecks.append({"code": "negative_or_nonsignificant_or_cal_span_flags_surfaced", "status": "PASS",
                               "message_zh": "定量样品孔未出现负净速率、零不显著净速率或超线性标曲跨度告警"})

        if rt_status == "PASS":
            postchecks.append({"code": "dimensional_roundtrip_identity", "status": "PASS",
                               "message_zh": f"全部 {len(roundtrip_errs)} 个定量孔由最终输出活性逆推浓度速率的最大相对误差 {roundtrip_max:.3e} < 1e-9"})
        elif rt_status == "FAIL":
            postchecks.append({"code": "dimensional_roundtrip_identity", "status": "FAIL",
                               "message_zh": f"量纲往返自检最大相对误差 {roundtrip_max} 超过 1e-9 容差"})
        else:
            postchecks.append({"code": "dimensional_roundtrip_identity", "status": "NOT_EVALUABLE",
                               "message_zh": "无成功定量样品孔，量纲往返自检不可评估"})

        assum_passed: List[str] = []
        assum_failed: List[str] = []
        assum_ne: List[str] = []
        if rt_status == "PASS":
            assum_passed.append("反应体积/稀释倍数/干土当量为正且酶活量纲换算往返恒等（相对误差<1e-9）")
        elif rt_status == "FAIL":
            assum_failed.append("酶活量纲换算往返恒等自检失败")
        if p.get("inhibition_efficiency") is not None and bool(p["inhibition_efficiency_verified"]):
            assum_passed.append(f"抑制效率 η={p['inhibition_efficiency']} 由用户给定并经 inhibition_efficiency_verified=true 声明确认")
        else:
            assum_ne.append("inhibitor_complete_inhibition_or_efficiency_not_independently_verified")
        any_bg_used = any(r["background_corrected"] and r["activity_value"] is not None for r in well_results)
        if any_bg_used:
            if n_bg_quench_assumption_checked:
                assum_passed.append("用户声明已完成抑制剂对荧光标记物猝灭影响的加标检查（inhibitor_quenching_checked=true）")
            else:
                assum_ne.append("抑制剂对荧光标记物潜在猝灭效应未独立检查（inhibitor_quenching_checked=false）")
        if n_quantified_wells > 0 and n_fallback_q == 0 and n_manual_bad_q == 0:
            assum_passed.append("所有定量样品孔所选线性窗通过 R²/曲率/残差自相关/平台门控（手动窗仅在其自身指标过门时计入）")
        elif n_fallback_q > 0 or n_manual_bad_q > 0:
            assum_ne.append("部分定量样品孔使用回退窗或手动未过门控窗")
        ext_ife_incomplete = bool(p["calibration_matrix_mode"] == "external_buffer" and
                                  any(r["activity_value"] is not None and not w_info_ife_applied(all_series, r["well"]) for r in well_results))
        any_fallback_cal = any(r["activity_value"] is not None and r["calibration_scope"] == "fallback_global_not_sample_matched" for r in well_results)
        if ext_ife_incomplete or any_fallback_cal:
            assum_ne.append("部分定量样品回退公共标曲或外部标曲未完整 IFE 校正（基质猝灭校正未闭环）")
        if n_unsub_q > 0:
            assum_ne.append("部分样品孔按用户显式授权未扣抑制剂背景")
        if any(r["status"] == "NOT_EVALUABLE" for r in well_results):
            assum_ne.append("部分样品孔未获得可定量活性（详见 well_activity_results_csv 的 reason_codes）")

        clean_well_rows = [_clean_deep({k: v for k, v in r.items() if not k.startswith("_")}) for r in well_results]
        clean_sum_rows = [_clean_deep(r) for r in summary_rows]
        clean_well_fits = [_clean_deep(r) for r in well_fit_rows]
        clean_profiles = [_clean_deep(r) for r in profile_rows]

        cal_json_groups = {gk: _clean_deep(v) for gk, v in cal_results.items()}
        cal_report = {
            "preset_id": self.plugin_id, "model": "signal_for_fit = a_cal + b_cal * C_nmol_ml",
            "internal_concentration_unit": "nmol/mL (= umol/L = uM = 1e-3 umol/mL)",
            "unit_factors_to_nmol_ml": CAL_CONC_TO_NMOL_ML,
            "calibration_matrix_mode": p["calibration_matrix_mode"],
            "cal_sample_id_column": p.get("cal_sample_id_column"), "group_column_used": gcol,
            "groups": cal_json_groups,
            "sample_to_calibration_assignment": cal_assignments,
        }

        versions = {
            "python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
            "scipy": scipy.__version__, "matplotlib": matplotlib.__version__,
        }

        method_report = {
            "preset_id": self.plugin_id, "title_zh": "酶标仪荧光动力学土壤酶活初速度线性窗拟合与基质标曲换算",
            "software_versions": versions,
            "assay_conditions_strenda_style": {
                "enzyme_label": p["enzyme_label"], "fluorophore_label": p["fluorophore_label"],
                "excitation_nm": p["excitation_nm"], "emission_nm": p["emission_nm"],
                "temperature_c": _clean(p.get("temperature_c")), "buffer_ph": _clean(p.get("buffer_ph")),
                "substrate_conc_um": _clean(p.get("substrate_conc_um")),
                "note_zh": "null 表示用户未提供该测定条件元数据（未编造默认值）",
            },
            "time_unit_input": p["time_unit"], "time_to_min_factor": time_factor,
            "coordinate_axis_policy_zh": {
                "primary_rate_axis": "横轴=时间 t（分钟），纵轴=荧光强度 F(t) 或 ΔF(t)；OLS 斜率与截距平移无关",
                "x_axis_mode": p["x_axis_mode"],
                "non_rate_index_note": "intensity_change_vs_intensity 模式下额外输出的 relative_fluor_change_slope 是相邻荧光步增量对 F(t_i) 的斜率，量纲 RFU/RFU，绝不可换算酶活",
            },
            "formulas": {
                "linear_window_fit": "F_corr(t) = intercept_at_zero + slope_rfu_per_min * t_min（中心化 OLS）",
                "signal_to_conc_rate": "rC_S = k_S_per_min / b_cal（signal 空间）或 slope((F-a_cal)/b_cal ~ t_min)（concentration 空间，二者严格等价）",
                "inhibitor_model": "rC_S = rC_bg + rC_true；rC_I = rC_bg + (1-eta)*rC_true → rC_net = (rC_S - rC_I)/eta",
                "molar_rate": "r_nmol_per_min_well = rC_net * (reaction_volume_ul / 1000)",
                "dry_mass_direct": "m_dry = soil_dry_mass_g 或 m_wet/(1+w_dry)（dry_weight 基）或 m_wet*(1-w_wet)（wet_weight 基）",
                "dry_mass_extract_aliquot": "m_dry_eq_g = extract_dry_soil_g * ((sample_aliquot_ul/1000) / extract_volume_ml)",
                "activity_base": "activity_nmol_per_g_per_min = r_nmol_per_min_well * dilution_factor / m_dry_eq_g",
                "output_unit_factors": UNIT_FROM_NMOL_G_MIN,
                "unit_identity": "1 nmol/g = 1 umol/kg，故 1 nmol/(g*min) = 1 umol/(kg*min)，乘 60 得 umol/(kg*h) 或 nmol/(g*h)",
                "ife_external_buffer_only": "F_corr = F_obs * 10^((a_ex+a_em)/2)（仅 external_buffer 模式施加于动力学孔；matrix_matched 模式标曲已含基质猝灭，不重复乘）",
            },
            "background_and_eta": {
                "background_mode": p["background_mode"], "allow_unsubtracted_fallback": p["allow_unsubtracted_fallback"],
                "background_estimator": p["background_estimator"], "eta_used_when_null": 1.0,
                "inhibition_efficiency_input": p.get("inhibition_efficiency"),
                "inhibition_efficiency_verified": bool(p["inhibition_efficiency_verified"]),
                "inhibitor_quenching_checked": bool(p["inhibitor_quenching_checked"]),
                "double_background_subtraction_avoided": True,
            },
            "window_selection": {
                "window_strategy": p["window_strategy"], "min_window_points": int(p["min_window_points"]),
                "window_min_r2": float(p["window_min_r2"]), "curvature_alpha": float(p["curvature_alpha"]),
                "max_abs_curvature_ratio": float(p["max_abs_curvature_ratio"]),
                "min_durbin_watson": float(p["min_durbin_watson"]),
                "use_slope_plateau_gate": bool(p["use_slope_plateau_gate"]),
                "slope_stability_tol": float(p["slope_stability_tol"]),
                "span_tie_tolerance_frac": float(p["span_tie_tolerance_frac"]),
                "allow_fallback_window": bool(p["allow_fallback_window"]),
            },
            "sensitivity_consistency": sens_consistency,
            "sensitivity_definition_zh": f"自动窗活性与搜索域最前等点数参考窗活性对比：|a_auto-a_ref|/max(|a_auto|,|a_ref|,1e-30)<={SENS_CONSISTENT_REL_DIFF} 且同号记 consistent（启发阈值）；方向相反且两者 p<alpha 记 direction_disagrees；其余可比较不一致记 direction_consistent_magnitude_varies",
            "parameter_snapshot": _clean_deep(p),
            "kinetics_load_meta": kin_meta,
            "exclusions": exclusions,
            "assumptions": {"passed": assum_passed, "failed": assum_failed, "not_evaluable": assum_ne},
            "postchecks": postchecks,
            "n_observations": int(sum(int(r["window_n_points"] or 0) for r in well_results if r["activity_value"] is not None)),
            "n_experimental_units": len(sample_sids),
            "counting_convention_zh": "n_observations = 成功定量样品孔选中窗内动力学观测点总数；n_experimental_units = 独立 sample_id 个数（孔为观测/技术重复层级）",
            "input_sha256": {k: sha256_file(v) for k, v in ctx.inputs.items() if Path(v).is_file()},
            "limitations_zh": [
                "测定值为特定底物浓度与缓冲 pH/温度下的潜在胞外酶活性（potential activity），非土壤原位实际酶促速率",
                "抑制剂背景扣除假定抑制剂不改变非酶水解背景且不猝灭荧光标记物；未做加标猝灭检查时该前提标为 NOT_EVALUABLE",
                "η=1 默认仅为完全抑制假设；未独立验证时结论置信度按规则降级",
                "样品内多孔为技术重复而非自动独立生物学重复，本方法不做跨组显著性检验",
                "bootstrap CI 主要反映窗内动力学拟合与背景孔抽样变异，不完全包含标曲参数协方差",
                "extract_aliquot 模式若分取未澄清悬液，默认孔内固含均一代表整体提取体系",
            ],
            "sample_summary_rows": clean_sum_rows,
            "sensitivity_details_sample": sens_records[:500],
        }

        ctx.log_step("写出 CSV/JSON 结果表与 PNG 诊断图")
        p_sum_csv = write_csv_df(pd.DataFrame(clean_sum_rows), ctx.work_dir / "enzyme_activity_summary.csv")
        p_well_csv = write_csv_df(pd.DataFrame(clean_well_rows), ctx.work_dir / "well_activity_results.csv")
        p_fits_csv = write_csv_df(pd.DataFrame(clean_well_fits), ctx.work_dir / "well_window_fits.csv")
        p_prof_csv = write_csv_df(pd.DataFrame(clean_profiles), ctx.work_dir / "sliding_window_diagnostics.csv")
        p_cal_json = write_json(cal_report, ctx.work_dir / "calibration_report.json")
        p_method_json = write_json(_clean_deep(method_report), ctx.work_dir / "method_report.json")

        png_kin = ctx.work_dir / "kinetics_fit_diagnostics.png"
        _plot_kinetics_diagnostics(png_kin, well_results, all_series, wm_by_well, get_matched_inhibitors, p, out_unit)
        png_cal = ctx.work_dir / "calibration_curve.png"
        _plot_calibrations(png_cal, cal_results, p)

        outputs = [
            {"name": "enzyme_activity_summary_csv", "path": str(p_sum_csv)},
            {"name": "well_activity_results_csv", "path": str(p_well_csv)},
            {"name": "well_window_fits_csv", "path": str(p_fits_csv)},
            {"name": "sliding_window_diagnostics_csv", "path": str(p_prof_csv)},
            {"name": "calibration_report_json", "path": str(p_cal_json)},
            {"name": "method_report_json", "path": str(p_method_json)},
            {"name": "kinetics_fit_diagnostics_png", "path": str(png_kin)},
            {"name": "calibration_curve_png", "path": str(png_cal)},
        ]

        cand_claims = [{
            "claim_id": "C_potential_enzyme_activity_descriptive",
            "text_zh": (f"在 {p['enzyme_label']} 测定条件（缓冲 pH、温度、底物浓度与波长设置见方法报告，未提供项记 null）下，"
                        f"{sum(1 for r in summary_rows if r['n_quantified_wells'] > 0)}/{len(sample_sids)} 个样品获得可定量的潜在酶活性结果（输出单位 {out_unit}，技术重复均值与孔间 SD 见汇总表）。"),
            "confidence": "moderate", "claim_type": "descriptive",
            "evidence_refs": ["enzyme_activity_summary_csv", "well_activity_results_csv", "calibration_report_json"],
            "limitations_zh": "潜在胞外酶活不等于土壤原位实际速率；依赖抑制剂背景代表性、η 与荧光无猝灭前提、标曲线性范围及干土质量换算；技术重复不自动等于独立生物学重复。",
        }]

        effects = [{
            "effect_id": f"enzyme_activity__{r['sample_id']}", "sample_id": r["sample_id"],
            "estimate": r["mean_activity"], "unit": out_unit, "n_technical_wells": r["n_quantified_wells"],
            "between_technical_wells_sd": r["sd_between_technical_wells"], "status": r["sample_status"],
        } for r in summary_rows]

        diagnostics = {
            "n_observations": int(sum(int(r["window_n_points"] or 0) for r in well_results if r["activity_value"] is not None)),
            "n_experimental_units": len(sample_sids),
            "assumptions": {"passed": assum_passed, "failed": assum_failed, "not_evaluable": assum_ne},
            "exclusions": exclusions,
            "method_facts": {
                "software_versions": versions,
                "formula_facts": method_report["formulas"],
                "counting_convention_zh": method_report["counting_convention_zh"],
                "exclusions": exclusions,
                "design_based_causal_allowed": False,
            },
            "design_based_causal_allowed": False,
            "candidate_claims": cand_claims,
            "effects": effects,
            "stress_tests": sens_records[:500],
            "postchecks": postchecks,
        }

        claim_summary_zh = (
            f"完成酶标仪荧光动力学土壤酶活分析（{p['enzyme_label']}/{p['fluorophore_label']}）："
            f"共 {len(sample_sids)} 个样品、{len(well_results)} 个样品孔，其中 {n_quantified_wells} 个样品孔获得酶活数值"
            f"（单位 {out_unit}，{sum(1 for r in summary_rows if r['n_quantified_wells'] > 0)} 个样品至少 1 孔可定量）；"
            f"选窗策略 {p['window_strategy']}，η={eta}（验证声明={bool(p['inhibition_efficiency_verified'])}），"
            f"敏感性一致性 {sens_consistency}。测定值为实验条件下的潜在酶活性。"
        )

        ctx.log_step("酶标仪荧光动力学酶活插件计算完成")
        return {
            "outputs": outputs,
            "metrics": metrics,
            "diagnostics": diagnostics,
            "postchecks": postchecks,
            "sensitivity_consistency": sens_consistency,
            "claim_summary_zh": claim_summary_zh,
        }


def w_info_ife_applied(all_series: Dict[str, Dict[str, Any]], well: str) -> bool:
    return bool(all_series.get(well, {}).get("ife_applied", False))


def _plot_kinetics_diagnostics(png_path: Path, well_results: List[Dict[str, Any]], all_series: Dict[str, Dict[str, Any]],
                               wm_by_well: Dict[str, Dict[str, Any]], get_bg_fn, p: Dict[str, Any], out_unit: str) -> None:
    quantified_first = sorted(well_results, key=lambda r: (0 if r["activity_value"] is not None else 1, r["sample_id"], r["well"]))
    panels = [r for r in quantified_first if all_series.get(r["well"], {}).get("available")][:int(p["max_plot_panels"])]
    n_p = len(panels)
    if n_p == 0:
        fig, ax = plt.subplots(figsize=(8, 3))
        ax.text(0.5, 0.5, "No plottable sample kinetic traces (missing traces or insufficient points)", ha="center", va="center", fontsize=11)
        ax.axis("off")
        fig.tight_layout()
        fig.savefig(png_path, dpi=100)
        plt.close(fig)
        return
    fig, axes = plt.subplots(n_p, 2, figsize=(13, max(3.0, 2.7 * n_p)), squeeze=False)
    for row_i, r in enumerate(panels):
        w = r["well"]
        ws = all_series[w]
        ax_main = axes[row_i][0]
        ax_sl = axes[row_i][1]
        ts = ws["t_s"]
        fc = ws["f_corr"]
        ax_main.plot(ts, fc, ".", color="black", ms=3, alpha=0.65, label=f"{w} F_corr(t)")
        srow = wm_by_well[w]
        bg_ws = get_bg_fn(srow)
        for bw in bg_ws[:4]:
            bs = all_series.get(bw, {})
            if bs.get("available"):
                ax_main.plot(bs["t_s"], bs["f_corr"], "-", color="steelblue", lw=1.0, alpha=0.5, label=f"Inhibitor {bw}")
        t_lo = r["window_t_start_min"]
        t_hi = r["window_t_end_min"]
        if t_lo is not None and t_hi is not None:
            ax_main.axvspan(t_lo, t_hi, color="orange", alpha=0.16, label="Selected window")
            m_w = (ts >= t_lo - 1e-12) & (ts <= t_hi + 1e-12)
            if int(np.sum(m_w)) >= 2 and r["slope_rfu_per_min"] is not None:
                tw_fit = ts[m_w]
                k_fit = float(r["slope_rfu_per_min"])
                y_mean_fit = float(np.mean(fc[m_w]))
                t_mean_fit = float(np.mean(tw_fit))
                y_hat = y_mean_fit + k_fit * (tw_fit - t_mean_fit)
                ax_main.plot(tw_fit, y_hat, "-", color="crimson", lw=2.0, label=f"Fit slope={k_fit:.4g} RFU/min")
        ax_main.set_title(f"{r['sample_id']} / {w}  activity={r['activity_value']} ({out_unit})\nstatus={r['status']}  source={r['window_selection_source']}", fontsize=9)
        ax_main.set_xlabel("t (min)")
        ax_main.set_ylabel(f"{p['fluorophore_label']} RFU" + (" (IFE corr)" if ws.get("ife_applied") else ""))
        ax_main.legend(fontsize=7, loc="best")

        t_dom = ws["t_dom"]
        w_pts = int(min(max(int(p["min_window_points"]), int(r["window_n_points"] or p["min_window_points"])), len(t_dom)))
        if len(t_dom) >= w_pts and w_pts >= 2:
            centers, slopes = [], []
            for i0 in range(0, len(t_dom) - w_pts + 1):
                tw_s = t_dom[i0:i0 + w_pts]
                yw_s = ws["y_dom"][i0:i0 + w_pts]
                u = tw_s - np.mean(tw_s)
                suu = float(np.sum(u * u))
                if suu <= 1e-24:
                    continue
                centers.append(0.5 * (tw_s[0] + tw_s[-1]))
                slopes.append(float(np.sum(u * (yw_s - np.mean(yw_s))) / suu))
            ax_sl.plot(centers, slopes, "-", color="darkgreen", lw=1.4, label=f"Rolling slope ({w_pts} pts)")
            if r["slope_rfu_per_min"] is not None:
                ax_sl.axhline(float(r["slope_rfu_per_min"]), color="crimson", ls="--", lw=1.2, label="Selected window slope")
            if t_lo is not None and t_hi is not None:
                ax_sl.axvspan(t_lo, t_hi, color="orange", alpha=0.16)
            ax_sl.legend(fontsize=7, loc="best")
        ax_sl.set_title(f"{w} sliding-window slope profile", fontsize=9)
        ax_sl.set_xlabel("window center time (min)")
        ax_sl.set_ylabel("slope (RFU/min)")
    fig.tight_layout()
    fig.savefig(png_path, dpi=100)
    plt.close(fig)


def _plot_calibrations(png_path: Path, cal_results: Dict[str, Dict[str, Any]], p: Dict[str, Any]) -> None:
    keys = sorted(cal_results.keys())[:12]
    if not keys:
        fig, ax = plt.subplots(figsize=(6, 3))
        ax.text(0.5, 0.5, "No calibration groups", ha="center", va="center")
        ax.axis("off")
        fig.tight_layout()
        fig.savefig(png_path, dpi=100)
        plt.close(fig)
        return
    ncols = 2 if len(keys) > 1 else 1
    nrows = int(math.ceil(len(keys) / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(11, max(3.5, 3.6 * nrows)), squeeze=False)
    for idx, gk in enumerate(keys):
        ax = axes[idx // ncols][idx % ncols]
        cr = cal_results[gk]
        up = cr.get("_plot_used") or []
        unused = cr.get("_plot_unused") or []
        if up:
            ax.scatter([x for x, _ in up], [y for _, y in up], color="tab:blue", s=26, label="calibration points used", zorder=3)
            a_c, b_c = cr.get("a_cal"), cr.get("b_cal")
            if a_c is not None and b_c is not None and cr.get("conc_min_used") is not None:
                xs = np.linspace(float(cr["conc_min_used"]), float(cr["conc_max_used"]), 50)
                ax.plot(xs, a_c + b_c * xs, color="tab:blue", lw=1.6, label=f"F={a_c:.3g}+{b_c:.3g}*C")
        if unused:
            ax.scatter([x for x, _ in unused], [y for _, y in unused], color="darkorange", marker="x", s=32,
                       label="excluded candidate points", zorder=3)
        ax.set_title(f"Calibration {gk} | {cr['status']} | R2={cr['r_squared']} | C in nmol/mL", fontsize=9)
        ax.set_xlabel(f"{p['fluorophore_label']} concentration (nmol/mL)")
        ax.set_ylabel(f"{p['fluorophore_label']} signal (RFU)")
        ax.legend(fontsize=7, loc="best")
    for j in range(len(keys), nrows * ncols):
        axes[j // ncols][j % ncols].axis("off")
    fig.tight_layout()
    fig.savefig(png_path, dpi=100)
    plt.close(fig)
