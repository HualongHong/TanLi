from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment, nnls

from ..common import read_table, sha256_file, write_csv_df, write_json
from ..plugin_base import BasePlugin, PluginContext, PluginError
from ._common_util import qm


def _read_jcamp_dx(path: Path) -> Tuple[np.ndarray, Dict[str, np.ndarray], Dict[str, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    meta: Dict[str, str] = {}
    data_lines: List[str] = []
    in_data = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("##"):
            in_data = False
            if "=" in line:
                k, v = line[2:].split("=", 1)
                meta[k.strip().upper()] = v.strip()
            continue
        if not line or line.startswith("$$"):
            continue
        data_lines.append(line)
    xs: List[float] = []
    ys: List[float] = []
    for line in data_lines:
        pairs = re.findall(r"\(?\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\)?", line)
        if pairs:
            for x_s, y_s in pairs:
                xs.append(float(x_s)); ys.append(float(y_s))
        else:
            parts = line.split()
            if len(parts) >= 2:
                try:
                    xs.append(float(parts[0])); ys.append(float(parts[1]))
                except ValueError:
                    continue
    if len(xs) < 5:
        raise PluginError("JCAMP_DX_PARSE_FAILED", f"JCAMP-DX file {path.name} yielded <5 (x,y) points")
    order = np.argsort(np.array(xs))
    x_arr = np.array(xs, dtype=float)[order]
    y_arr = np.array(ys, dtype=float)[order]
    title = meta.get("TITLE", path.stem) or path.stem
    return x_arr, {str(title): y_arr}, meta


def _load_spectrum_table(path_s: str) -> Tuple[np.ndarray, Dict[str, np.ndarray], Dict[str, Any]]:
    p = Path(path_s)
    head = p.read_text(encoding="utf-8", errors="ignore")[:400] if p.suffix.lower() not in (".xlsx", ".parquet") else ""
    if "JCAMP" in head.upper() or p.suffix.lower() in (".jdx", ".dx"):
        wl, cols, meta = _read_jcamp_dx(p)
        return wl, cols, {"format": "jcamp_dx", "jcamp_meta": meta}

    df = read_table(p)
    if df.shape[1] < 2:
        raise PluginError("SPECTRUM_TABLE_TOO_FEW_COLUMNS", f"spectrum table needs wavelength + >=1 sample columns, got {list(df.columns)}")
    cols_l = [str(c) for c in df.columns]
    wl_col = "wavelength_nm" if "wavelength_nm" in cols_l else ("wavelength" if "wavelength" in cols_l else cols_l[0])

    long_sample_col = next((c for c in ("sample_id", "sample-id", "sample", "file_id") if c in cols_l and c != wl_col), None)
    long_val_col = next((c for c in ("absorbance", "abs", "transmittance", "percent_transmittance", "value", "intensity") if c in cols_l and c != wl_col), None)
    if long_sample_col and long_val_col:
        wide = df.pivot_table(index=wl_col, columns=long_sample_col, values=long_val_col, aggfunc="mean")
        wl = pd.to_numeric(wide.index, errors="raise").to_numpy(dtype=float)
        out_cols = {str(c): pd.to_numeric(wide[c], errors="coerce").to_numpy(dtype=float) for c in wide.columns}
        order = np.argsort(wl)
        wl_s = wl[order]
        out_cols = {k: v[order] for k, v in out_cols.items()}
        return wl_s, out_cols, {"format": "tabular_long", "wavelength_column": str(wl_col)}

    wl = pd.to_numeric(df[wl_col], errors="coerce").to_numpy(dtype=float)
    if not np.all(np.isfinite(wl)):
        raise PluginError("WAVELENGTH_NONFINITE", "wavelength column contains non-numeric/NaN values")
    order = np.argsort(wl)
    wl_s = wl[order]
    if np.any(np.diff(wl_s) <= 0):
        raise PluginError("WAVELENGTH_NOT_STRICTLY_INCREASING", "wavelength axis must be unique (duplicates present)")
    out_cols = {}
    for c in cols_l:
        if c == wl_col:
            continue
        if c in ("sample_type", "replicate", "unit", "notes", "comment"):
            continue
        vals = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float)[order]
        if np.all(np.isnan(vals)):
            continue
        out_cols[str(c)] = vals
    if not out_cols:
        raise PluginError("SPECTRUM_TABLE_NO_SAMPLE_COLUMNS", "no numeric sample spectrum columns found")
    return wl_s, out_cols, {"format": "tabular_wide", "wavelength_column": str(wl_col)}


def _to_absorbance(y: np.ndarray, value_scale: str) -> np.ndarray:
    if value_scale == "percent_transmittance":
        if np.any(np.isfinite(y) & (y <= 0)):
            raise PluginError("TRANSMITTANCE_NONPOSITIVE", "percent transmittance contains values <= 0; cannot compute decadic absorbance -log10(T/100)")
        return -np.log10(np.asarray(y, dtype=float) / 100.0)
    if value_scale == "absorbance":
        return np.asarray(y, dtype=float)
    raise PluginError("UNSUPPORTED_PARAMETER", f"value_scale must be absorbance or percent_transmittance, got {value_scale!r}")


def _interp_in_range(x_src: np.ndarray, y_src: np.ndarray, x_target: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    lo, hi = float(np.min(x_src)), float(np.max(x_src))
    in_r = (x_target >= lo - 1e-9) & (x_target <= hi + 1e-9)
    out = np.full(len(x_target), np.nan, dtype=float)
    if np.any(in_r):
        out[in_r] = np.interp(x_target[in_r], x_src, y_src)
    return out, in_r


def _log_slope(wl: np.ndarray, a_norm: np.ndarray, lo_nm: float, hi_nm: float) -> Dict[str, Any]:
    m = (wl >= lo_nm) & (wl <= hi_nm)
    n = int(np.sum(m))
    if n < 3:
        return {"status": "NOT_EVALUABLE", "reason_code": "FEWER_THAN_3_POINTS_IN_SLOPE_WINDOW", "window_nm": [lo_nm, hi_nm], "n_points": n}
    x = wl[m]
    y = a_norm[m]
    if np.any(~np.isfinite(y)) or np.any(y <= 0):
        return {"status": "NOT_EVALUABLE", "reason_code": "NONPOSITIVE_OR_NONFINITE_ABSORBANCE_IN_SLOPE_WINDOW", "window_nm": [lo_nm, hi_nm], "n_points": n}
    lny = np.log(y)
    slope_b, intercept = np.polyfit(x, lny, 1)
    s_nm = -float(slope_b)
    pred = slope_b * x + intercept
    ss_res = float(np.sum((lny - pred) ** 2))
    ss_tot = float(np.sum((lny - np.mean(lny)) ** 2))
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 0 else 1.0
    return {
        "status": "OK", "window_nm": [lo_nm, hi_nm], "n_points": n,
        "s_nm_inverse": s_nm, "s_um_inverse": s_nm * 1000.0, "r_squared": r2,
        "convention": "ln(A_decadic_norm) = intercept - S * wavelength_nm (exponential decay S > 0); reported in nm^-1 and um^-1 (= nm^-1 * 1000)",
    }


class UvVisQcIndexPlugin(BasePlugin):
    plugin_id = "spectra.uvvis.qc_index"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        blocks = []
        pc = ctx.params.get("path_cm", 1.0)
        if pc is None or float(pc) <= 0:
            blocks.append({"code": "INVALID_PATH_LENGTH", "message_zh": "path_cm 光程必须 > 0 cm"})
        dfac = ctx.params.get("dilution_factor", 1.0)
        if dfac is None or float(dfac) <= 0:
            blocks.append({"code": "INVALID_DILUTION_FACTOR", "message_zh": "dilution_factor 稀释倍数必须 > 0"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        path_cm = float(p.get("path_cm", 1.0))
        dil_fac = float(p.get("dilution_factor", 1.0))
        if path_cm <= 0:
            raise PluginError("INVALID_PATH_LENGTH", "path_cm must be > 0")
        if dil_fac <= 0:
            raise PluginError("INVALID_DILUTION_FACTOR", "dilution_factor must be > 0")

        value_scale = p.get("value_scale", "absorbance")
        wl, raw_cols, fmt_info = _load_spectrum_table(ctx.inputs["spectrum_table"])
        ctx.log_step(f"读取 UV-Vis 光谱 {len(raw_cols)} 条（{fmt_info['format']}，波长 {wl[0]:.2f}–{wl[-1]:.2f} nm，value_scale={value_scale}）")

        a_cols: Dict[str, np.ndarray] = {}
        for sid, arr in raw_cols.items():
            a_cols[sid] = _to_absorbance(arr, value_scale)

        blank_abs: Optional[np.ndarray] = None
        if ctx.inputs.get("blank_spectrum") and Path(ctx.inputs["blank_spectrum"]).is_file():
            bwl, bcols, _ = _load_spectrum_table(ctx.inputs["blank_spectrum"])
            first_b = next(iter(bcols.values()))
            b_a = _to_absorbance(first_b, value_scale)
            b_on_grid, in_b_range = _interp_in_range(bwl, b_a, wl)
            if not np.all(in_b_range):
                raise PluginError("BLANK_WAVELENGTH_RANGE_MISMATCH",
                                  "空白光谱波长范围未覆盖样品光谱全波段；拒绝边界外推空白")
            blank_abs = b_on_grid
            ctx.log_step("在吸光度域扣除空白（A_corr = A_sample - A_blank），非 %T 域相减")

        doc_by_sample: Dict[str, Optional[float]] = {}
        doc_source = "missing"
        doc_col = str(p.get("doc_column", "doc_mg_l"))
        sid_col_param = str(p.get("sample_id_column", "sample_id"))
        if p.get("doc_mg_l") is not None:
            dval = float(p["doc_mg_l"])
            if dval <= 0:
                raise PluginError("INVALID_DOC_VALUE", "doc_mg_l 必须 > 0 mg/L")
            for sid in a_cols:
                doc_by_sample[sid] = dval
            doc_source = "scalar_param_doc_mg_l"
        elif ctx.inputs.get("metadata") and Path(ctx.inputs["metadata"]).is_file():
            mdf = read_table(ctx.inputs["metadata"])
            mcols = [str(c) for c in mdf.columns]
            m_id_col = sid_col_param if sid_col_param in mcols else next((c for c in ("sample_id", "sample-id", "sample") if c in mcols), mcols[0])
            if doc_col in mcols:
                for _, row in mdf.iterrows():
                    v = row[doc_col]
                    try:
                        fv = float(v)
                        doc_by_sample[str(row[m_id_col]).strip()] = fv if (math.isfinite(fv) and fv > 0) else None
                    except (TypeError, ValueError):
                        doc_by_sample[str(row[m_id_col]).strip()] = None
                doc_source = f"metadata_column:{doc_col}"
        elif doc_col in []:
            pass
        if doc_source == "missing":
            # Also allow doc column embedded in spectrum table? Not present by default; remain honest NOT_EVALUABLE.
            pass

        a254_mode = p.get("a254_mode", "exact_or_fail")
        exact_hit = bool(np.any(np.abs(wl - 254.0) <= 1e-9))

        rows: List[Dict[str, Any]] = []
        metrics: List[Dict[str, Any]] = []
        postchecks: List[Dict[str, Any]] = []
        max_abs_overall = 0.0
        any_interpolated = False
        n_suva_ok = 0

        for sid, a_raw in a_cols.items():
            a_corr = a_raw - blank_abs if blank_abs is not None else a_raw.copy()
            a_norm = (a_corr / path_cm) * dil_fac
            finite_vals = a_norm[np.isfinite(a_norm)]
            max_a_sample = float(np.max(finite_vals)) if len(finite_vals) else float("nan")
            if math.isfinite(max_a_sample):
                max_abs_overall = max(max_abs_overall, max_a_sample)

            if exact_hit:
                a254_val = float(a_norm[int(np.argmin(np.abs(wl - 254.0)))])
                a254_interp = False
            elif a254_mode == "linear_interp_with_flag":
                a254_arr, in_r = _interp_in_range(wl, a_norm, np.array([254.0]))
                if not bool(in_r[0]):
                    raise PluginError("WAVELENGTH_254_OUTSIDE_RANGE", f"254 nm 超出光谱范围 [{wl[0]}, {wl[-1]}]，禁止外推")
                a254_val = float(a254_arr[0])
                a254_interp = True
                any_interpolated = True
            else:
                raise PluginError("WAVELENGTH_254_MISSING_EXACT_MODE",
                                  f"未测得精确 254 nm（a254_mode=exact_or_fail）；可选 linear_interp_with_flag 插值并显式标记")

            a280_arr, _ = _interp_in_range(wl, a_norm, np.array([280.0]))
            a280_val = float(a280_arr[0]) if np.isfinite(a280_arr[0]) else None
            ratio_250_365 = None
            for nm_num, nm_den in ((250.0, 365.0),):
                v1, ok1 = _interp_in_range(wl, a_norm, np.array([nm_num]))
                v2, ok2 = _interp_in_range(wl, a_norm, np.array([nm_den]))
                if ok1[0] and ok2[0] and v2[0] != 0 and np.isfinite(v1[0]) and np.isfinite(v2[0]):
                    ratio_250_365 = float(v1[0] / v2[0])

            s1 = _log_slope(wl, a_norm, 275.0, 295.0) if p.get("compute_slope_ratio", True) else {"status": "NOT_EVALUABLE", "reason_code": "SLOPE_COMPUTATION_DISABLED"}
            s2 = _log_slope(wl, a_norm, 350.0, 400.0) if p.get("compute_slope_ratio", True) else {"status": "NOT_EVALUABLE", "reason_code": "SLOPE_COMPUTATION_DISABLED"}
            sr_val = None
            sr_status = "NOT_EVALUABLE"
            if s1.get("status") == "OK" and s2.get("status") == "OK" and abs(s2["s_nm_inverse"]) > 1e-15:
                sr_val = float(s1["s_nm_inverse"] / s2["s_nm_inverse"])
                sr_status = "OK"

            doc_v = doc_by_sample.get(str(sid))
            suva = (100.0 * a254_val / doc_v) if (doc_v is not None and math.isfinite(doc_v) and doc_v > 0) else None
            if suva is not None:
                n_suva_ok += 1
                metrics.append(qm(f"suva254__{sid}", f"SUVA254 {sid}", suva, "L m^-1 mg^-1",
                                  "PASS" if 1.0 <= suva <= 5.0 else "WARN", "heuristic", "sample", ctx,
                                  source_citation="UV-Vis 常用 SUVA 参考区间 1–5 L/(m·mg) 仅作启发提示，非通用水质合格限", details={"sample_id": str(sid), "a254_1cm_equiv": a254_val, "doc_mg_l": doc_v}))
            else:
                metrics.append(qm(f"suva254__{sid}", f"SUVA254 {sid}", None, "L m^-1 mg^-1",
                                  "NOT_EVALUABLE", "not_applicable", "sample", ctx,
                                  reason_code="DOC_MISSING_OR_NONPOSITIVE", details={"sample_id": str(sid)}))

            ratio_params_rows = []
            for item in (p.get("wavelength_ratios") or []):
                if not isinstance(item, dict):
                    continue
                nm_n = item.get("numerator_nm", item.get("w1_nm", item.get("numerator")))
                nm_d = item.get("denominator_nm", item.get("w2_nm", item.get("denominator")))
                if nm_n is None or nm_d is None:
                    continue
                vn, okn = _interp_in_range(wl, a_norm, np.array([float(nm_n)]))
                vd, okd = _interp_in_range(wl, a_norm, np.array([float(nm_d)]))
                rv = float(vn[0] / vd[0]) if (okn[0] and okd[0] and vd[0] != 0) else None
                ratio_params_rows.append({
                    "name": str(item.get("name", f"A{nm_n}_A{nm_d}")), "numerator_nm": float(nm_n), "denominator_nm": float(nm_d),
                    "value": rv, "interpolated": (not (np.any(np.abs(wl - float(nm_n)) <= 1e-9) and np.any(np.abs(wl - float(nm_d)) <= 1e-9))) if rv is not None else None,
                })

            rows.append({
                "sample_id": str(sid), "n_wavelengths": int(len(wl)), "wavelength_min_nm": float(wl[0]), "wavelength_max_nm": float(wl[-1]),
                "path_cm": path_cm, "dilution_factor": dil_fac, "blank_subtracted": blank_abs is not None,
                "value_scale_input": value_scale,
                "a254_decadic_1cm_equiv": a254_val, "a254_interpolated": a254_interp, "a254_mode": a254_mode,
                "a280_decadic_1cm_equiv": a280_val, "a250_a365_ratio": ratio_250_365,
                "s275_295_per_nm": s1.get("s_nm_inverse"), "s275_295_r2": s1.get("r_squared"), "s275_295_status": s1.get("status"),
                "s350_400_per_nm": s2.get("s_nm_inverse"), "s350_400_r2": s2.get("r_squared"), "s350_400_status": s2.get("status"),
                "sr_slope_ratio": sr_val, "sr_status": sr_status,
                "doc_mg_l": doc_v, "suva254_l_per_m_per_mg": suva, "suva_formula": "SUVA254 = 100 * (A254_corr / path_cm * dilution_factor) / DOC_mg_L",
                "suva_status": "OK" if suva is not None else "NOT_EVALUABLE",
                "max_decadic_absorbance": max_a_sample,
                "custom_wavelength_ratios": ratio_params_rows,
            })

        if any_interpolated:
            postchecks.append({"code": "a254_linear_interpolation_flagged", "status": "WARN",
                               "message_zh": "部分样品 254 nm 吸光度来自线性插值（已在输出 a254_interpolated 列逐样品标记，未外推）"})
        else:
            postchecks.append({"code": "a254_exact_wavelength", "status": "PASS", "message_zh": "254 nm 为原始波长点精确取值（非插值）"})

        suva_all_na = all(r["suva254_l_per_m_per_mg"] is None for r in rows)
        postchecks.append({"code": "suva_doc_availability_honesty", "status": "NOT_EVALUABLE" if suva_all_na else "PASS",
                           "message_zh": "DOC 全部缺失，SUVA 如实报 NOT_EVALUABLE（未用假默认值计算）" if suva_all_na else f"{n_suva_ok}/{len(rows)} 样品具备有效 DOC 并计算 SUVA254"})

        high_abs_flag = bool(max_abs_overall > 2.0)
        postchecks.append({"code": "high_absorbance_linear_range_heuristic", "status": "WARN" if high_abs_flag else "PASS",
                           "message_zh": (f"光程归一后最大吸光度 {max_abs_overall:.3f} 超过 2.0 启发阈值，可能存在杂散光/非线性偏差（建议稀释复测，threshold_source=heuristic）" if high_abs_flag else f"最大吸光度 {max_abs_overall:.3f} 未超 2.0 启发阈值")})
        metrics.append(qm("uvvis_max_absorbance_heuristic", "最大吸光度（启发线性范围检查）", max_abs_overall, "absorbance_unit",
                          "WARN" if high_abs_flag else "PASS", "heuristic", "dataset", ctx,
                          reason_code="HIGH_ABSORBANCE_DILUTION_RECOMMENDED" if high_abs_flag else None))

        min_corr = min(float(np.min((a_cols[sid] - blank_abs if blank_abs is not None else a_cols[sid]))) for sid in a_cols)
        postchecks.append({"code": "negative_absorbance_after_blank_check", "status": "WARN" if min_corr < -0.05 else "PASS",
                           "message_zh": f"空白扣除后最小吸光度 {min_corr:.4f}（<-0.05 提示空白基线或噪声异常）"})

        out_df = pd.DataFrame(rows)
        csv_p = write_csv_df(out_df, ctx.work_dir / "uvvis_indices.csv")
        summary = {
            "preset_id": self.plugin_id, "format_info": fmt_info,
            "n_spectra": len(rows), "path_cm": path_cm, "dilution_factor": dil_fac,
            "value_scale_input": value_scale, "conversion_formula": "decadic A = -log10(T_percent / 100)" if value_scale == "percent_transmittance" else "input treated as decadic absorbance",
            "blank_subtracted": blank_abs is not None, "blank_domain": "absorbance (A_sample - A_blank)" if blank_abs is not None else None,
            "a254_mode": a254_mode, "exact_254_nm_present": exact_hit,
            "doc_source": doc_source, "n_suva_evaluable": n_suva_ok, "n_suva_not_evaluable": len(rows) - n_suva_ok,
            "slope_formula_note": "S = -OLS_slope(ln(A_norm), wavelength_nm); SR = S275-295 / S350-400 (Helms et al. 2008 定义)",
            "rows": rows,
            "input_sha256": sha256_file(ctx.inputs["spectrum_table"]),
        }
        js_p = write_json(summary, ctx.work_dir / "uvvis_qc.json")
        ctx.log_step(f"UV-Vis 指数计算完成：{len(rows)} 条光谱，SUVA 可评估 {n_suva_ok} 条")

        return {
            "outputs": [{"name": "uvvis_indices_csv", "path": str(csv_p)}, {"name": "uvvis_qc_json", "path": str(js_p)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": len(rows), "n_experimental_units": len(rows),
                "assumptions": {"passed": ["光程 >0 且百分透过率域先转吸光度再扣空白", "禁止 254 nm 范围外插值外推"], "failed": [],
                                "not_evaluable": ["DOC 缺失样品的 SUVA254"] if suva_all_na or n_suva_ok < len(rows) else []},
                "exclusions": {}, "method_facts": {"formula_facts": {"suva": "100 * A254_path_normalized_1cm * dilution_factor / DOC_mg_L", "sr": "S275_295 / S350_400"}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成 {len(rows)} 条 UV-Vis 光谱质控与指数计算（SUVA 可评估 {n_suva_ok}，NOT_EVALUABLE {len(rows) - n_suva_ok}，254 nm 插值={any_interpolated}）。",
        }


def _build_scatter_mask(X_raw: np.ndarray, ex_nm: np.ndarray, em_nm: np.ndarray, hw_ex: float, hw_em: float) -> np.ndarray:
    fin = np.isfinite(X_raw)
    m1 = np.abs(em_nm[None, :] - ex_nm[:, None]) <= hw_ex
    m2 = np.abs(em_nm[None, :] - 2.0 * ex_nm[:, None]) <= hw_em
    obs_mask = fin & (~m1[None, :, :]) & (~m2[None, :, :])
    return obs_mask.astype(np.float64)


def _normalize_factors(A: np.ndarray, B: np.ndarray, C: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    A = A.copy(); B = B.copy(); C = C.copy()
    R = B.shape[1]
    for r in range(R):
        bn = float(np.linalg.norm(B[:, r]))
        if bn > 0:
            B[:, r] = B[:, r] / bn
            A[:, r] = A[:, r] * bn
        pk = float(np.max(B[:, r][:, None] * C[:, r][None, :]))
        if pk > 0:
            C[:, r] = C[:, r] / pk
            A[:, r] = A[:, r] * pk
    return A, B, C


def _weighted_cp_als(X_clean: np.ndarray, W: np.ndarray, n_comp: int, maxit: int, ctol: float,
                     n_starts: int, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, Any]]:
    I, J, K = X_clean.shape
    best = None
    best_res = float("inf")
    mask_flat_0 = [W[i].ravel() > 0 for i in range(I)]
    mask_flat_1 = [W[:, j, :].ravel() > 0 for j in range(J)]
    mask_flat_2 = [W[:, :, k].ravel() > 0 for k in range(K)]
    Xf_0 = [X_clean[i].ravel() for i in range(I)]
    Xf_1 = [X_clean[:, j, :].ravel() for j in range(J)]
    Xf_2 = [X_clean[:, :, k].ravel() for k in range(K)]

    for start in range(n_starts):
        A = rng.uniform(0.2, 1.2, size=(I, n_comp))
        B = rng.uniform(0.2, 1.2, size=(J, n_comp))
        C = rng.uniform(0.2, 1.2, size=(K, n_comp))
        prev_res = None
        converged = False
        n_iters = 0
        for it in range(1, maxit + 1):
            M_kr = (B[:, None, :] * C[None, :, :]).reshape(J * K, n_comp)
            for i in range(I):
                mk = mask_flat_0[i]
                if np.sum(mk) > 0:
                    a_sol, _ = nnls(M_kr[mk], Xf_0[i][mk], maxiter=5 * n_comp)
                    A[i, :] = a_sol

            M_ac = (A[:, None, :] * C[None, :, :]).reshape(I * K, n_comp)
            for j in range(J):
                mk = mask_flat_1[j]
                if np.sum(mk) > 0:
                    b_sol, _ = nnls(M_ac[mk], Xf_1[j][mk], maxiter=5 * n_comp)
                    B[j, :] = b_sol

            M_ab = (A[:, None, :] * B[None, :, :]).reshape(I * J, n_comp)
            for k in range(K):
                mk = mask_flat_2[k]
                if np.sum(mk) > 0:
                    c_sol, _ = nnls(M_ab[mk], Xf_2[k][mk], maxiter=5 * n_comp)
                    C[k, :] = c_sol

            A, B, C = _normalize_factors(A, B, C)
            X_hat = np.einsum("ir,jr,kr->ijk", A, B, C)
            num = float(np.sum(W * (X_clean - X_hat) ** 2))
            den = max(float(np.sum(W * X_clean ** 2)), 1e-30)
            rel_res = math.sqrt(num / den)
            n_iters = it
            if prev_res is not None and abs(prev_res - rel_res) < ctol:
                converged = True
                prev_res = rel_res
                break
            prev_res = rel_res
        if prev_res is None:
            prev_res = float("inf")
        if prev_res < best_res:
            best_res = prev_res
            best = (A.copy(), B.copy(), C.copy(), {"converged": converged, "n_iterations": n_iters, "relative_weighted_residual": prev_res, "best_start_index": start})
    assert best is not None
    return best[0], best[1], best[2], best[3]


def _tcc_matrix(M1: np.ndarray, M2: np.ndarray) -> np.ndarray:
    R1 = M1.shape[1]; R2 = M2.shape[1]
    out = np.zeros((R1, R2), dtype=float)
    for i in range(R1):
        for j in range(R2):
            a = M1[:, i]; b = M2[:, j]
            den = float(np.linalg.norm(a) * np.linalg.norm(b))
            out[i, j] = float(np.dot(a, b) / den) if den > 0 else 0.0
    return out


def _core_consistency_pct(T: np.ndarray, A: np.ndarray, B: np.ndarray, C: np.ndarray) -> float:
    R = A.shape[1]
    pA = np.linalg.pinv(A); pB = np.linalg.pinv(B); pC = np.linalg.pinv(C)
    t1 = np.tensordot(pA, T, axes=(1, 0))  # (R, J, K)
    t2 = np.tensordot(pB, t1, axes=(1, 1)).transpose(1, 0, 2)  # (r_a, r_b, k)
    g_core = np.tensordot(pC, t2, axes=(1, 2)).transpose(1, 2, 0)  # (r_a, r_b, r_c)
    eye = np.zeros((R, R, R), dtype=float)
    eye[np.arange(R), np.arange(R), np.arange(R)] = 1.0
    return float(100.0 * (1.0 - np.sum((g_core - eye) ** 2) / max(R, 1)))


class EemParafacPlugin(BasePlugin):
    plugin_id = "spectra.eem.parafac"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        p = ctx.params
        blocks: List[Dict[str, Any]] = []
        mode = p.get("mode", "fit")
        if mode == "fit":
            if p.get("ife_scale", True) and not p.get("skip_ife", False):
                has_abs_file = bool(ctx.inputs.get("absorbance") and Path(ctx.inputs["absorbance"]).is_file())
                has_abs_scalar = p.get("absorbance_scalar") is not None
                if not (has_abs_file or has_abs_scalar):
                    blocks.append({"code": "ABSORBANCE_REQUIRED_FOR_IFE",
                                   "message_zh": "ife_scale=True（默认）需要吸光度输入或 absorbance_scalar 做内滤校正；若明确不做 IFE 须显式 skip_ife=true 并经 G2 审批"})
            if p.get("raman_normalize") and (p.get("raman_area") is None or float(p.get("raman_area", 0)) <= 0):
                blocks.append({"code": "RAMAN_AREA_REQUIRED_POSITIVE", "message_zh": "raman_normalize=True 时必须提供正的 raman_area（拉曼积分面积）"})
        elif mode == "project":
            has_m = bool(ctx.inputs.get("model_coefficients") and Path(ctx.inputs["model_coefficients"]).is_file()) or bool(p.get("model_json_path"))
            if not has_m:
                blocks.append({"code": "MODEL_COEFFICIENTS_REQUIRED_FOR_PROJECT", "message_zh": "mode=project 需要 model_coefficients 输入或 model_json_path 参数"})
        return blocks

    def _load_absorbance_spectrum(self, ctx: PluginContext, n_samples: int, ex_nm: np.ndarray, em_nm: np.ndarray) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any], List[float], List[float]]:
        p = ctx.params
        path_s = ctx.inputs.get("absorbance")
        ex_arr = np.zeros((n_samples, len(ex_nm)), dtype=float)
        em_arr = np.zeros((n_samples, len(em_nm)), dtype=float)
        info: Dict[str, Any] = {}
        if path_s and Path(path_s).is_file():
            pa = Path(path_s)
            if pa.suffix.lower() == ".npz":
                z = np.load(str(pa), allow_pickle=False)
                key = "A" if "A" in z.files else "absorbance"
                arr = np.asarray(z[key], dtype=float)
                wl_src = np.asarray(z["wavelength_nm"], dtype=float) if "wavelength_nm" in z.files else ex_nm
                if arr.ndim == 1:
                    arr = np.tile(arr[None, :], (n_samples, 1))
                if arr.shape[0] != n_samples and arr.shape[1] == n_samples:
                    arr = arr.T
                if arr.shape[0] != n_samples:
                    raise PluginError("ABSORBANCE_NPZ_SHAPE_MISMATCH", f"absorbance array first dim {arr.shape} != n_samples {n_samples}")
                order = np.argsort(wl_src)
                wl_s = wl_src[order]
                for i in range(n_samples):
                    ex_arr[i] = np.interp(ex_nm, wl_s, arr[i, order])
                    em_arr[i] = np.interp(em_nm, wl_s, arr[i, order])
                info = {"source": "npz_absorbance", "shape": list(arr.shape), "wavelength_range_nm": [float(wl_s[0]), float(wl_s[-1])]}
                return ex_arr, em_arr, info, [float(v) for v in wl_s], [float(v) for v in np.mean(arr[:, order], axis=0)]
            adf = read_table(pa)
            acol = str(p.get("absorbance_ex_nm_col", "ex_nm"))
            wcol = acol if acol in adf.columns else next((c for c in ("wavelength_nm", "wavelength", "nm") if c in adf.columns), adf.columns[0])
            wl_ser = pd.to_numeric(adf[wcol], errors="raise").to_numpy(dtype=float)
            other_cols = [c for c in adf.columns if c != wcol]
            # Only keep numeric absorbance columns (skip sample_id label columns)
            num_cols = []
            for c in other_cols:
                v = pd.to_numeric(adf[c], errors="coerce").to_numpy(dtype=float)
                if np.isfinite(v).sum() >= max(3, int(0.8 * len(v))):
                    num_cols.append((c, v))
            if not num_cols:
                raise PluginError("ABSORBANCE_CSV_NO_NUMERIC_COLUMNS", "absorbance CSV has no numeric absorbance column")
            order = np.argsort(wl_ser)
            wl_sorted = wl_ser[order]
            if len(num_cols) == 1:
                curves = [num_cols[0][1][order]] * n_samples
                col_names = [str(num_cols[0][0])] * n_samples
            elif len(num_cols) == n_samples:
                curves = [v[order] for _, v in num_cols]
                col_names = [str(c) for c, _ in num_cols]
            else:
                raise PluginError("ABSORBANCE_COLUMN_COUNT_MISMATCH",
                                  f"absorbance CSV numeric columns ({len(num_cols)}) neither 1 (shared curve) nor n_samples ({n_samples}); got {col_names if False else [str(c) for c,_ in num_cols][:10]}")
            for i in range(n_samples):
                cv = curves[i]
                if ex_nm.min() < wl_sorted.min() - 1e-6 or ex_nm.max() > wl_sorted.max() + 1e-6 or em_nm.max() > wl_sorted.max() + 1e-6:
                    raise PluginError("ABSORBANCE_WAVELENGTH_RANGE_TOO_NARROW",
                                      f"absorbance 波长范围 [{wl_sorted.min()},{wl_sorted.max()}] 未覆盖 Ex/Em 网格 [{ex_nm.min()},{em_nm.max()}]，禁止外推")
                ex_arr[i] = np.interp(ex_nm, wl_sorted, cv)
                em_arr[i] = np.interp(em_nm, wl_sorted, cv)
            info = {"source": "csv_absorbance", "absorbance_columns_used": col_names[:20], "wavelength_range_nm": [float(wl_sorted.min()), float(wl_sorted.max())]}
            mean_cv = np.mean(np.column_stack(curves), axis=1)
            return ex_arr, em_arr, info, [float(v) for v in wl_sorted], [float(v) for v in mean_cv]
        if p.get("absorbance_scalar") is not None:
            s = float(p["absorbance_scalar"])
            if s < 0:
                raise PluginError("ABSORBANCE_NEGATIVE", "absorbance_scalar must be >= 0")
            ex_arr[:] = s
            em_arr[:] = s
            return ex_arr, em_arr, {"source": "scalar_absorbance_param", "value": s}, [float(v) for v in sorted(set(list(ex_nm) + list(em_nm)))], [s] * len(set(list(ex_nm) + list(em_nm)))
        raise PluginError("ABSORBANCE_REQUIRED_FOR_IFE", "missing absorbance input and absorbance_scalar")

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        mode = p.get("mode", "fit")
        z = np.load(ctx.inputs["eem_tensor"], allow_pickle=False)
        if "X" not in z.files or "ex_nm" not in z.files or "em_nm" not in z.files:
            raise PluginError("EEM_NPZ_KEYS_MISSING", "eem_tensor .npz must contain X (I,J,K), ex_nm, em_nm arrays")
        X_raw = np.asarray(z["X"], dtype=float)
        ex_nm = np.asarray(z["ex_nm"], dtype=float)
        em_nm = np.asarray(z["em_nm"], dtype=float)
        if X_raw.ndim != 3 or X_raw.shape[1] != len(ex_nm) or X_raw.shape[2] != len(em_nm):
            raise PluginError("EEM_TENSOR_SHAPE_MISMATCH",
                              f"X shape {X_raw.shape} incompatible with ex_nm ({len(ex_nm)}) / em_nm ({len(em_nm)})")

        seed = int(p.get("random_seed", 42))
        rng = np.random.default_rng(seed)

        if mode == "project":
            m_in = ctx.inputs.get("model_coefficients") or p.get("model_json_path")
            mpath = Path(m_in)
            if not mpath.is_file():
                raise PluginError("MODEL_COEFFICIENTS_FILE_MISSING", f"model file missing: {m_in}")
            mdl = json.loads(mpath.read_text(encoding="utf-8"))
            B_fr = np.asarray(mdl["B"], dtype=float)
            C_fr = np.asarray(mdl["C"], dtype=float)
            ex_ref = np.asarray(mdl["ex_nm"], dtype=float)
            em_ref = np.asarray(mdl["em_nm"], dtype=float)
            if not (np.allclose(ex_nm, ex_ref, atol=1e-6) and np.allclose(em_nm, em_ref, atol=1e-6)):
                raise PluginError("PROJECT_GRID_MISMATCH", "project 新样本 Ex/Em 网格与冻结模型网格不一致（禁止隐式重排或错位投影）")
            prep = mdl["preprocessing"]
            component_ids = list(mdl["component_ids"])
            R = len(component_ids)
            I = X_raw.shape[0]

            X = X_raw.copy()
            W = _build_scatter_mask(X_raw, ex_nm, em_nm, float(prep["scatter_ex_halfwidth_nm"]), float(prep["scatter_em_halfwidth_nm"]))
            if prep.get("blank_subtract"):
                X = X - float(prep.get("blank_mean_value", 0.0))
            if prep.get("raman_normalize"):
                X = X / float(prep["raman_area"])
            if prep.get("ife_scale_applied_in_fit") and not prep.get("skip_ife", False):
                abs_spec_mean = prep["frozen_mean_absorbance_spectrum"]
                wl_abs = np.asarray(abs_spec_mean["wavelength_nm"], dtype=float)
                a_abs = np.asarray(abs_spec_mean["absorbance"], dtype=float)
                if ex_nm.min() < wl_abs.min() - 1e-6 or ex_nm.max() > wl_abs.max() + 1e-6 or em_nm.min() < wl_abs.min() - 1e-6 or em_nm.max() > wl_abs.max() + 1e-6:
                    raise PluginError("ABSORBANCE_RANGE_INSUFFICIENT_IN_PROJECT", "冻结吸光度曲线波长范围未覆盖新样本 Ex/Em 网格，禁止外推")
                aex = np.interp(ex_nm, wl_abs, a_abs)
                aem = np.interp(em_nm, wl_abs, a_abs)
                corr = (10.0 ** ((aex[:, None] + aem[None, :]) / 2.0))[None, :, :]
                X = X * corr
            # Never trust non-finite values at W=0
            X_clean = np.where(W > 0, X, 0.0)
            if np.any(~np.isfinite(X_clean[W > 0])):
                raise PluginError("PROJECT_NONFINITE_AT_OBSERVED_POSITIONS", "project 输入在观测位置 W=1 处存在非有限值")

            # Khatri-Rao design for B,C frozen: for sample i, rows (j,k) -> B[j,r]*C[k,r]
            M_bc = (B_fr[:, None, :] * C_fr[None, :, :]).reshape(len(ex_nm) * len(em_nm), R)
            scores = np.zeros((I, R), dtype=float)
            for i in range(I):
                mk = W[i].ravel() > 0
                sol, _ = nnls(M_bc[mk], X_clean[i].ravel()[mk], maxiter=5 * R)
                scores[i, :] = sol

            scores_df = pd.DataFrame(scores, columns=component_ids)
            scores_df.insert(0, "sample_index", np.arange(I))
            sum_sc = np.sum(scores, axis=1, keepdims=True)
            rel_df = pd.DataFrame(np.where(sum_sc > 0, scores / np.maximum(sum_sc, 1e-30) * 100.0, np.nan), columns=[f"{c}_pct_share" for c in component_ids])
            full_df = pd.concat([scores_df, rel_df], axis=1)
            sc_csv = write_csv_df(full_df, ctx.work_dir / "parafac_project_scores.csv")

            model_out = dict(mdl)
            model_out["project_run_info"] = {
                "mode": "project", "n_samples_projected": I,
                "columns_fixed_order": component_ids,
                "ife_absorbance_source": "frozen_mean_absorbance_spectrum_from_fit",
                "column_order_invariant_under_sample_permutation": True,
            }
            m_json = write_json(model_out, ctx.work_dir / "parafac_project_model.json")
            metrics = [qm("parafac_project_n_samples", "冻结模型投影新样品数", I, "samples", "PASS", "not_applicable", "dataset", ctx)]
            ctx.log_step(f"PARAFAC project 模式：冻结 B、C、预处理与散射 mask，列序固定 {component_ids} 解 {I} 个新样品 NNLS 得分")

            return {
                "outputs": [{"name": "parafac_model_json", "path": str(m_json)}, {"name": "parafac_scores_csv", "path": str(sc_csv)}],
                "metrics": metrics,
                "diagnostics": {
                    "n_observations": int(I), "n_experimental_units": int(I),
                    "assumptions": {"passed": ["Ex/Em 网格与训练冻结模型完全一致", "B/C/预处理/mask 全部冻结，仅解新样本非负 NNLS 得分"], "failed": [], "not_evaluable": []},
                    "exclusions": {}, "method_facts": {"mode": "project", "component_ids": component_ids},
                },
                "postchecks": [{"code": "project_frozen_column_order", "status": "PASS",
                                "message_zh": f"投影得分列严格保持冻结列序 {component_ids}，未对列做重排或符号翻转"}],
                "sensitivity_consistency": "not_applicable",
                "claim_summary_zh": f"完成 PARAFAC project 投影（{I} 个新样本 × {R} 个冻结组分，列序与训练模型一致）。",
            }

        # ---------------- fit mode ----------------
        I, J, K = X_raw.shape
        n_comp = int(p.get("n_components", 3))
        if n_comp >= min(I, J, K):
            raise PluginError("PARAFAC_COMPONENTS_TOO_LARGE", f"n_components={n_comp} must be < min(n_samples={I}, n_ex={J}, n_em={K})")

        hw_ex = float(p.get("scatter_ex_halfwidth_nm", 10.0))
        hw_em = float(p.get("scatter_em_halfwidth_nm", 12.0))
        W = _build_scatter_mask(X_raw, ex_nm, em_nm, hw_ex, hw_em)
        n_masked_scatter = int(np.sum((np.abs(em_nm[None, :] - ex_nm[:, None]) <= hw_ex)[None, :, :] | (np.abs(em_nm[None, :] - 2.0 * ex_nm[:, None]) <= hw_em)[None, :, :]))
        n_masked_nonfinite = int(np.sum(~np.isfinite(X_raw)))

        # Preprocessing in strict order: blank subtraction -> Raman area normalization -> IFE correction
        X = X_raw.copy()
        X_clean_nonfinite_zero = np.where(np.isfinite(X), X, 0.0)
        prep_steps_applied: List[str] = []

        if p.get("blank_subtract", False):
            bmv = float(p.get("blank_mean_value", 0.0))
            X_clean_nonfinite_zero = X_clean_nonfinite_zero - bmv
            prep_steps_applied.append(f"blank_subtract(mean_value={bmv})")

        if p.get("raman_normalize", False):
            ra = p.get("raman_area")
            if ra is None or float(ra) <= 0:
                raise PluginError("RAMAN_AREA_REQUIRED_POSITIVE", "raman_normalize=True requires positive raman_area")
            X_clean_nonfinite_zero = X_clean_nonfinite_zero / float(ra)
            prep_steps_applied.append(f"raman_normalize(area={float(ra)})")

        ife_applied = False
        skip_ife = bool(p.get("skip_ife", False))
        ife_warn_postchecks: List[Dict[str, Any]] = []
        frozen_abs_spectrum = None
        abs_info: Dict[str, Any] = {"source": "none"}

        if p.get("ife_scale", True) and not skip_ife:
            ex_abs, em_abs, abs_info, wl_src_sorted, mean_curve_sorted = self._load_absorbance_spectrum(ctx, I, ex_nm, em_nm)
            total_abs_max = float(np.max(ex_abs[:, :, None] + em_abs[:, None, :]))
            # Broadcast ex_abs (I,J) and em_abs (I,K) to (I,J,K)
            corr_ife = 10.0 ** ((ex_abs[:, :, None] + em_abs[:, None, :]) / 2.0)
            X_clean_nonfinite_zero = X_clean_nonfinite_zero * corr_ife
            ife_applied = True
            prep_steps_applied.append("inner_filter_correction(10^((A_ex+A_em)/2)) after Raman normalization")
            thr_abs = float(p.get("total_absorbance_threshold", 1.5))
            if total_abs_max > thr_abs:
                ife_warn_postchecks.append({"code": "high_total_absorbance_dilution_recommended", "status": "WARN",
                                            "message_zh": f"最大总吸光度 A_ex+A_em = {total_abs_max:.3f} > {thr_abs}（启发阈值 threshold_source=heuristic）：IFE 非线性风险升高，建议稀释后复测"})
        elif skip_ife and p.get("ife_scale", True):
            ife_warn_postchecks.append({"code": "ife_explicitly_skipped", "status": "WARN",
                                        "message_zh": "用户显式设置 skip_ife=true 跳过内滤校正（已标记，不冒称已做 IFE）"})

        # Build mean absorbance curve for frozen project mode: approximate from ex_abs/em_abs union via scalar/curves
        if ife_applied:
            frozen_abs_spectrum = {"wavelength_nm": wl_src_sorted, "absorbance": mean_curve_sorted,
                                  "note_zh": "冻结训练集平均吸光度曲线（在原始吸光度波长轴上，覆盖完整吸光度测量范围）；project 模式按 np.interp 在该曲线上取 Ex/Em 吸光度（禁止范围外插）"}

        W_obs_only = W.copy()
        X_clean = np.where(W > 0, X_clean_nonfinite_zero, 0.0)
        if np.any(~np.isfinite(X_clean[W_obs_only > 0])):
            raise PluginError("PARAFAC_NONFINITE_AT_OBSERVED_POSITIONS", "预处理后在 W=1 观测位置出现 NaN/Inf（如拉曼面积非法或空白扣除异常）")

        ctx.log_step(f"PARAFAC 预处理顺序核验完成（{' → '.join(prep_steps_applied) if prep_steps_applied else '无额外预处理'}），散射/非有限权重 W=0 掩膜单元比例={1.0 - float(np.mean(W)):.4f}；进入加权非负 CP-ALS")

        maxit = int(p.get("maxit", 150))
        ctol = float(p.get("ctol", 1e-6))
        n_starts = int(p.get("n_starts", 5))
        A, B, C, fit_stats = _weighted_cp_als(X_clean, W, n_comp, maxit, ctol, n_starts, rng)
        ctx.log_step(f"PARAFAC 主模型拟合完成：R={n_comp}，rel_res={fit_stats['relative_weighted_residual']:.6f}，iters={fit_stats['n_iterations']}，converged={fit_stats['converged']}")

        X_hat = np.einsum("ir,jr,kr->ijk", A, B, C)
        component_ids = [f"F{r + 1}" for r in range(n_comp)]
        sum_a = np.sum(A, axis=1, keepdims=True)
        fmax_rel_pct = np.where(sum_a > 0, A / np.maximum(sum_a, 1e-30) * 100.0, np.nan)

        X_filled_model_at_missing = np.where(W > 0, X_clean, X_hat)
        cc_model_recon = _core_consistency_pct(X_hat, A, B, C)
        cc_missing_filled = _core_consistency_pct(X_filled_model_at_missing, A, B, C)

        # Split-half validation with optimal assignment on TCC(Ex) + TCC(Em)
        sh_pairs_n = int(p.get("split_halves_pairs", 3))
        tcc_thr = float(p.get("tcc_threshold", 0.95))
        sh_results: List[Dict[str, Any]] = []
        for pair_idx in range(sh_pairs_n):
            perm = rng.permutation(I)
            n_half = I // 2
            idx1 = perm[:n_half]
            idx2 = perm[n_half:2 * n_half]
            if n_half < 4:
                sh_results.append({"pair": pair_idx, "not_evaluable": True, "reason_code": "INSUFFICIENT_SAMPLES_FOR_SPLIT_HALF"})
                continue
            X1 = X_clean[idx1]; W1 = W[idx1]
            X2 = X_clean[idx2]; W2 = W[idx2]
            A1, B1, C1, s1 = _weighted_cp_als(X1, W1, n_comp, maxit, ctol, max(2, min(n_starts, 4)), rng)
            A2, B2, C2, s2 = _weighted_cp_als(X2, W2, n_comp, maxit, ctol, max(2, min(n_starts, 4)), rng)
            tcc_ex_mat = _tcc_matrix(B1, B2)
            tcc_em_mat = _tcc_matrix(C1, C2)
            cost = -(tcc_ex_mat + tcc_em_mat) / 2.0
            row_ind, col_ind = linear_sum_assignment(cost)
            tcc_ex_pairs = [float(tcc_ex_mat[r, c]) for r, c in zip(row_ind, col_ind)]
            tcc_em_pairs = [float(tcc_em_mat[r, c]) for r, c in zip(row_ind, col_ind)]
            tcc_prod_pairs = [float(a * b) for a, b in zip(tcc_ex_pairs, tcc_em_pairs)]
            pair_pass_flags = [(a >= tcc_thr and b >= tcc_thr) for a, b in zip(tcc_ex_pairs, tcc_em_pairs)]
            sh_results.append({
                "pair": pair_idx, "n_half_samples_each": n_half,
                "assignment_half1_to_half2": [int(x) for x in row_ind],
                "matched_half2_indices": [int(x) for x in col_ind],
                "tcc_ex": tcc_ex_pairs, "tcc_em": tcc_em_pairs, "tcc_product": tcc_prod_pairs,
                "min_tcc": float(min(min(tcc_ex_pairs), min(tcc_em_pairs))),
                "mean_tcc_product": float(np.mean(tcc_prod_pairs)),
                "n_factors_passing_both_ex_em": int(sum(pair_pass_flags)),
                "pass_rate_factors": float(sum(pair_pass_flags) / n_comp),
                "pair_passed": bool(all(pair_pass_flags)),
                "assignment_method": "scipy.optimize.linear_sum_assignment on -(TCC_ex + TCC_em)/2",
                "rel_res_half1": s1["relative_weighted_residual"], "rel_res_half2": s2["relative_weighted_residual"],
            })
        evaluable_pairs = [r for r in sh_results if not r.get("not_evaluable")]
        overall_pass_rate = float(np.mean([r["pass_rate_factors"] for r in evaluable_pairs])) if evaluable_pairs else None
        all_pairs_passed = all(r["pair_passed"] for r in evaluable_pairs) if evaluable_pairs else False

        # Persist frozen model JSON (self-sufficient for mode=project)
        preproc_json = {
            "order": ["blank_subtract", "raman_normalize", "ife_scale", "scatter_mask_from_raw_finite_and_bands"],
            "blank_subtract": bool(p.get("blank_subtract", False)),
            "blank_mean_value": float(p.get("blank_mean_value", 0.0)),
            "raman_normalize": bool(p.get("raman_normalize", False)),
            "raman_area": float(p["raman_area"]) if p.get("raman_area") is not None else None,
            "ife_scale": bool(p.get("ife_scale", True)),
            "skip_ife": skip_ife,
            "ife_scale_applied_in_fit": ife_applied,
            "absorbance_info": abs_info,
            "frozen_mean_absorbance_spectrum": frozen_abs_spectrum,
            "scatter_ex_halfwidth_nm": hw_ex, "scatter_em_halfwidth_nm": hw_em,
        }
        model_doc = {
            "schema_version": "parafac-frozen-model/v1",
            "model_type": "nonnegative_weighted_CP_ALS_scatter_masked",
            "n_components": n_comp, "component_ids": component_ids,
            "B": B.tolist(), "C": C.tolist(),
            "ex_nm": [float(v) for v in ex_nm], "em_nm": [float(v) for v in em_nm],
            "normalization_convention": {
                "B_column_l2_norm": "||B[:,r]||_2 = 1 (each Ex loading column unit L2 norm)",
                "outer_product_peak": "max_{j,k} outer(B[:,r], C[:,r])_{j,k} = 1 for every component r",
                "A_score_meaning": "A[i,r] is sample score in R.U. on unit-peak outer product scale (Fmax R.U. in normalized absorbance units)",
                "pct_fmax_formula": "Fmax_pct[i,r] = 100 * A[i,r] / sum_{r'} A[i,r'] (within-sample relative share across model components)",
            },
            "preprocessing": preproc_json,
            "mask_definition": {
                "W_polarity": "W=1 observed valid entry; W=0 masked missing (Rayleigh 1st-order |em-ex|<=scatter_ex_halfwidth_nm, Rayleigh 2nd-order |em-2*ex|<=scatter_em_halfwidth_nm, or non-finite raw X)",
                "nnls_target_rule": "only entries with W>0 enter NNLS target and design rows; values at W=0 never used as observed zeros",
            },
        }
        m_json = write_json(model_doc, ctx.work_dir / "parafac_model.json")

        scores_df = pd.DataFrame(A, columns=component_ids)
        scores_df.insert(0, "sample_index", np.arange(I))
        fmax_df = pd.DataFrame(fmax_rel_pct, columns=[f"{c}_Fmax_pct" for c in component_ids])
        scores_df = pd.concat([scores_df, fmax_df], axis=1)
        s_csv = write_csv_df(scores_df, ctx.work_dir / "parafac_scores.csv")

        n_factors_ex_norm = [float(np.linalg.norm(B[:, r])) for r in range(n_comp)]
        peak_check = [float(np.max(B[:, r][:, None] * C[:, r][None, :])) for r in range(n_comp)]
        norm_ok = all(abs(v - 1.0) < 1e-8 for v in n_factors_ex_norm) and all(abs(v - 1.0) < 1e-8 for v in peak_check)

        metrics: List[Dict[str, Any]] = [
            qm("parafac_relative_weighted_residual", "PARAFAC 加权相对残差", fit_stats["relative_weighted_residual"], "dimensionless",
               "PASS" if fit_stats["relative_weighted_residual"] < 0.2 else "WARN", "heuristic", "model", ctx,
               source_citation="启发阈值 <0.2（残差越小越好，需结合化学合理性）"),
            qm("parafac_core_consistency_missing_filled_pct", "Core consistency（缺失位由模型填充，%）", cc_missing_filled, "%",
               "PASS" if cc_missing_filled >= 60.0 else "WARN", "heuristic", "model", ctx,
               source_citation="Tucker core superdiagonal identity 偏离度：100*(1-||G-I||_F^2/R)，文献常用 >60% 作三线性结构启发参考"),
            qm("parafac_split_half_overall_factor_pass_rate", "拆半验证组分 TCC 通过率均值", overall_pass_rate, "fraction",
               ("PASS" if overall_pass_rate >= 0.8 else "WARN") if overall_pass_rate is not None else "NOT_EVALUABLE",
               "literature" if overall_pass_rate is not None else "not_applicable", "model", ctx,
               reason_code=None if overall_pass_rate is not None else "SPLIT_HALF_NOT_EVALUABLE_INSUFFICIENT_SAMPLES",
               source_citation=f"拆半 TCC 双波段阈值 tcc_threshold={tcc_thr}（常用文献启发阈值 0.95）" if overall_pass_rate is not None else None),
        ]
        for r_i, cid in enumerate(component_ids):
            col_vals = A[:, r_i]
            metrics.append(qm(f"parafac_mean_fmax__{cid}", f"{cid} 平均 Fmax 得分", float(np.mean(col_vals)), "R.U. (unit-peak outer-product normalized)",
                              "PASS", "not_applicable", "model", ctx, details={"component_id": cid, "formula": "mean(A[:,r])"}))

        postchecks: List[Dict[str, Any]] = [
            {"code": "preprocessing_order_enforced", "status": "PASS",
             "message_zh": "严格执行 空白扣除 → 拉曼面积归一 → 内滤校正 IFE（IFE 必须在拉曼归一之后）→ 散射 mask；步骤序列：" + " → ".join(prep_steps_applied)},
            {"code": "factor_normalization_convention", "status": "PASS" if norm_ok else "FAIL",
             "message_zh": f"因子归一核验：||B[:,r]||2=1（最大偏差 {max(abs(v-1) for v in n_factors_ex_norm):.2e}），max(outer(B,C))=1（最大偏差 {max(abs(v-1) for v in peak_check):.2e}）"},
            {"code": "scatter_mask_weight_zero_polarity", "status": "PASS",
             "message_zh": f"散射/非有限权重极性核验：W=1 为观测、W=0 为缺失（Rayleigh 带与非有限点）；W=0 单元共 {int(np.sum(W==0))} 个，未作为 0 观测进入 NNLS"},
            {"code": "parafac_convergence_status", "status": "PASS" if fit_stats["converged"] else "WARN",
             "message_zh": f"最优起点 ALS 收敛状态 converged={fit_stats['converged']}（iters={fit_stats['n_iterations']}, maxit={maxit}, ctol={ctol}）"},
            {"code": "split_half_tcc_stability", "status": ("PASS" if all_pairs_passed else "WARN") if evaluable_pairs else "NOT_EVALUABLE",
             "message_zh": (f"{len(evaluable_pairs)} 组拆半全部通过 TCC>={tcc_thr}" if all_pairs_passed and evaluable_pairs else (f"部分拆半未全因子通过 TCC>={tcc_thr}（平均因子通过率 {overall_pass_rate}），提示组分稳定性有限，谨慎解释化学归属" if evaluable_pairs else "样本量不足以拆半，拆半稳定性 NOT_EVALUABLE"))},
        ] + ife_warn_postchecks

        diag_detail = {
            "mode": "fit", "n_samples": I, "n_ex": J, "n_em": K, "n_components": n_comp,
            "preprocessing_steps_in_order": prep_steps_applied, "ife_applied": ife_applied, "absorbance_info": abs_info,
            "mask_counts": {"n_total_cells": int(W.size), "n_w1_observed": int(np.sum(W > 0)), "n_w0_masked_total": int(np.sum(W == 0)),
                            "n_w0_from_scatter_bands": n_masked_scatter, "n_nonfinite_raw_cells": n_masked_nonfinite},
            "mask_halfwidths_nm": {"rayleigh_1st_order_abs_em_minus_ex_le_scatter_ex_halfwidth_nm": hw_ex,
                                   "rayleigh_2nd_order_abs_em_minus_2ex_le_scatter_em_halfwidth_nm": hw_em},
            "fit_stats": fit_stats,
            "tucker_core_consistency_model_reconstruction_pct": cc_model_recon,
            "tucker_core_consistency_missing_model_filled_pct": cc_missing_filled,
            "core_consistency_formula_zh": "对 Tucker core G（由伪逆投影得到）计算 100*(1-||G - I||_F^2 / R)；同时给出模型重构张量与缺失位模型填充张量两个口径，公式透明不混称。",
            "normalization_check": {"b_l2_norms": n_factors_ex_norm, "outer_peak_values": peak_check},
            "B_ex_loadings": {cid: B[:, r].tolist() for r, cid in enumerate(component_ids)},
            "C_em_loadings": {cid: C[:, r].tolist() for r, cid in enumerate(component_ids)},
            "split_halves": sh_results,
            "split_half_overall_factor_pass_rate": overall_pass_rate,
            "parafac_model_json_relative": "parafac_model.json",
        }
        report_full = dict(model_doc)
        report_full["diagnostics_fit_detail"] = diag_detail
        full_json = write_json(report_full, ctx.work_dir / "parafac_fit_full_report.json")

        ctx.log_step(f"PARAFAC 拆半验证与诊断完成：overall pass rate={overall_pass_rate}, core consistency (missing-filled)={cc_missing_filled:.2f}%")

        return {
            "outputs": [{"name": "parafac_model_json", "path": str(m_json)}, {"name": "parafac_scores_csv", "path": str(s_csv)},
                        {"name": "parafac_full_report_json", "path": str(full_json)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": int(I), "n_experimental_units": int(I),
                "assumptions": {"passed": ["预处理顺序 空白→拉曼→IFE 强制", "散射带与非有限值权重 W=0 排除出 NNLS 目标"], "failed": [],
                                "not_evaluable": [] if ife_applied else ["内滤校正效果（IFE 未执行）"]},
                "exclusions": {"scatter_and_nonfinite_cells_weight_zero": int(np.sum(W == 0))},
                "method_facts": diag_detail,
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成加权非负散射掩膜 PARAFAC 拟合（R={n_comp}，rel_res={fit_stats['relative_weighted_residual']:.4f}，IFE={ife_applied}，拆半 TCC 全过={all_pairs_passed}）。",
        }
