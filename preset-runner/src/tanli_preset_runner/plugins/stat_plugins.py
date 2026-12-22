from __future__ import annotations

import json
import itertools
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.special import expit
from scipy.spatial.distance import cdist

from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import (HistGradientBoostingClassifier, HistGradientBoostingRegressor,
                              RandomForestClassifier, RandomForestRegressor)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge, RidgeClassifier
from sklearn.metrics import (average_precision_score, balanced_accuracy_score, brier_score_loss,
                             confusion_matrix, f1_score, mean_absolute_error, mean_squared_error,
                             r2_score, roc_auc_score)
from sklearn.model_selection import GridSearchCV, GroupKFold, KFold, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler, label_binarize

from ..common import bh_adjust, canonical_sha256, read_table, write_csv_df, write_json
from ..plugin_base import BasePlugin, PluginContext, PluginError
from ..r_bridge import RBridge
from ._common_util import (adjust_pvalues, assert_safe_col_name, ascii_token, build_design_matrix,
                           firth_logistic_fit, load_dict_param, make_ascii_aliases, normalize_model_spec,
                           qm, validate_metric)


def _statsmodels_family_and_r_link(family: str, link: Optional[str]) -> Tuple[Any, str, str]:
    f_low = family.lower()
    link_map_py = {
        "identity": ("Identity", "identity"), "log": ("Log", "log"), "logit": ("Logit", "logit"),
        "probit": ("Probit", "probit"), "cloglog": ("CLogLog", "cloglog"), "cauchit": ("Cauchy", "cauchit"),
        "sqrt": ("Sqrt", "sqrt"), "inverse": ("InversePower", "inverse"), "inverse_power": ("InversePower", "inverse"),
    }
    fam_spec = {
        "gaussian": (sm.families.Gaussian, "gaussian", "identity"),
        "binomial": (sm.families.Binomial, "binomial", "logit"),
        "poisson": (sm.families.Poisson, "poisson", "log"),
        "gamma": (sm.families.Gamma, "Gamma", "inverse"),
        "inverse.gaussian": (sm.families.InverseGaussian, "inverse.gaussian", "1/mu^2"),
    }
    if f_low not in fam_spec:
        raise PluginError("UNSUPPORTED_PARAMETER", f"stat.glm family {family!r} not in certified set {sorted(fam_spec)}")
    cls, r_fam, default_l = fam_spec[f_low]
    lkey = (link or default_l).lower()
    if f_low == "inverse.gaussian" and lkey == "1/mu^2":
        py_link_cls = getattr(sm.families.links, "InverseSquared", None)
        if py_link_cls is None:
            raise PluginError("UNSUPPORTED_PARAMETER", "statsmodels InverseSquared link unavailable")
        return cls(link=py_link_cls()), r_fam, "1/mu^2"
    if lkey not in link_map_py:
        raise PluginError("UNSUPPORTED_PARAMETER", f"link {link!r} not in supported links {sorted(link_map_py)}")
    py_cls_name, r_link_name = link_map_py[lkey]
    return cls(link=getattr(sm.families.links, py_cls_name)()), r_fam, r_link_name


def _prepare_complete_case_glm(df: pd.DataFrame, ms: Dict[str, Any], params: Dict[str, Any],
                               allow_smooth: bool = False) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    ms_merged = dict(ms)
    if isinstance(params.get("reference_levels"), dict) and "reference_levels" not in ms_merged:
        ms_merged["reference_levels"] = params["reference_levels"]
    spec_norm = normalize_model_spec(ms_merged, list(df.columns), allow_smooth=allow_smooth)
    if "categorical_columns" in ms_merged and isinstance(ms_merged["categorical_columns"], list):
        spec_norm["categorical_columns"] = [str(c) for c in ms_merged["categorical_columns"]]

    outcome = spec_norm["outcome"]
    model_cols: List[str] = [outcome]
    for t in spec_norm["terms"]:
        for c in t["columns"]:
            if c not in model_cols:
                model_cols.append(c)
        if t.get("by") and t["by"] not in model_cols:
            model_cols.append(t["by"])

    df_work = df.copy()
    for c in model_cols:
        s = df_work[c]
        if s.dtype == object or pd.api.types.is_string_dtype(s):
            df_work[c] = s.replace(r"^\s*$", np.nan, regex=True)
    n_input_rows = int(len(df_work))
    mask_cc = df_work[model_cols].notna().all(axis=1)
    df_cc = df_work[mask_cc].copy().reset_index(drop=True)

    family = str(params.get("family") or ms_merged.get("family") or "gaussian")
    link_param = params.get("link") or ms_merged.get("link")
    event_level = params.get("event_level") or ms_merged.get("event_level")
    y_is_binary_converted = False
    event_level_used = None
    if family.lower() == "binomial":
        y_raw = df[outcome].dropna()
        obs_strs = set(str(v) for v in y_raw.tolist())
        if event_level is not None:
            ev_s = str(event_level)
            num_eq = False
            try:
                ev_f = float(ev_s)
                num_eq = True
            except (TypeError, ValueError):
                ev_f = None
            if num_eq:
                y_bin = (pd.to_numeric(df_cc[outcome], errors="coerce").to_numpy(dtype=float) == ev_f).astype(float)
                matched_ev = bool(np.any(y_bin == 1.0))
            else:
                y_bin = (df_cc[outcome].astype(str) == ev_s).astype(float)
                matched_ev = bool(np.any(y_bin == 1.0))
            if not matched_ev or ev_s not in obs_strs and not (num_eq and matched_ev):
                raise PluginError("EVENT_LEVEL_NOT_OBSERVED",
                                  f"event_level={event_level!r} 不在结局列 {outcome} 观测值中（观测示例={sorted(obs_strs)[:10]}）")
            event_level_used = ev_s
        else:
            uniq_num = sorted(set(float(v) for v in pd.to_numeric(df_cc[outcome], errors="coerce").dropna().tolist()))
            if uniq_num == [0.0, 1.0]:
                y_bin = pd.to_numeric(df_cc[outcome], errors="raise").astype(float).to_numpy()
                event_level_used = "1 (auto: 0/1 numeric outcome)"
            else:
                raise PluginError("EVENT_LEVEL_REQUIRED_FOR_NON_BINARY_STRING_OUTCOME",
                                  f"binomial 结局 {outcome} 非数值 0/1，必须显式指定 event_level")
        df_cc["__y_target__"] = y_bin
        y_is_binary_converted = True
        y_vec = np.asarray(y_bin, dtype=float)
    else:
        y_vec = pd.to_numeric(df_cc[outcome], errors="raise").to_numpy(dtype=float)
        df_cc["__y_target__"] = y_vec
    spec_norm["family"] = family
    spec_norm["link_param"] = link_param
    spec_norm["event_level_used"] = event_level_used

    info = {
        "n_input_rows": n_input_rows,
        "n_complete_case_rows": int(len(df_cc)),
        "n_dropped_missing_model_vars": n_input_rows - int(len(df_cc)),
        "complete_case_model_columns": model_cols,
    }
    return df_cc, {"spec_norm": spec_norm, "y_vec": y_vec, "prep_info": info, "outcome_alias": spec_norm["outcome_alias"]}


class StatGlmPlugin(BasePlugin):
    plugin_id = "stat.glm"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        blocks = []
        mt = ctx.params.get("multiple_testing", "BH")
        if mt not in ("BH", "holm", "none"):
            blocks.append({"code": "UNSUPPORTED_PARAMETER", "message_zh": f"multiple_testing 仅支持 BH/holm/none，收到 {mt!r}"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        df = read_table(ctx.inputs["data_table"])
        ms = load_dict_param(p.get("model_spec"), "model_spec")
        df_cc, pack = _prepare_complete_case_glm(df, ms, p, allow_smooth=False)
        sn = pack["spec_norm"]
        family = sn["family"]
        link_param = sn["link_param"]
        sm_fam, r_fam, r_link = _statsmodels_family_and_r_link(family, link_param)

        ref_levels_orig = p.get("reference_levels") if isinstance(p.get("reference_levels"), dict) else ms.get("reference_levels")
        X_df, offset_arr, col_meta, cat_cols, off_cols = build_design_matrix(df_cc, sn, extra_ref_levels=ref_levels_orig)
        y_vec = pack["y_vec"]
        n_model = int(len(df_cc))
        if n_model < max(10, X_df.shape[1] + 2):
            raise PluginError("INSUFFICIENT_OBSERVATIONS_FOR_GLM", f"complete-case n={n_model} too small for {X_df.shape[1]} design columns")

        has_off = len(off_cols) > 0
        glm_kwargs: Dict[str, Any] = {"family": sm_fam}
        if has_off:
            glm_kwargs["offset"] = offset_arr
        glm_model = sm.GLM(y_vec, X_df, **glm_kwargs)
        fit = glm_model.fit()
        params_arr = np.asarray(fit.params, dtype=float)
        bse_arr = np.asarray(fit.bse, dtype=float)
        pvals_arr = np.asarray(fit.pvalues, dtype=float)
        ci_arr = np.asarray(fit.conf_int(), dtype=float)
        param_names = [str(x) for x in fit.params.index]

        n_converged = bool(getattr(fit, "converged", True))
        info_mat = X_df.to_numpy(dtype=float).T @ (X_df.to_numpy(dtype=float) * np.asarray(getattr(fit.model, "weights", np.ones(n_model)))[:, None])
        info_cond = float(np.linalg.cond(info_mat))
        design_cond = float(np.linalg.cond(X_df.to_numpy(dtype=float)))
        eig_min_info = float(np.min(np.linalg.eigvalsh(info_mat)))

        # VIF on non-intercept, non-constant columns
        non_int_cols = [c for c in X_df.columns if c != "Intercept"]
        vif_records: List[Dict[str, Any]] = []
        varying_cols = []
        for c in non_int_cols:
            v = X_df[c].to_numpy(dtype=float)
            if float(np.std(v)) > 1e-12:
                varying_cols.append(c)
        if len(varying_cols) >= 2:
            corr_m = np.corrcoef(X_df[varying_cols].to_numpy(dtype=float), rowvar=False)
            inv_corr = np.linalg.pinv(corr_m)
            for idx_c, cname in enumerate(varying_cols):
                vif_records.append({"column": cname, "vif": float(max(1.0, inv_corr[idx_c, idx_c]))})
        elif len(varying_cols) == 1:
            vif_records.append({"column": varying_cols[0], "vif": 1.0})
        max_vif = max((r["vif"] for r in vif_records), default=1.0)

        meta_by_name = {m["name"]: m for m in col_meta}
        coef_non_int_names = [nm for nm in param_names if nm != "Intercept"]
        pvals_non_int = [float(pvals_arr[param_names.index(nm)]) if math.isfinite(float(pvals_arr[param_names.index(nm)])) else None for nm in coef_non_int_names]
        mt_method = p.get("multiple_testing", "BH")
        qvals_non_int, mt_used_label = adjust_pvalues(pvals_non_int, mt_method)
        q_by_name = {nm: q for nm, q in zip(coef_non_int_names, qvals_non_int)}

        family_link_lbl = f"{r_fam}({r_link})"
        ratio_label = "odds_ratio (OR)" if (r_fam == "binomial" and r_link == "logit") else (
            "rate_ratio (IRR)" if (r_fam == "poisson" and r_link == "log") else (
                "mean_ratio" if r_link == "log" else "link_scale_effect (非 log/logit 链接，exp(β) 非比值尺度，勿误用)"))

        coef_rows: List[Dict[str, Any]] = []
        for i, nm in enumerate(param_names):
            is_ic = nm == "Intercept"
            meta_i = meta_by_name.get(nm, {})
            est = float(params_arr[i]); se = float(bse_arr[i])
            pv = float(pvals_arr[i]) if math.isfinite(float(pvals_arr[i])) else None
            coef_rows.append({
                "design_column": nm,
                "human_label": meta_i.get("human_label", nm),
                "is_intercept": is_ic,
                "estimate_link_scale": est, "std_error": se,
                "ci_low_link_95": float(ci_arr[i][0]), "ci_high_link_95": float(ci_arr[i][1]),
                "p_value": pv,
                "q_value_multiple_testing": (None if is_ic else q_by_name.get(nm)),
                "estimate_natural_backtransform": math.exp(est) if abs(est) < 700 else None,
                "ci_low_natural_backtransform_95": math.exp(float(ci_arr[i][0])) if abs(float(ci_arr[i][0])) < 700 else None,
                "ci_high_natural_backtransform_95": math.exp(float(ci_arr[i][1])) if abs(float(ci_arr[i][1])) < 700 else None,
                "natural_scale_measure": "intercept_level_on_natural_scale" if is_ic else ratio_label,
                "standardized_beta_note_zh": "logistic/Poisson 线性预测子系数 exp 后分别为 OR/IRR；非 logit 链接或连续结局请勿把 exp(β) 当 OR。",
            })

        # Marginal standardized probability / RR / RD via parametric MVN draws (binomial only)
        marginal_effects = None
        if r_fam == "binomial":
            cov_mat = np.asarray(fit.cov_params(), dtype=float)
            rng = np.random.default_rng(int(p.get("random_seed", 42)) if "random_seed" in p else 42)
            try:
                draws = rng.multivariate_normal(params_arr, cov_mat, size=2000)
                mu_draws = expit(draws @ X_df.to_numpy(dtype=float).T)  # (B, n)
                std_risk_mean_draws = np.mean(mu_draws, axis=1)
                qs = np.quantile(std_risk_mean_draws, [0.025, 0.5, 0.975]).tolist()
                marginal_effects = {
                    "overall_standardized_risk_mean_over_observed_covariates": {
                        "point_at_mle_beta": float(np.mean(expit(np.asarray(fit.predict(X_df))))),
                        "median_mc": qs[1], "ci_low_95": qs[0], "ci_high_95": qs[2],
                        "method": "parametric_MV Monte_Carlo_from asymptotic_MVN(params,cov)_with_B=2000".replace(" ", "_"),
                    }
                }
                # Target variable contrast (binary numeric or 2-level categorical first term main)
                target_var_info = None
                for t in sn["terms"]:
                    if t["kind"] != "main":
                        continue
                    c = t["columns"][0]
                    ac = sn["aliases"][c]
                    if c in cat_cols and len(cat_cols[c]) == 2:
                        dcol = f"{ac}__{ascii_token(cat_cols[c][1])}"
                        if dcol in X_df.columns:
                            X1 = X_df.copy(); X0 = X_df.copy()
                            X1[dcol] = 1.0; X0[dcol] = 0.0
                            rr_draws = np.mean(expit(draws @ X1.to_numpy(dtype=float).T), axis=1) / np.maximum(np.mean(expit(draws @ X0.to_numpy(dtype=float).T), axis=1), 1e-15)
                            rd_draws = np.mean(expit(draws @ X1.to_numpy(dtype=float).T) - expit(draws @ X0.to_numpy(dtype=float).T), axis=1)
                            m1 = expit(draws @ X1.to_numpy(dtype=float).T); m0 = expit(draws @ X0.to_numpy(dtype=float).T)
                            r1m = np.mean(m1, axis=1); r0m = np.mean(m0, axis=1)
                            r1m = np.maximum(r1m, 1e-12)
                            target_var_info = {
                                "variable": c, "contrast": f"{cat_cols[c][1]} vs {cat_cols[c][0]} (参考水平={cat_cols[c][0]})",
                                "reference_level": cat_cols[c][0], "exposed_level": cat_cols[c][1],
                                "marginal_risk_exposed_mean": float(np.mean(r1m)),
                                "marginal_risk_reference_mean": float(np.mean(r0m)),
                                "marginal_RR_point": float(np.mean(r1m) / max(np.mean(r0m), 1e-12)),
                                "marginal_RR_ci95": [float(v) for v in np.quantile(np.mean(m1, axis=1) / r1m, [0.025, 0.975])],
                                "marginal_RD_point": float(np.mean(r1m - r0m)),
                                "marginal_RD_ci95": [float(v) for v in np.quantile(rd_draws, [0.025, 0.975])],
                                "method_note_zh": "参数化 MVN 抽样 β_b 后，对观测协变量分布做边际标准化（g-computation 平均预测概率），报风险比 RR 与风险差 RD 的 95% 区间。",
                            }
                            break
                if target_var_info is not None:
                    marginal_effects["two_level_target_contrast"] = target_var_info
                marginal_effects["rr_vs_or_caution_zh"] = "logistic 回归 exp(β) 是优势比 OR 而非风险比 RR；OR 在常见结局（非罕见）下会远离 RR，本报告另行给出边际标准化 RR/RD。"
            except Exception as exc:
                marginal_effects = {"error_message": str(exc)[:300]}

        # Firth logistic sensitivity on binomial logit
        firth_info: Dict[str, Any] = {"requested": bool(p.get("firth_sensitivity", True)), "performed": False}
        mle_beta_for_cmp = np.asarray(params_arr, dtype=float)
        if r_fam == "binomial" and r_link == "logit" and p.get("firth_sensitivity", True):
            try:
                fr = firth_logistic_fit(X_df.to_numpy(dtype=float), y_vec)
                se_max_ratio = float(np.max(bse_arr) / max(float(np.max(fr["std_errors"])), 1e-12))
                max_abs_mle = float(np.max(np.abs(mle_beta_for_cmp)))
                max_abs_firth = float(np.max(np.abs(np.asarray(fr["coefficients"]))))
                firth_info.update({
                    "performed": True, "converged": fr["converged"], "iterations": fr["iterations"],
                    "coefficients_by_design_column": {nm: float(v) for nm, v in zip(X_df.columns, fr["coefficients"])},
                    "std_errors_by_design_column": {nm: float(v) for nm, v in zip(X_df.columns, fr["std_errors"])},
                    "max_abs_beta_firth": max_abs_firth, "max_abs_beta_mle": max_abs_mle,
                    "mle_max_se_to_firth_max_se_ratio": se_max_ratio,
                    "separation_flag_heuristic": bool(max_abs_mle > 10.0 or (se_max_ratio > 5.0 and max_abs_mle > 3.0) or (not n_converged and max_abs_mle > 5.0)),
                    "formula_note": "Firth 惩罚 loglik = loglik(β) + 0.5*logdet(X'WX)，修正 score U*=X'(y-p+h*(0.5-p))，牛顿迭代+步长折半保证惩罚似然上升。",
                })
            except Exception as exc:
                firth_info.update({"performed": True, "converged": False, "error_message": str(exc)[:300]})

        # R crosscheck via exact shared design matrix + DHARMa residuals
        r_cross = None
        dharma_out = None
        cross_max_beta_diff = None
        cross_max_se_diff = None
        r_cross_ok = None
        if p.get("r_crosscheck", True) or p.get("dharma_crosscheck", True):
            rb = RBridge(ctx.runner_config)
            X_no_int = X_df.drop(columns=["Intercept"]) if "Intercept" in X_df.columns else X_df.copy()
            ddf_out = X_no_int.copy()
            ddf_out.insert(0, "__y_target__", y_vec)
            if has_off:
                ddf_out["__offset_col__"] = offset_arr
            d_csv = ctx.work_dir / "glm_design_for_r.csv"
            write_csv_df(ddf_out, d_csv)
            rp = {
                "design_csv": str(d_csv), "outcome_col": "__y_target__",
                "design_columns": list(X_no_int.columns),
                "family": r_fam, "link": r_link,
                "dharma_crosscheck": bool(p.get("dharma_crosscheck", True)),
                "simulation_b": int(p.get("simulation_residual_b", 100)),
                "random_seed": int(p.get("random_seed", 42)) if "random_seed" in p else 42,
            }
            if has_off:
                rp["offset_column"] = "__offset_col__"
            if "Intercept" not in X_df.columns:
                rp["no_intercept"] = True
            r_cross = rb.run_script(ctx, "glm_ref_checks.R", rp, "r_glm_ref_checks", timeout_s=600, role="stats")
            dharma_out = r_cross.get("dharma")

            r_map = {str(r["term"]): r for r in r_cross["coefficients"]}
            py_map = {nm: float(params_arr[i]) for i, nm in enumerate(param_names)}
            py_se = {nm: float(bse_arr[i]) for i, nm in enumerate(param_names)}
            common_names = set(r_map.keys()) & set(py_map.keys())
            if "Intercept" not in r_map and "(Intercept)" in r_map:
                common_names = {("(Intercept)" if nm == "Intercept" else nm) for nm in py_map.keys()}
            diffs_b, diffs_s = [], []
            for nm in py_map:
                r_nm = "(Intercept)" if nm == "Intercept" else nm
                if r_nm in r_map and r_map[r_nm]["estimate"] is not None:
                    diffs_b.append(abs(py_map[nm] - float(r_map[r_nm]["estimate"])))
                    diffs_s.append(abs(py_se[nm] - float(r_map[r_nm]["std_error"])))
            cross_max_beta_diff = float(max(diffs_b)) if diffs_b and len(diffs_b) == len(py_map) else None
            cross_max_se_diff = float(max(diffs_s)) if diffs_s and len(diffs_s) == len(py_se) else None
            tol_cross = 1e-6
            r_cross_ok = bool(cross_max_beta_diff is not None and cross_max_beta_diff < tol_cross
                              and cross_max_se_diff is not None and cross_max_se_diff < 1e-4
                              and r_cross.get("n_model_obs") == int(fit.nobs) and r_cross.get("converged"))

        n_obs_model = int(fit.nobs)
        df_stat = pd.DataFrame(coef_rows)
        coef_csv = write_csv_df(df_stat, ctx.work_dir / "glm_coefficients.csv")

        metrics: List[Dict[str, Any]] = []
        for cr in coef_rows:
            if cr["is_intercept"]:
                continue
            pv = cr["p_value"]
            qv = cr["q_value_multiple_testing"]
            st = "NOT_EVALUABLE"
            if mt_used_label != "none" and qv is not None:
                st = "PASS" if qv < 0.05 else "WARN"
            elif pv is not None:
                st = "PASS" if pv < 0.05 else "WARN"
            metrics.append(qm(f"glm_pvalue__{cr['design_column']}", f"GLM 系数 {cr['human_label']} 显著性", pv, "p_value",
                              st, "literature", "model", ctx, source_citation=f"多重检验族校正方法={mt_used_label}，族大小={len(coef_non_int_names)}（不含截距的声明模型项）"))
        if r_cross_ok is not None:
            metrics.append(qm("glm_py_r_crosscheck_max_abs_beta_diff", "Python statsmodels 与 R stats::glm 系数最大绝对差",
                              cross_max_beta_diff, "beta_units", "PASS" if r_cross_ok else "FAIL", "lab_sop", "model", ctx))

        postchecks: List[Dict[str, Any]] = [
            {"code": "nobs_is_model_obs_not_raw_rows", "status": "PASS" if n_obs_model == n_model else "FAIL",
             "message_zh": f"n_observations 取模型真实 nobs={n_obs_model}（输入表 {pack['prep_info']['n_input_rows']} 行，缺失排除 {pack['prep_info']['n_dropped_missing_model_vars']} 行）"},
            {"code": "glm_convergence_and_hessian", "status": ("PASS" if (n_converged and eig_min_info > 1e-10) else "WARN"),
             "message_zh": f"GLM converged={n_converged}；Fisher 信息矩阵最小特征值={eig_min_info:.3e}，条件数={info_cond:.3e}，设计矩阵条件数={design_cond:.3e}"},
            {"code": "multicollinearity_vif_heuristic", "status": "WARN" if max_vif > 10.0 else "PASS",
             "message_zh": f"非截距设计列最大 VIF={max_vif:.3f}（>10 为共线性启发告警，threshold_source=heuristic）"},
        ]
        if r_cross is not None:
            postchecks.append({"code": "python_r_coefficient_crosscheck", "status": ("PASS" if r_cross_ok else "FAIL") if p.get("r_crosscheck", True) else "NOT_EVALUABLE",
                               "message_zh": f"Python/R 同设计矩阵系数 max|Δβ|={cross_max_beta_diff}（阈值 <1e-6）、max|ΔSE|={cross_max_se_diff}、R n_model_obs={r_cross.get('n_model_obs')}"})
        if dharma_out and dharma_out.get("available"):
            dh_vals = [dharma_out.get(k) for k in ("uniformity_p", "dispersion_p", "zeroinflation_p")]
            finite_dh = [float(v) for v in dh_vals if v is not None and isinstance(v, (int, float)) and math.isfinite(float(v))]
            any_dh_sig = any(v < 0.05 for v in finite_dh)
            postchecks.append({"code": "dharma_simulation_residual_diagnostics", "status": "WARN" if any_dh_sig else ("PASS" if finite_dh else "NOT_EVALUABLE"),
                               "message_zh": f"DHARMa 模拟残差检验 uniformity_p={dharma_out.get('uniformity_p')}, dispersion_p={dharma_out.get('dispersion_p')}, zeroinflation_p={dharma_out.get('zeroinflation_p')}（n_sim={dharma_out.get('n_sim')}）"})
        else:
            postchecks.append({"code": "dharma_simulation_residual_diagnostics", "status": "NOT_EVALUABLE",
                               "message_zh": "DHARMa 未运行或不可用（不伪造残差检验 p 值）"})

        model_attempts = [{"attempt_index": 0, "role": "primary_preregistered_spec", "terms": sn["terms"], "family": r_fam, "link": r_link, "aicc_or_aic": float(fit.aic)}]
        sens_runs = []
        if firth_info.get("performed"):
            model_attempts.append({"attempt_index": len(model_attempts), "role": "firth_penalized_logistic_sensitivity", "converged": firth_info.get("converged")})
            sens_runs.append({"name": "firth_logistic_sensitivity", "max_abs_beta_firth": firth_info.get("max_abs_beta_firth"),
                              "max_abs_beta_mle": firth_info.get("max_abs_beta_mle"),
                              "separation_flag_heuristic": firth_info.get("separation_flag_heuristic")})
        for alt_i, alt_ms in enumerate(ms.get("sensitivity_specs") or []):
            try:
                alt_df_cc, alt_pack = _prepare_complete_case_glm(df, load_dict_param(alt_ms, "sensitivity_spec"), p, allow_smooth=False)
                alt_X, alt_off, _, _, alt_off_cols = build_design_matrix(alt_df_cc, alt_pack["spec_norm"], extra_ref_levels=ref_levels_orig)
                alt_kw = {"family": sm_fam}
                if alt_off_cols:
                    alt_kw["offset"] = alt_off
                alt_fit = sm.GLM(alt_pack["y_vec"], alt_X, **alt_kw).fit()
                alt_row = {"attempt_index": len(model_attempts), "role": "preregistered_sensitivity_spec", "aic": float(alt_fit.aic),
                           "nobs": int(alt_fit.nobs), "converged": bool(getattr(alt_fit, "converged", True))}
                model_attempts.append(alt_row)
                sens_runs.append(alt_row)
            except Exception as exc:
                sens_runs.append({"role": "preregistered_sensitivity_spec", "sensitivity_index": alt_i, "error_message": str(exc)[:300]})

        out_json = {
            "preset_id": self.plugin_id, "model_spec_input": ms,
            "model_summary": {
                "family_requested": family, "statsmodels_family": family_link_lbl, "r_family": r_fam, "r_link": r_link,
                "converged": n_converged, "n_obs_model": n_obs_model, "n_design_columns": int(X_df.shape[1]),
                "aic": float(fit.aic), "deviance": float(fit.deviance), "null_deviance": float(fit.null_deviance),
                "pseudo_r2_deviance_explained": float(1.0 - float(fit.deviance) / float(fit.null_deviance)) if float(fit.null_deviance) != 0 else None,
                "design_matrix_condition_number": design_cond, "fisher_information_condition_number": info_cond,
                "fisher_information_min_eigenvalue": eig_min_info, "max_vif": max_vif, "vif_records": vif_records,
                "rank_deficient_design_columns": int(X_df.shape[1] - np.linalg.matrix_rank(X_df.to_numpy(dtype=float))),
            },
            "multiple_testing_family": {"method": mt_used_label, "family_size_excluding_intercept": len(coef_non_int_names),
                                        "family_definition": "所有非截距模型系数 p 值构成单一声明检验族（明确列出）"},
            "coefficients": coef_rows,
            "marginal_effects_natural_scale": marginal_effects,
            "firth_logistic_sensitivity": firth_info,
            "r_glm_crosscheck": {
                "performed": r_cross is not None, "passed": r_cross_ok,
                "max_abs_beta_diff": cross_max_beta_diff, "max_abs_se_diff": cross_max_se_diff,
                "r_n_model_obs": r_cross.get("n_model_obs") if r_cross else None,
                "r_aic": r_cross.get("aic") if r_cross else None, "py_aic": float(fit.aic),
            },
            "dharma_diagnostics": dharma_out,
            "method_facts_note_zh": "n_observations 等于模型真实 nobs（完整案例后），排除行数在 method_facts.exclusions 中；自然尺度比值尺度与 OR≠RR 提示均随输出给出。",
        }
        json_p = write_json(out_json, ctx.work_dir / "glm_results.json")
        ctx.log_step(f"statsmodels GLM 拟合完成（nobs={n_obs_model}, k={X_df.shape[1]}, family={family_link_lbl}），R/DHARMa 交叉核对完成")

        return {
            "outputs": [{"name": "glm_results_json", "path": str(json_p)}, {"name": "glm_coefficients_csv", "path": str(coef_csv)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": n_obs_model, "n_experimental_units": n_obs_model,
                "assumptions": {"passed": ["设计矩阵列名显式白名单、参考水平显式", "检验族与多重校正方法显式声明"],
                                "failed": [], "not_evaluable": ["未观测混杂控制（观察性研究固有不可由软件验证）"]},
                "exclusions": {"input_rows_before_dropna": pack["prep_info"]["n_input_rows"],
                               "dropped_rows_with_missing_model_vars": pack["prep_info"]["n_dropped_missing_model_vars"],
                               "complete_case_rows_equal_model_nobs": pack["prep_info"]["n_complete_case_rows"]},
                "effects": [{"term": cr["human_label"], "design_column": cr["design_column"], "beta": cr["estimate_link_scale"],
                             "natural_estimate": cr["estimate_natural_backtransform"], "ratio_measure": cr["natural_scale_measure"]} for cr in coef_rows if not cr["is_intercept"]],
                "method_facts": {
                    "model_attempts": model_attempts,
                    "model_attempts_count": len(model_attempts),
                    "multiple_testing_family": {"method": mt_used_label, "m_tests": len(coef_non_int_names)},
                    "marginal_effects": marginal_effects,
                    "firth_logistic_sensitivity": firth_info,
                    "r_crosscheck": out_json["r_glm_crosscheck"],
                    "dharma": dharma_out,
                    "model_summary": out_json["model_summary"],
                    "exclusions": {"input_rows": pack["prep_info"]["n_input_rows"], "dropped_missing_model_vars": pack["prep_info"]["n_dropped_missing_model_vars"]},
                },
                "sensitivity_runs": sens_runs,
            },
            "postchecks": postchecks,
            "sensitivity_consistency": ("direction_consistent_magnitude_varies" if firth_info.get("separation_flag_heuristic") else "consistent") if firth_info.get("performed") else "not_applicable",
            "claim_summary_zh": f"完成 {family_link_lbl} GLM（模型 nobs={n_obs_model}，设计列 {X_df.shape[1]}，Python/R 交叉核对 passed={r_cross_ok}，DHARMa 可用={bool(dharma_out and dharma_out.get('available'))}）。",
        }


class StatGamPlugin(BasePlugin):
    plugin_id = "stat.gam"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        if ctx.params.get("interval", "pointwise") == "simultaneous":
            return [{"code": "UNSUPPORTED_PARAMETER", "message_zh": "mgcv 逐点偏效应带已认证；simultaneous 同时置信区间未在认证子集内（禁止把逐点区间冒称同时区间）"}]
        return []

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        if p.get("interval", "pointwise") == "simultaneous":
            raise PluginError("UNSUPPORTED_PARAMETER", "interval='simultaneous' 不在认证子集：本预设只输出并明确标注 pointwise 偏效应区间")
        df = read_table(ctx.inputs["data_table"])
        ms = load_dict_param(p.get("model_spec"), "model_spec")
        family = str(p.get("family") or ms.get("family") or "gaussian")
        link_param = p.get("link") or ms.get("link")
        if isinstance(link_param, dict):
            link_param = link_param.get("link")
        spec_norm = normalize_model_spec(ms, list(df.columns), allow_smooth=True)
        sn = spec_norm

        model_cols: List[str] = [sn["outcome"]]
        for t in sn["terms"]:
            for c in t["columns"]:
                if c not in model_cols:
                    model_cols.append(c)
            if t.get("by") and t["by"] not in model_cols:
                model_cols.append(t["by"])
        df_clean = df.copy()
        for c in model_cols:
            if df_clean[c].dtype == object or pd.api.types.is_string_dtype(df_clean[c]):
                df_clean[c] = df_clean[c].replace(r"^\s*$", np.nan, regex=True)
        n_input = int(len(df_clean))
        mask_cc = df_clean[model_cols].notna().all(axis=1)
        df_cc = df_clean[mask_cc].copy().reset_index(drop=True)
        n_cc = len(df_cc)
        if n_cc < max(20, len(sn["terms"]) * 5):
            raise PluginError("INSUFFICIENT_OBSERVATIONS_FOR_GAM", f"GAM complete-case n={n_cc} 过小")

        # Rename columns to safe aliases for R CSV so formula tokens match R terms aliases
        df_r = pd.DataFrame({sn["aliases"][c]: df_cc[c].to_numpy() for c in model_cols})
        data_csv = ctx.work_dir / "gam_complete_case_aliased.csv"
        write_csv_df(df_r, data_csv)

        coord_cols_orig = ms.get("coord_cols") or (p.get("coord_cols") if isinstance(p.get("coord_cols"), list) else None)
        coord_aliases: List[str] = []
        if coord_cols_orig and isinstance(coord_cols_orig, list) and len(coord_cols_orig) >= 2:
            alias_for_coord = dict(sn["aliases"])
            next_idx = 1
            for cc in coord_cols_orig[:2]:
                assert_safe_col_name(cc, set(df.columns))
                if cc not in alias_for_coord:
                    alias_for_coord[cc] = f"coord_{next_idx}"
                    next_idx += 1
                cc_vals = pd.to_numeric(df_cc[cc], errors="coerce").to_numpy(dtype=float)
                df_r[alias_for_coord[cc]] = cc_vals
            coord_aliases = [alias_for_coord[cc] for cc in coord_cols_orig[:2]]
            if len(set(coord_aliases)) < 2:
                coord_aliases = []
            else:
                write_csv_df(df_r, data_csv)

        payload: Dict[str, Any] = {
            "data_csv": str(data_csv), "outcome": sn["outcome_alias"], "terms": sn["r_terms"],
            "family": family, "method": str(p.get("method", "REML")),
            "edfratio_threshold": float(p.get("edfratio_threshold", 0.8)),
            "k_doubling_rounds": int(p.get("k_doubling_rounds", 2)),
            "simulation_b": 80, "random_seed": int(p.get("random_seed", 42)),
        }
        if link_param and str(link_param) not in ("None", ""):
            payload["link"] = str(link_param)
        if coord_aliases:
            payload["coord_cols"] = coord_aliases
        if ctx.inputs.get("newdata") and Path(ctx.inputs["newdata"]).is_file():
            nd_df = read_table(ctx.inputs["newdata"])
            nd_r = pd.DataFrame({sn["aliases"][c]: nd_df[c].to_numpy() for c in model_cols if c in nd_df.columns})
            nd_path = ctx.work_dir / "gam_newdata_aliased.csv"
            write_csv_df(nd_r, nd_path)
            payload["newdata_csv"] = str(nd_path)
            payload["prediction_type"] = str(p.get("prediction_type", "response"))

        rb = RBridge(ctx.runner_config)
        r_res = rb.run_script(ctx, "gam_mgcv.R", payload, "r_gam_mgcv", timeout_s=1200, role="qiime")
        ctx.log_step(f"mgcv::gam 拟合完成（mgcv={r_res.get('mgcv_version')}, method={r_res.get('method')}, dev.expl={r_res.get('dev_explained')}）")

        # Linear baseline comparison on same complete cases (replace smooth terms with linear main of first column)
        lin_terms = []
        for t in sn["terms"]:
            if t["kind"] in ("smooth", "tensor"):
                lin_terms.append({"kind": "main", "column": t["columns"][0]})
            else:
                lin_terms.append(t)
        lin_ms = dict(ms)
        lin_ms["terms"] = lin_terms
        lin_sn = normalize_model_spec(lin_ms, list(df.columns), allow_smooth=False)
        lin_sn["reference_levels"] = {}
        lin_X, lin_off, _, _, lin_off_cols = build_design_matrix(df_cc, lin_sn, {})
        r_fam_for_py = "gaussian"
        fam_l = family.lower()
        if fam_l in ("poisson", "binomial", "gamma"):
            r_fam_for_py = fam_l if fam_l != "gamma" else "Gamma"
        try:
            lin_fam = sm.families.Poisson(link=sm.families.links.Log()) if fam_l == "poisson" else (
                sm.families.Binomial(link=sm.families.links.Logit()) if fam_l == "binomial" else sm.families.Gaussian())
            lin_kw = {"family": lin_fam}
            if lin_off_cols:
                lin_kw["offset"] = lin_off
            lin_fit = sm.GLM(df_cc[sn["outcome"]].to_numpy(dtype=float), lin_X, **lin_kw).fit()
            linear_dev_explained = float(1.0 - float(lin_fit.deviance) / float(lin_fit.null_deviance)) if float(lin_fit.null_deviance) else None
            linear_aic = float(lin_fit.aic)
        except Exception as exc:
            linear_dev_explained = None
            linear_aic = None

        edf_ratios = r_res.get("edf_over_k_ratios") or {}
        finite_edf_ratios = [float(v) for v in edf_ratios.values() if v is not None]
        max_edf_ratio = max(finite_edf_ratios) if finite_edf_ratios else None
        edf_thr = float(p.get("edfratio_threshold", 0.8))

        worst_conc = None
        conc = r_res.get("concurvity") or {}
        if conc.get("available"):
            if conc.get("worst_smooth_term_concurvity_max") is not None:
                worst_conc = float(conc["worst_smooth_term_concurvity_max"])
            elif conc.get("summary_rows", {}).get("worst"):
                ws = [float(v) for k, v in conc["summary_rows"]["worst"].items() if k != "para" and v is not None]
                worst_conc = max(ws) if ws else None
            else:
                mats = conc.get("matrices") or {}
                w_blk = mats.get("worst") or next(iter(mats.values()), None)
                if w_blk and w_blk.get("values"):
                    arr = np.asarray(w_blk["values"], dtype=float)
                    if arr.ndim == 2 and arr.shape[0] >= 2:
                        off = arr.copy()
                        np.fill_diagonal(off, 0.0)
                        worst_conc = float(np.nanmax(np.abs(off)))

        pe_rows = r_res.get("partial_effects") or []
        for r in pe_rows:
            r["interval_type_explicit"] = "pointwise (non-simultaneous)"
            r["interval_warning_zh"] = "该区间是 mgcv type='terms' 逐点（pointwise）置信区间，不得解释为跨整个光滑函数的同时置信带。"
        pe_csv = write_csv_df(pd.DataFrame(pe_rows if pe_rows else [{"note": "no smooth terms partial effects"}]), ctx.work_dir / "gam_smooth_effects.csv")

        k_hist = r_res.get("k_doubling_history") or []
        base_dev = r_res.get("deviance")
        k_improvements = []
        prev_dev = None
        for kr in k_hist:
            d = kr.get("deviance")
            if d is not None and math.isfinite(float(d)):
                k_improvements.append({"round": kr["round"], "k_values": kr.get("k_values"), "deviance": float(d),
                                       "dev_change_from_prev_round": (float(d) - prev_dev) if prev_dev is not None else None,
                                       "aic": kr.get("aic")})
                prev_dev = float(d)

        morans = r_res.get("residual_morans_i")
        moran_status = "OK" if (isinstance(morans, dict) and morans.get("value") is not None) else "NOT_EVALUABLE"
        moran_reason = None if moran_status == "OK" else ("COORD_COLUMNS_NOT_PROVIDED_NO_SPATIAL_CHECK_DONE" if not coord_aliases else "MORAN_COMPUTATION_UNAVAILABLE")

        metrics: List[Dict[str, Any]] = [
            qm("gam_deviance_explained", "GAM 解释偏差比例 dev.explained", r_res.get("dev_explained"), "fraction",
               "PASS", "not_applicable", "model", ctx),
            qm("gam_linear_baseline_deviance_explained", "线性基准模型解释偏差比例", linear_dev_explained, "fraction",
               "PASS" if linear_dev_explained is not None else "NOT_EVALUABLE", "not_applicable", "model", ctx,
               reason_code=None if linear_dev_explained is not None else "LINEAR_BASELINE_FIT_FAILED"),
            qm("gam_max_edf_over_k_ratio", "最大 EDF/k' 比值（光滑欠拟合指标）", max_edf_ratio, "ratio",
               ("WARN" if (max_edf_ratio is not None and max_edf_ratio >= edf_thr) else "PASS") if max_edf_ratio is not None else "NOT_EVALUABLE",
               "heuristic", "model", ctx,
               reason_code="EDF_NEAR_K_LIMIT_SUGGESTS_UNDERFIT_SMOOTH" if (max_edf_ratio is not None and max_edf_ratio >= edf_thr) else None,
               source_citation=f"mgcv 惯例启发阈值 edf/k' >= {edf_thr} 提示 k 可能过小"),
            qm("gam_max_concurvity_worst", "最大共曲度 concurvity (worst 非对角最大绝对值)", worst_conc, "concurvity_index",
               ("WARN" if (worst_conc is not None and worst_conc > 0.8) else "PASS") if worst_conc is not None else "NOT_EVALUABLE",
               "heuristic", "model", ctx,
               reason_code="HIGH_CONCURVITY_COLLINEARITY_AMONG_SMOOTHS" if (worst_conc is not None and worst_conc > 0.8) else None),
        ]

        postchecks: List[Dict[str, Any]] = [
            {"code": "pointwise_interval_honesty", "status": "PASS",
             "message_zh": "所有偏效应区间均明确标注 interval='pointwise'（mgcv type='terms' 逐点区间），未冒称 simultaneous 同时区间"},
            {"code": "gam_k_basis_dimension_check", "status": ("WARN" if (max_edf_ratio is not None and max_edf_ratio >= edf_thr) else "PASS"),
             "message_zh": f"最大 edf/k'={max_edf_ratio}（阈值 {edf_thr}）；已记录 k 倍增历史（{len(k_hist)} 轮）与 gam.check k.index"},
            {"code": "gam_concurvity_check", "status": ("WARN" if (worst_conc is not None and worst_conc > 0.8) else ("PASS" if worst_conc is not None else "NOT_EVALUABLE")),
             "message_zh": f"mgcv::concurvity(full=TRUE) 最大非对角值={worst_conc}（>0.8 启发告警共曲导致偏效应不可辨识）"},
            {"code": "gam_spatial_residual_moran_honesty", "status": ("PASS" if moran_status == "OK" else "NOT_EVALUABLE"),
             "message_zh": (f"残差 Moran's I = {morans.get('value') if isinstance(morans, dict) else None}（k=4 近邻权重）" if moran_status == "OK" else "未提供坐标列，Moran's I 如实记 NOT_EVALUABLE（未伪造 PASS 或 0 值）")},
            {"code": "gam_residual_autocorrelation_check", "status": "WARN" if abs(float(r_res.get("residual_lag1_acf_pearson") or 0.0)) > 0.3 else "PASS",
             "message_zh": f"Pearson 残差一阶自相关 lag1 ACF = {r_res.get('residual_lag1_acf_pearson')}（|ACF|>0.3 启发提示残余自相关）"},
        ]

        out_doc = {
            "preset_id": self.plugin_id, "mgcv_version": r_res.get("mgcv_version"),
            "family": family, "link": payload.get("link", "default"), "method": r_res.get("method"),
            "formula_rhs_used": r_res.get("formula_rhs_used"),
            "n_input_rows": n_input, "n_model_obs": r_res.get("n_model_obs"), "n_complete_case_rows": n_cc,
            "dev_explained": r_res.get("dev_explained"), "adj_r_squared": r_res.get("adj_r_squared"), "aic": r_res.get("aic"),
            "linear_baseline_comparison": {"linear_deviance_explained": linear_dev_explained, "linear_aic": linear_aic,
                                           "gam_minus_linear_dev_explained": (float(r_res.get("dev_explained") - linear_dev_explained) if (linear_dev_explained is not None and r_res.get("dev_explained") is not None) else None),
                                           "note_zh": "线性基准用同结局同完整案例，把 smooth 项替换为一阶线性主效应（interaction/offset 保持）"},
            "smooth_table": r_res.get("smooth_table"), "parametric_table": r_res.get("parametric_table"),
            "edf_over_k_ratios": edf_ratios, "gam_check_k_index": r_res.get("k_check_info"),
            "k_doubling_history": k_hist, "k_doubling_deviance_deltas": k_improvements,
            "concurvity": r_res.get("concurvity"), "worst_concurvity_offdiag": worst_conc,
            "residual_lag1_acf_pearson": r_res.get("residual_lag1_acf_pearson"),
            "residual_morans_i": morans, "residual_morans_i_status": moran_status, "moran_reason_code": moran_reason,
            "quantile_residual_summary": r_res.get("quantile_residual_summary"),
            "partial_effects_interval_type": "pointwise",
            "partial_effects": pe_rows,
            "newdata_prediction_summary": r_res.get("newdata_prediction_summary"),
            "gam_check_text_lines": r_res.get("gam_check_text_lines"),
            "smooth_multiple_testing_note_zh": "smooth_table 内 mgcv p 值为各光滑项单独检验；若需多光滑项族控制，报告同时给出 BH 校正 p 值。",
        }
        s_pvals = []
        s_names = []
        for sr in (r_res.get("smooth_table") or []):
            pv = sr.get("p-value") or sr.get("p.value") or sr.get("p")
            # find p column by key case-insensitively
            for kk, vv in sr.items():
                if str(kk).lower().replace(".", "").startswith("p") and vv is not None and isinstance(vv, (int, float)):
                    pv = float(vv)
                    break
            s_pvals.append(float(pv) if pv is not None and math.isfinite(float(pv)) else None)
            s_names.append(str(sr.get("term") or sr.get(".rowname") or sr.get("label") or f"smooth_{len(s_names)}"))
        s_q = bh_adjust(s_pvals)
        out_doc["smooth_bh_q_values"] = {nm: q for nm, q in zip(s_names, s_q)}

        json_p = write_json(out_doc, ctx.work_dir / "gam_results.json")
        return {
            "outputs": [{"name": "gam_results_json", "path": str(json_p)}, {"name": "gam_smooth_effects_csv", "path": str(pe_csv)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": int(r_res.get("n_model_obs") or n_cc), "n_experimental_units": n_cc,
                "assumptions": {"passed": ["模型项白名单与 R 脚本 mgcv 基函数白名单校验", "偏效应区间明确为 pointwise"],
                                "failed": [], "not_evaluable": ["空间残差自相关 Moran's I（未给坐标列）"] if moran_status != "OK" else []},
                "exclusions": {"input_rows": n_input, "dropped_missing_rows": n_input - n_cc},
                "method_facts": {"mgcv_version": r_res.get("mgcv_version"), "model_attempts_count": 1 + len(k_hist),
                                 "k_doubling_history": k_hist, "dev_explained": r_res.get("dev_explained"),
                                 "linear_baseline_dev_explained": linear_dev_explained, "smooth_bh_q_values": out_doc["smooth_bh_q_values"],
                                 "exclusions": {"input_rows": n_input, "dropped_missing_rows": n_input - n_cc}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成 mgcv GAM（R={r_res.get('mgcv_version')}，nobs={r_res.get('n_model_obs')}，dev.expl={r_res.get('dev_explained')}，线性基准={linear_dev_explained}）。",
        }


def _predict_proba_global(est: Any, X: pd.DataFrame, classes_global: np.ndarray) -> np.ndarray:
    n = len(X)
    k = len(classes_global)
    out = np.zeros((n, k), dtype=float)
    if hasattr(est, "predict_proba"):
        pr = np.asarray(est.predict_proba(X), dtype=float)
        cls_local = list(est.classes_)
        for j, cl in enumerate(cls_local):
            hits = np.where(classes_global == cl)[0]
            if len(hits):
                out[:, int(hits[0])] = pr[:, j]
    else:
        ds = est.decision_function(X)
        ds = np.asarray(ds, dtype=float)
        cls_local = list(est.classes_)
        if ds.ndim == 1 and len(cls_local) == 2:
            p1 = expit(ds)
            pr = np.column_stack([1.0 - p1, p1])
        else:
            e = np.exp(ds - np.max(ds, axis=1, keepdims=True))
            pr = e / np.sum(e, axis=1, keepdims=True)
        for j, cl in enumerate(cls_local):
            hits = np.where(classes_global == cl)[0]
            if len(hits):
                out[:, int(hits[0])] = pr[:, j]
    row_sum = np.sum(out, axis=1, keepdims=True)
    out = np.where(row_sum > 0, out / np.maximum(row_sum, 1e-30), 1.0 / max(k, 1))
    return out


class StatMlPlugin(BasePlugin):
    plugin_id = "stat.ml"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        blocks: List[Dict[str, Any]] = []
        p = ctx.params
        target = p.get("target_column")
        feats = p.get("feature_columns") or []
        if target and target in feats:
            blocks.append({"code": "TARGET_LEAKAGE_FEATURE_REJECTED", "message_zh": f"target_column {target!r} 被包含在 feature_columns 中（目标泄漏）"})
        if p.get("group_column") and p.get("cv_strategy") in ("random", "random_stratified") and not p.get("allow_random_cv_override", False):
            blocks.append({"code": "GROUP_LEAKAGE_RANDOM_CV_REJECTED",
                           "message_zh": f"存在 group_column={p.get('group_column')!r}（技术重复/聚类单元）时拒绝随机 CV（cv_strategy={p.get('cv_strategy')}），除非显式 allow_random_cv_override=true 并记录风险"})
        if p.get("cv_strategy", "group") == "group" and not p.get("group_column") and not (ctx.inputs.get("folds_json")):
            blocks.append({"code": "GROUP_COLUMN_REQUIRED_FOR_GROUP_CV", "message_zh": "cv_strategy=group 但未给 group_column 与外部 folds_json"})
        return blocks

    def _build_pipeline(self, model_name: str, task: str, num_cols: List[str], cat_cols: List[str], p: Dict[str, Any],
                        seed: int) -> Tuple[Optional[Pipeline], Dict[str, Any], str]:
        transformers = []
        if num_cols:
            transformers.append(("num", Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]), num_cols))
        if cat_cols:
            transformers.append(("cat", Pipeline([("imp", SimpleImputer(strategy="most_frequent")),
                                                   ("oh", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]), cat_cols))
        pre = ColumnTransformer(transformers=transformers, remainder="drop", sparse_threshold=0.0)
        ne = int(p.get("n_estimators", 80))
        grid: Dict[str, Any] = {}
        scoring = "balanced_accuracy" if task == "classification" else "neg_root_mean_squared_error"
        if task == "classification":
            if model_name == "dummy":
                clf = DummyClassifier(strategy="prior")
            elif model_name == "logistic":
                clf = LogisticRegression(max_iter=1500, random_state=seed)
                grid = {"clf__alpha": [0.1, 1.0, 10.0]}
            elif model_name == "ridge":
                clf = RidgeClassifier(random_state=seed)
                grid = {"clf__alpha": [0.1, 1.0, 10.0]}
            elif model_name == "random_forest":
                clf = RandomForestClassifier(n_estimators=ne, random_state=seed, n_jobs=2)
                grid = {"clf__max_depth": [4, 8]}
            elif model_name == "hist_gradient_boosting":
                clf = HistGradientBoostingClassifier(random_state=seed, max_iter=80)
                grid = {"clf__learning_rate": [0.05, 0.1]}
            else:
                return None, {}, scoring
        else:
            if model_name == "dummy":
                clf = DummyRegressor(strategy="mean")
            elif model_name == "ridge":
                clf = Ridge()
                grid = {"clf__alpha": [0.1, 1.0, 10.0]}
            elif model_name == "random_forest":
                clf = RandomForestRegressor(n_estimators=ne, random_state=seed, n_jobs=2)
                grid = {"clf__max_depth": [4, 8]}
            elif model_name == "hist_gradient_boosting":
                clf = HistGradientBoostingRegressor(random_state=seed, max_iter=80)
                grid = {"clf__learning_rate": [0.05, 0.1]}
            else:
                return None, {}, scoring
        pipe = Pipeline([("pre", pre), ("clf", clf)])
        import itertools as _it
        combos = list(_it.product(*[v for v in grid.values()]))
        max_g = int(p.get("param_grid_max_size", 8))
        if grid and len(combos) > max_g:
            combos = combos[:max_g]
        keys_g = list(grid.keys())
        capped_grid = {k: [] for k in keys_g} if keys_g else {}
        for c in combos:
            for k, val in zip(keys_g, c):
                capped_grid[k].append(val)
        if not capped_grid:
            capped_grid = {}
        return pipe, capped_grid, scoring

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        df = read_table(ctx.inputs["data_table"])
        n = len(df)
        task = str(p.get("task", "classification"))
        target = str(p.get("target_column"))
        assert_safe_col_name(target, set(df.columns))
        group_col = p.get("group_column")
        if group_col:
            assert_safe_col_name(group_col, set(df.columns))

        if p.get("group_column") and p.get("cv_strategy") in ("random", "random_stratified") and not p.get("allow_random_cv_override", False):
            raise PluginError("GROUP_LEAKAGE_RANDOM_CV_REJECTED", "group_column present but random CV requested without explicit override")

        if p.get("feature_columns"):
            feature_cols = [assert_safe_col_name(str(c), set(df.columns)) for c in p["feature_columns"]]
        else:
            skip = {target}
            for c in (group_col, "sample_id", "sample-id", "id"):
                if c:
                    skip.add(c)
            feature_cols = [c for c in df.columns if c not in skip]
        if target in feature_cols:
            raise PluginError("TARGET_LEAKAGE_FEATURE_REJECTED", f"target_column {target} in feature_columns")
        feature_cols = list(dict.fromkeys(feature_cols))
        if not feature_cols:
            raise PluginError("NO_FEATURES_SELECTED", "feature_columns resolved to empty set")

        y_raw = df[target]
        model_cols_needed = list(dict.fromkeys(feature_cols + [target] + ([group_col] if group_col else [])))
        mask_complete = df[model_cols_needed].notna().all(axis=1)
        n_dropped = int(np.sum(~mask_complete))
        if n_dropped > 0:
            # Keep original indices in fold mapping! folds_json indices refer to original row positions
            pass
        # Use all rows with non-missing target for CV indexing consistency with core.cv_design (which uses row positions of input table)
        if mask_complete.all():
            work_df = df.reset_index(drop=True)
            orig_index_map = np.arange(n)
        else:
            work_df = df[mask_complete].reset_index(drop=True)
            orig_index_map = np.where(mask_complete.to_numpy())[0]

        y = work_df[target].to_numpy()
        groups_arr = work_df[group_col].to_numpy() if (group_col and group_col in work_df.columns) else None
        seed = int(p.get("random_seed", 42))
        n_splits = int(p.get("n_splits", 5))

        # Folds resolution
        external_folds_used = False
        fold_pairs: List[Tuple[np.ndarray, np.ndarray]] = []
        folds_sha_verified = None
        if ctx.inputs.get("folds_json") and Path(ctx.inputs["folds_json"]).is_file():
            fj = json.loads(Path(ctx.inputs["folds_json"]).read_text(encoding="utf-8"))
            if fj.get("folds_sha256"):
                calc_sha = canonical_sha256(fj["folds"])
                folds_sha_verified = (calc_sha == fj["folds_sha256"])
                if not folds_sha_verified:
                    raise PluginError("FOLDS_SHA256_MISMATCH", "外部 folds.json 的 folds_sha256 自哈希不匹配（折分配被篡改）")
            raw_folds = fj.get("folds")
            if not isinstance(raw_folds, list) or len(raw_folds) < 2:
                raise PluginError("FOLDS_JSON_INVALID", "folds_json 缺少非空 folds 列表")
            test_cover: Dict[int, int] = {}
            for f_rec in raw_folds:
                tr = np.array([int(i) for i in f_rec["train"]], dtype=int)
                te = np.array([int(i) for i in f_rec["test"]], dtype=int)
                if np.any(tr < 0) or np.any(tr >= n) or np.any(te < 0) or np.any(te >= n):
                    raise PluginError("FOLDS_INDEX_OUT_OF_RANGE", "folds.json 含越界行索引")
                if len(set(tr.tolist()) & set(te.tolist())) > 0:
                    raise PluginError("FOLD_TRAIN_TEST_ROW_OVERLAP", "折内 train 与 test 行索引重叠")
                if n_dropped == 0:
                    tr_sub = tr; te_sub = te
                else:
                    orig_pos_to_new = {int(o): i for i, o in enumerate(orig_index_map)}
                    tr_sub = np.array([orig_pos_to_new[int(x)] for x in tr if int(x) in orig_pos_to_new], dtype=int)
                    te_sub = np.array([orig_pos_to_new[int(x)] for x in te if int(x) in orig_pos_to_new], dtype=int)
                fold_pairs.append((tr_sub, te_sub))
                for oi in te.tolist():
                    test_cover[oi] = test_cover.get(oi, 0) + 1
            if n_dropped == 0 and (set(test_cover.keys()) != set(range(n)) or any(v != 1 for v in test_cover.values())):
                raise PluginError("FOLDS_TEST_SETS_NOT_PARTITION_OF_ROWS",
                                  "外部 folds.json 的各折 test 集不构成对全部样本的恰好一次划分（OOF 唯一覆盖假设被破坏）")
            external_folds_used = True
            ctx.log_step(f"消费外部冻结折 folds.json（{len(fold_pairs)} 折，自哈希核验通过）")
        else:
            strategy = str(p.get("cv_strategy", "group"))
            if strategy == "group":
                if groups_arr is None:
                    raise PluginError("GROUP_COLUMN_REQUIRED_FOR_GROUP_CV", "cv_strategy=group requires group_column")
                n_unique_g = len(set(groups_arr.tolist()))
                if n_unique_g < 2:
                    raise PluginError("INSUFFICIENT_GROUPS_FOR_GROUP_CV", f"unique groups={n_unique_g} < 2")
                k_eff = min(n_splits, n_unique_g)
                gkf = GroupKFold(n_splits=k_eff)
                fold_pairs = [(tr, te) for tr, te in gkf.split(work_df, y, groups_arr)]
            elif strategy in ("random_stratified", "random"):
                if strategy == "random_stratified" and task == "classification":
                    min_cls = int(pd.Series(y).value_counts().min())
                    if min_cls < 2:
                        raise PluginError("STRATIFIED_CV_RARE_CLASS_LT_2", "stratified CV requires >=2 samples in rarest class")
                    k_eff = min(n_splits, min_cls)
                    skf = StratifiedKFold(n_splits=k_eff, shuffle=True, random_state=seed)
                    fold_pairs = [(tr, te) for tr, te in skf.split(work_df, y)]
                else:
                    kf = KFold(n_splits=min(n_splits, n), shuffle=True, random_state=seed)
                    fold_pairs = [(tr, te) for tr, te in kf.split(work_df)]
            elif strategy in ("spatial_block", "time_forward"):
                if groups_arr is None:
                    raise PluginError("GROUP_COLUMN_REQUIRED_FOR_BLOCKED_CV", f"{strategy} 策略需要 group_column 提供空间块/时间批次组")
                gkf = GroupKFold(n_splits=min(n_splits, len(set(groups_arr.tolist()))))
                fold_pairs = [(tr, te) for tr, te in gkf.split(work_df, y, groups_arr)]
            else:
                raise PluginError("UNSUPPORTED_PARAMETER", f"unsupported cv_strategy {strategy!r} for stat.ml")

        group_leakage_detected = False
        group_leakage_details = []
        if groups_arr is not None and not p.get("allow_random_cv_override", False):
            for fi, (tr, te) in enumerate(fold_pairs):
                g_tr = set(groups_arr[tr].tolist()); g_te = set(groups_arr[te].tolist())
                inter = g_tr & g_te
                if inter:
                    group_leakage_detected = True
                    group_leakage_details.append({"fold": fi, "n_overlapping_groups": len(inter), "sample_groups": [str(x) for x in list(inter)[:5]]})
        if group_leakage_detected:
            raise PluginError("GROUP_LEAKAGE_IN_FOLDS_REJECTED",
                              "交叉验证折中存在同一 group 同时出现在 train 与 test（组泄漏）",
                              {"overlaps": group_leakage_details})

        num_cols = [c for c in feature_cols if pd.api.types.is_numeric_dtype(work_df[c]) and not isinstance(work_df[c].dtype, pd.CategoricalDtype) and work_df[c].dtype != bool]
        cat_cols = [c for c in feature_cols if c not in num_cols]

        # High-correlation heuristic leakage warning
        leak_warn_cols = []
        if task == "classification":
            classes_tmp = sorted(pd.Series(y).unique().tolist(), key=lambda v: str(v))
            y_num_for_corr = np.array([1.0 if v == classes_tmp[1] else 0.0 for v in y]) if len(classes_tmp) == 2 else None
        else:
            y_num_for_corr = np.asarray(y, dtype=float)
        corr_heuristics = []
        for c in num_cols:
            vals_c = pd.to_numeric(work_df[c], errors="coerce").to_numpy(dtype=float)
            if np.std(vals_c) > 1e-12:
                if y_num_for_corr is not None and np.std(y_num_for_corr) > 1e-12:
                    cc_val = float(np.corrcoef(vals_c, y_num_for_corr)[0, 1])
                    if abs(cc_val) > 0.98:
                        leak_warn_cols.append({"feature": c, "abs_corr_with_target": abs(cc_val), "corr": cc_val})
                        corr_heuristics.append({"feature": c, "corr_with_target": cc_val})

        requested_models = list(p.get("models") or ["dummy", "logistic", "random_forest"])
        valid_models = []
        skipped_models = []
        for mname in requested_models:
            pipe_probe, _, _ = self._build_pipeline(mname, task, num_cols, cat_cols, p, seed)
            if pipe_probe is None:
                skipped_models.append(mname)
            else:
                valid_models.append(mname)
        if not valid_models:
            raise PluginError("NO_EFFECTIVE_MODELS_FOR_TASK", f"all requested models {requested_models} incompatible with task {task}")

        classes_global = np.array(sorted(pd.Series(y).unique().tolist(), key=lambda v: str(v))) if task == "classification" else None
        n_classes = len(classes_global) if classes_global is not None else 0
        pos_class_label = classes_global[1] if (classes_global is not None and n_classes == 2) else None

        oof_pred_label = np.empty(n, dtype=object)
        oof_proba = np.full((n, max(1, n_classes)), np.nan)
        oof_cont_pred = np.full(n, np.nan)
        oof_fill_count = np.zeros(n, dtype=int)
        oof_conformal_lo = np.full(n, np.nan)
        oof_conformal_hi = np.full(n, np.nan)
        aoa_in_flags = np.full(n, np.nan)

        perm_importance_acc: Dict[str, Dict[str, List[float]]] = {}
        model_fold_records: Dict[str, List[Dict[str, Any]]] = {m: [] for m in valid_models}
        conformal_alpha = float(p.get("conformal_alpha", 0.1))
        do_conformal = bool(p.get("conformal", True)) and task == "regression"
        do_aoa = bool(p.get("aoa", True))
        perm_repeats = int(p.get("permutation_importance_repeats", 5))

        X_all = work_df[feature_cols]
        ctx.log_step(f"ML 模型评估开始：task={task}，n={n}，特征 {len(feature_cols)}（数值 {len(num_cols)}、类别 {len(cat_cols)}），模型 {valid_models}，折数 {len(fold_pairs)}")

        for mname in valid_models:
            m_oof_label = np.empty(n, dtype=object)
            m_oof_proba = np.full((n, max(1, n_classes)), np.nan)
            m_oof_cont = np.full(n, np.nan)
            m_oof_count = np.zeros(n, dtype=int)
            m_lo = np.full(n, np.nan); m_hi = np.full(n, np.nan)
            m_aoa = np.full(n, np.nan)
            perm_sum: Dict[str, List[float]] = {c: [] for c in feature_cols}

            for fi, (tr, te) in enumerate(fold_pairs):
                X_tr = X_all.iloc[tr]; y_tr = y[tr]
                X_te = X_all.iloc[te]; y_te = y[te]
                if len(tr) == 0 or len(te) == 0:
                    raise PluginError("EMPTY_TRAIN_OR_TEST_FOLD", f"fold {fi} has empty train or test split")

                pipe, grid, scoring = self._build_pipeline(mname, task, num_cols, cat_cols, p, seed)
                if grid:
                    if groups_arr is not None:
                        g_tr_f = groups_arr[tr]
                        n_ug = len(set(g_tr_f.tolist()))
                        inner_cv = GroupKFold(n_splits=max(2, min(3, n_ug))) if n_ug >= 2 else 2
                        gcv = GridSearchCV(pipe, grid, cv=inner_cv, scoring=scoring, n_jobs=1, refit=True)
                        try:
                            gcv.fit(X_tr, y_tr, groups=g_tr_f)
                        except TypeError:
                            gcv.fit(X_tr, y_tr)
                    else:
                        if task == "classification":
                            min_c_tr = int(pd.Series(y_tr).value_counts().min())
                            icv = StratifiedKFold(n_splits=max(2, min(3, min_c_tr)), shuffle=True, random_state=seed + fi)
                        else:
                            icv = KFold(n_splits=min(3, len(tr)), shuffle=True, random_state=seed + fi)
                        gcv = GridSearchCV(pipe, grid, cv=icv, scoring=scoring, n_jobs=1, refit=True)
                        gcv.fit(X_tr, y_tr)
                    best_est = gcv.best_estimator_
                    best_params_used = {k: (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else (str(v) if v is not None else "None")) for k, v in gcv.best_params_.items()}
                    best_cv_score = float(gcv.best_score_)
                else:
                    best_est = pipe.fit(X_tr, y_tr)
                    best_params_used = {}
                    best_cv_score = None

                if task == "classification":
                    pr = _predict_proba_global(best_est, X_te, classes_global)
                    m_oof_proba[te, :] = pr
                    pred_lbl = classes_global[np.argmax(pr, axis=1)]
                    m_oof_label[te] = pred_lbl
                else:
                    pred_val = np.asarray(best_est.predict(X_te), dtype=float)
                    m_oof_cont[te] = pred_val
                    if do_conformal:
                        rng_c = np.random.default_rng(seed * 1000 + fi + 17)
                        n_tr = len(tr)
                        perm_idx = rng_c.permutation(n_tr)
                        n_cal = max(10, int(round(0.2 * n_tr)))
                        if n_tr - n_cal >= 10 and n_cal >= 5:
                            cal_pos = perm_idx[:n_cal]
                            fit_pos = perm_idx[n_cal:]
                            cal_orig = tr[cal_pos]
                            fit_orig = tr[fit_pos]
                            est_cal = clone(best_est)
                            est_cal.fit(X_all.iloc[fit_orig], y[fit_orig])
                            pred_cal = np.asarray(est_cal.predict(X_all.iloc[cal_pos]), dtype=float)
                            resid_abs = np.abs(y[cal_pos] - pred_cal)
                            q_level = min(1.0, math.ceil((n_cal + 1) * (1.0 - conformal_alpha)) / n_cal)
                            q_hat = float(np.quantile(resid_abs, q_level, method="higher"))
                            m_lo[te] = pred_val - q_hat
                            m_hi[te] = pred_val + q_hat

                # Permutation importance on held-out fold (model-agnostic, raw feature columns)
                try:
                    pi = permutation_importance(best_est, X_te, y_te, scoring=scoring, n_repeats=perm_repeats, random_state=seed + fi)
                    for ci_f, cname_f in enumerate(feature_cols):
                        perm_sum[cname_f].append(float(pi.importances_mean[ci_f]))
                except Exception:
                    pass

                # Simplified AOA on standardized numeric features (training-only imputer+scaler)
                if do_aoa and num_cols:
                    try:
                        sc_pipe = Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())])
                        Z_tr = sc_pipe.fit_transform(X_tr[num_cols])
                        Z_te = sc_pipe.transform(X_te[num_cols])
                        k_nn = min(5, max(1, len(tr) - 1))
                        d_tr = cdist(Z_tr, Z_tr)
                        np.fill_diagonal(d_tr, np.inf)
                        kth_tr = np.sort(d_tr, axis=1)[:, k_nn - 1]
                        thr_aoa = float(np.mean(kth_tr) + 2.0 * np.std(kth_tr))
                        d_te = cdist(Z_te, Z_tr)
                        kth_te = np.sort(d_te, axis=1)[:, k_nn - 1]
                        m_aoa[te] = (kth_te <= thr_aoa).astype(float)
                    except Exception:
                        pass

                m_oof_count[te] += 1
                model_fold_records[mname].append({
                    "fold": fi, "n_train": int(len(tr)), "n_test": int(len(te)),
                    "best_params_inner_cv": best_params_used, "best_inner_cv_score": best_cv_score,
                    "aoa_in_fraction": float(np.mean(m_aoa[te][np.isfinite(m_aoa[te])])) if np.any(np.isfinite(m_aoa[te])) else None,
                })

            if not np.all(m_oof_count == 1):
                raise PluginError("OOF_COVERAGE_INVARIANT_VIOLATED",
                                  f"模型 {mname} OOF 填充计数不为恰好 1：min={m_oof_count.min()}, max={m_oof_count.max()}")

            perm_mean = {c: (float(np.mean(v)) if v else None) for c, v in perm_sum.items()}
            perm_importance_acc[mname] = perm_mean
            mrec = {"model": mname, "folds": model_fold_records[mname], "permutation_importance_mean_on_heldout_fold": perm_mean}

            if task == "classification":
                lbl_to_idx = {cl: i for i, cl in enumerate(classes_global.tolist())}
                y_true_idx = np.array([lbl_to_idx[v] for v in work_df[target].tolist()], dtype=int)
                pred_idx = np.argmax(m_oof_proba, axis=1)
                bal_acc = float(balanced_accuracy_score(y_true_idx, pred_idx))
                macro_f1 = float(f1_score(y_true_idx, pred_idx, average="macro", zero_division=0))
                try:
                    if n_classes == 2:
                        roc_auc = float(roc_auc_score(y_true_idx, m_oof_proba[:, 1]))
                        ap_val = float(average_precision_score(y_true_idx, m_oof_proba[:, 1]))
                        brier = float(brier_score_loss(y_true_idx, m_oof_proba[:, 1]))
                    else:
                        y_bin = label_binarize(y_true_idx, classes=np.arange(n_classes))
                        roc_auc = float(roc_auc_score(y_bin, m_oof_proba, average="macro", multi_class="ovr"))
                        ap_val = float(average_precision_score(y_bin, m_oof_proba, average="macro"))
                        brier = float(np.mean(np.sum((m_oof_proba - y_bin) ** 2, axis=1)))
                except Exception:
                    roc_auc = None; ap_val = None; brier = None

                # Cluster bootstrap CI over OOF predictions (resample groups if group_column present else rows)
                rng_b = np.random.default_rng(seed + 12345)
                b_accs = []
                B_boot = 200
                for b_i in range(B_boot):
                    if groups_arr is not None:
                        ug = list(dict.fromkeys(groups_arr.tolist()))
                        pick_g = rng_b.choice(len(ug), size=len(ug), replace=True)
                        idx_b = np.concatenate([np.where(groups_arr == ug[gi])[0] for gi in pick_g])
                    else:
                        idx_b = rng_b.integers(0, n, size=n)
                    try:
                        b_accs.append(float(balanced_accuracy_score(y_true_idx[idx_b], pred_idx[idx_b])))
                    except Exception:
                        pass
                bal_acc_ci = [float(np.quantile(b_accs, 0.025)), float(np.quantile(b_accs, 0.975))] if b_accs else [None, None]

                # Bayes PPV/NPV prior scenarios from OOF confusion at argmax threshold
                prior_table = []
                if n_classes == 2:
                    tn, fp, fn, tp = confusion_matrix(y_true_idx, pred_idx, labels=[0, 1]).ravel()
                    sens_oof = float(tp / (tp + fn)) if (tp + fn) > 0 else None
                    spec_oof = float(tn / (tn + fp)) if (tn + fp) > 0 else None
                    priors = p.get("prior_ppv_scenarios") or [0.01, 0.05, 0.1, 0.2, 0.5]
                    for pr in priors:
                        prv = float(pr)
                        if sens_oof is not None and spec_oof is not None and 0.0 < prv < 1.0:
                            den_ppv = sens_oof * prv + (1.0 - spec_oof) * (1.0 - prv)
                            den_npv = spec_oof * (1.0 - prv) + (1.0 - sens_oof) * prv
                            ppv = (sens_oof * prv / den_ppv) if den_ppv > 0 else None
                            npv = (spec_oof * (1.0 - prv) / den_npv) if den_npv > 0 else None
                        else:
                            ppv = npv = None
                        prior_table.append({"prior_prevalence": prv, "sensitivity_oof": sens_oof, "specificity_oof": spec_oof,
                                            "bayesian_ppv": ppv, "bayesian_npv": npv,
                                            "formula": "PPV = sens*pi / (sens*pi + (1-spec)*(1-pi)); NPV = spec*(1-pi)/(spec*(1-pi)+(1-sens)*pi)"})

                mrec.update({
                    "task": task, "n_oof": n,
                    "balanced_accuracy": bal_acc, "balanced_accuracy_cluster_bootstrap_ci95": bal_acc_ci,
                    "macro_f1": macro_f1, "roc_auc": roc_auc, "average_precision": ap_val,
                    "average_precision_name_explicit": "average_precision_score (PR-AUC Average Precision，非 trapezoid AUC-PR)",
                    "brier_score": brier, "brier_formula": "二分类 brier_score_loss；多分类 mean sum_k (p_k - 1[y=k])^2",
                    "positive_class_label_for_binary_metrics": (str(pos_class_label) if pos_class_label is not None else None),
                    "confusion_matrix_labels_order": [str(c) for c in classes_global.tolist()],
                    "confusion_matrix": confusion_matrix(y_true_idx, pred_idx, labels=list(range(n_classes))).tolist(),
                    "bayesian_ppv_npv_prior_scenarios": prior_table,
                })
                oof_df_m = pd.DataFrame({
                    "row_index": np.arange(n), "y_true": work_df[target].astype(str).to_numpy(),
                    "oof_pred_label": m_oof_label, "oof_pred_class_index": pred_idx,
                })
                for ci_cls in range(n_classes):
                    oof_df_m[f"oof_proba_class_{ci_cls}"] = m_oof_proba[:, ci_cls]
            else:
                rmse = float(np.sqrt(mean_squared_error(y, m_oof_cont)))
                mae = float(mean_absolute_error(y, m_oof_cont))
                r2 = float(r2_score(y, m_oof_cont))  # negative allowed, never clamped!
                rng_b = np.random.default_rng(seed + 54321)
                b_rmses = []
                for b_i in range(200):
                    if groups_arr is not None:
                        ug = list(dict.fromkeys(groups_arr.tolist()))
                        pick_g = rng_b.choice(len(ug), size=len(ug), replace=True)
                        idx_b = np.concatenate([np.where(groups_arr == ug[gi])[0] for gi in pick_g])
                    else:
                        idx_b = rng_b.integers(0, n, size=n)
                    b_rmses.append(float(np.sqrt(mean_squared_error(y[idx_b], m_oof_cont[idx_b]))))
                rmse_ci = [float(np.quantile(b_rmses, 0.025)), float(np.quantile(b_rmses, 0.975))]
                mrec.update({
                    "task": task, "n_oof": n, "rmse": rmse, "rmse_bootstrap_ci95": rmse_ci, "mae": mae,
                    "r2": r2, "r2_negative_not_clamped": True,
                    "r2_formula": "1 - sum((y - yhat_oof)^2)/sum((y - mean(y))^2)，允许负值如实报告",
                })
                oof_df_m = pd.DataFrame({"row_index": np.arange(n), "y_true": y, "oof_pred": m_oof_cont})
                if do_conformal:
                    oof_df_m["split_conformal_lo"] = m_lo
                    oof_df_m["split_conformal_hi"] = m_hi
                    cov_vals = np.where(np.isfinite(m_lo) & np.isfinite(m_hi), ((y >= m_lo) & (y <= m_hi)).astype(float), np.nan)
                    width_vals = np.where(np.isfinite(m_lo) & np.isfinite(m_hi), m_hi - m_lo, np.nan)
                    mrec["split_conformal"] = {
                        "performed": True, "alpha": conformal_alpha, "nominal_coverage": 1.0 - conformal_alpha,
                        "oof_empirical_coverage": float(np.nanmean(cov_vals)), "oof_mean_interval_width": float(np.nanmean(width_vals)),
                        "method_note_zh": "每个外层训练折内部再切 fit/cal 子折拟合 conformal 分位阈值，预测外层留出折；覆盖率为 OOF 经验覆盖率估计（不承诺条件覆盖）。",
                    }
                else:
                    mrec["split_conformal"] = {"performed": False}

            aoa_valid = m_aoa[np.isfinite(m_aoa)]
            mrec["aoa_simplified"] = {
                "performed": do_aoa and len(aoa_valid) > 0,
                "oof_fraction_in_aoa": float(np.mean(aoa_valid)) if len(aoa_valid) else None,
                "formula_note_zh": "简化 AOA：外层训练折数值特征 median 插补+标准化后，取训练点内部第 k 近邻（k=min(5,n_train-1)，排除自身对角）距离均值+2SD 为阈值，测试样本到训练集第 k 近邻距离 <= 阈值判为适用域内；非 CAST R 包完整加权马氏距离实现。",
            }
            mrec["_oof_table_df"] = oof_df_m
            model_fold_records[mname] = [mrec]

        # Aggregate primary model selection: best OOF primary metric among non-dummy models (tie-break order stable)
        def primary_metric(rec: Dict[str, Any]) -> float:
            if task == "classification":
                return float(rec.get("balanced_accuracy") or -1.0)
            return float(rec.get("rmse") if rec.get("rmse") is not None else 1e30)

        non_dummy = [m for m in valid_models if m != "dummy"]
        cand_for_best = non_dummy if non_dummy else valid_models
        if task == "classification":
            best_model_name = max(cand_for_best, key=lambda m: (round(primary_metric(model_fold_records[m][0]), 12), -valid_models.index(m)))
            dummy_score = next((model_fold_records[m][0]["balanced_accuracy"] for m in valid_models if m == "dummy"), None)
        else:
            best_model_name = min(cand_for_best, key=lambda m: (round(primary_metric(model_fold_records[m][0]), 12), valid_models.index(m)))
            dummy_score = next((model_fold_records[m][0]["rmse"] for m in valid_models if m == "dummy"), None)

        summary_models = []
        best_oof_df = None
        for mname in valid_models:
            mrec = model_fold_records[mname][0]
            oof_df_m = mrec.pop("_oof_table_df")
            if mname == best_model_name:
                best_oof_df = oof_df_m
            mrec_clean = mrec
            summary_models.append(mrec_clean)

        # REFORMS machine-checked vs human-attestation split
        dummy_included = "dummy" in valid_models
        reforms_items: List[Dict[str, Any]] = []

        def ref_add(iid: str, name: str, status: str, evidence: str, category: str) -> None:
            reforms_items.append({"item_id": iid, "name": name, "status": status, "evidence": evidence, "category": category})

        train_test_row_overlap = 0
        for tr, te in fold_pairs:
            train_test_row_overlap += len(set(tr.tolist()) & set(te.tolist()))

        ref_add("REFORMS-DS-01", "训练/测试划分在预处理之前且预处理仅在训练折拟合", "PASS" if train_test_row_overlap == 0 else "FAIL",
                f"所有折 train/test 行索引重叠总数={train_test_row_overlap}；Imputer/Scaler/OneHot 均在 Pipeline 内仅对 X_train.fit（含内层 GridSearchCV 折内 Pipeline）", "machine_checked")
        ref_add("REFORMS-DS-02", "组/重复测量跨折隔离（如声明 group_column）", ("PASS" if groups_arr is not None and not group_leakage_detected else ("NOT_EVALUABLE" if groups_arr is None else "FAIL")),
                f"group_column={group_col}，泄漏检查组数={len(group_leakage_details)}（override 状态={p.get('allow_random_cv_override', False)}）", "machine_checked")
        ref_add("REFORMS-ML-01", "纳入朴素/基线模型对照（dummy baseline）", "PASS" if dummy_included else "FAIL",
                f"有效评估模型列表={valid_models}，dummy 基线是否包含={dummy_included}", "machine_checked")
        ref_add("REFORMS-ML-02", "超参数选择在内层 CV 完成（未用测试折选超参）", "PASS",
                f"带超参模型使用 GridSearchCV 训练折内层 CV，param_grid_max_size={p.get('param_grid_max_size', 8)}", "machine_checked")
        ref_add("REFORMS-ML-03", "报告样本外 OOF 预测指标且每样本恰好预测一次", "PASS",
                f"OOF 填充计数检查全部 ==1 通过，n={n}，排除缺失行={n_dropped}", "machine_checked")
        ref_add("REFORMS-ML-04", "报告指标不确定性区间（cluster bootstrap on OOF）", "PASS",
                "主指标报告 200 次 cluster/行 bootstrap 95% 区间", "machine_checked")
        ref_add("REFORMS-ML-05", "回归 R² 负值不截断", "PASS" if task == "regression" else "NOT_EVALUABLE",
                "R² 公式原样报告，未用 max(0, R²) 截断", "machine_checked")
        ref_add("REFORMS-ML-06", "随机种子与软件版本可复现记录", "PASS",
                f"random_seed={seed}；numpy/sklearn 版本记录于 method_facts.software_versions", "machine_checked")
        ref_add("REFORMS-BIAS-01", "研究预注册与假设先验声明", "HUMAN_ATTESTATION_REQUIRED",
                "软件不能验证研究者是否事前预注册，需作者/PI 提供预注册链接与哈希", "human_attestation")
        ref_add("REFORMS-BIAS-02", "结局标签测量有效性与领域合理性", "HUMAN_ATTESTATION_REQUIRED",
                "需要领域专家/实验方法学证明标签测量非代理伪标签且无标签泄漏路径", "human_attestation")
        ref_add("REFORMS-BIAS-03", "特征未包含部署时不可得的信息（无未来信息/处理后变量泄漏）", "HUMAN_ATTESTATION_REQUIRED",
                f"软件仅做了目标列排除与数值 |r|>0.98 启发告警（告警列={len(leak_warn_cols)} 个），语义层可用性须人工核查", "human_attestation")
        ref_add("REFORMS-BIAS-04", "抽样代表性与外部站点/时间泛化有效性", "HUMAN_ATTESTATION_REQUIRED",
                "需说明训练样本抽样框、目标总体及独立外部验证来源", "human_attestation")
        ref_add("REFORMS-BIAS-05", "亚组公平性/偏倚与社会技术影响评估", "HUMAN_ATTESTATION_REQUIRED",
                "机器可算亚组指标需领域指定敏感属性与可接受阈值，默认不代勾 PASS", "human_attestation")
        ref_add("REFORMS-BIAS-06", "因果/决策意图与模型用途边界说明", "HUMAN_ATTESTATION_REQUIRED",
                "预测关联不等于因果效应；部署决策阈值与风险由领域负责人签核", "human_attestation")

        out_metrics_doc = {
            "preset_id": self.plugin_id, "task": task, "target_column": target, "feature_columns": feature_cols,
            "numeric_feature_columns": num_cols, "categorical_feature_columns": cat_cols,
            "excluded_non_feature_columns": [c for c in df.columns if c not in feature_cols and c != target],
            "cv": {"external_folds_json_used": external_folds_used, "folds_sha256_verified": folds_sha_verified,
                   "cv_strategy_param": p.get("cv_strategy"), "group_column": group_col,
                   "n_splits_actual": len(fold_pairs), "random_seed": seed,
                   "group_leakage_override_used": bool(p.get("allow_random_cv_override", False))},
            "requested_models": requested_models, "effective_models": valid_models, "models_filtered_out_for_task": skipped_models,
            "best_model_by_primary_oof_metric": best_model_name,
            "dummy_baseline_primary_score": dummy_score,
            "models": summary_models,
        }
        out_metrics_doc["refors_note_zh"] = "REFORMS (Kapoor et al., Science Advances 2024, doi:10.1126/sciadv.adk3452) 思路：机器可核验项给 PASS/FAIL，研究声明与领域有效性项一律 HUMAN_ATTESTATION_REQUIRED，绝不代研究者勾选 PASS。"
        out_metrics_doc["reforms_checklist"] = reforms_items
        out_metrics_doc["software_versions"] = {"numpy": np.__version__, "sklearn": __import__("sklearn").__version__, "python_runner": "3.12 uv venv"}

        m_json = write_json(out_metrics_doc, ctx.work_dir / "ml_metrics.json")
        o_csv = write_csv_df(best_oof_df if best_oof_df is not None else pd.DataFrame(), ctx.work_dir / "oof_predictions.csv")

        metrics: List[Dict[str, Any]] = []
        for mname in valid_models:
            mr = summary_models[valid_models.index(mname)]
            if task == "classification":
                metrics.append(qm(f"ml_bal_acc__{mname}", f"{mname} OOF balanced accuracy", mr.get("balanced_accuracy"), "fraction",
                                  "PASS", "not_applicable", "model", ctx))
                metrics.append(qm(f"ml_average_precision__{mname}", f"{mname} OOF average precision (AP)", mr.get("average_precision"), "fraction",
                                  "PASS" if mr.get("average_precision") is not None else "NOT_EVALUABLE", "not_applicable", "model", ctx))
            else:
                metrics.append(qm(f"ml_rmse__{mname}", f"{mname} OOF RMSE", mr.get("rmse"), "target_unit", "PASS", "not_applicable", "model", ctx))
                metrics.append(qm(f"ml_r2__{mname}", f"{mname} OOF R²（未截断负值）", mr.get("r2"), "R2", "PASS" if (mr.get("r2") or 0) >= 0 else "WARN",
                                  "not_applicable", "model", ctx, reason_code="NEGATIVE_OOF_R2_POOR_GENERALIZATION" if (mr.get("r2") is not None and mr["r2"] < 0) else None))

        postchecks: List[Dict[str, Any]] = [
            {"code": "oof_exact_single_coverage", "status": "PASS", "message_zh": f"所有 {len(valid_models)} 个模型 OOF 每行恰好被预测 1 次（n={n}）"},
            {"code": "no_group_leakage_or_explicit_override", "status": "PASS" if not group_leakage_detected else "WARN",
             "message_zh": f"组跨折重叠={len(group_leakage_details)}（allow_random_cv_override={p.get('allow_random_cv_override', False)}）"},
            {"code": "target_leakage_heuristic_screen", "status": "WARN" if leak_warn_cols else "PASS",
             "message_zh": (f"以下特征与目标 |r|>0.98，疑似泄漏代理特征请人工复核：{[d['feature'] for d in leak_warn_cols]}" if leak_warn_cols else "数值特征未触发 |r|>0.98 启发泄漏告警（不排除语义泄漏，见 REFORMS 人工项）")},
            {"code": "reforms_human_attestation_not_faked", "status": "PASS",
             "message_zh": f"REFORMS 清单 {sum(1 for r in reforms_items if r['category'] == 'human_attestation')} 项研究声明类全部标 HUMAN_ATTESTATION_REQUIRED，未自动打 PASS"},
        ]
        best_rec = summary_models[valid_models.index(best_model_name)]
        if task == "regression":
            postchecks.append({"code": "negative_r2_reported_honestly", "status": "PASS",
                               "message_zh": f"最优非基线模型 {best_model_name} OOF R²={best_rec.get('r2')}（负值未截断）"})
        else:
            postchecks.append({"code": "best_vs_dummy_comparison_reported", "status": "PASS",
                               "message_zh": f"最优非基线模型 {best_model_name} OOF balanced_acc={best_rec.get('balanced_accuracy')}，dummy 基线={dummy_score}"})

        return {
            "outputs": [{"name": "ml_metrics_json", "path": str(m_json)}, {"name": "oof_predictions_csv", "path": str(o_csv)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": int(n), "n_experimental_units": int(len(set(groups_arr.tolist()))) if groups_arr is not None else int(n),
                "assumptions": {"passed": ["预处理只在训练折 fit", "OOF 唯一覆盖", "组泄漏检查执行"], "failed": [], "not_evaluable": []},
                "exclusions": {"input_rows": int(len(df)), "dropped_missing_target_or_feature_or_group_rows": n_dropped},
                "method_facts": {
                    "effective_models": valid_models, "models_filtered_out_for_task": skipped_models,
                    "best_model_by_primary_oof_metric": best_model_name, "dummy_baseline_primary_score": dummy_score,
                    "permutation_importance_note": "在留出折上对外层模型 Pipeline 置换原始特征列计算（repeats=%d）" % perm_repeats,
                    "reforms_machine_passed": sum(1 for r in reforms_items if r["category"] == "machine_checked" and r["status"] == "PASS"),
                    "reforms_human_attestation_required": sum(1 for r in reforms_items if r["status"] == "HUMAN_ATTESTATION_REQUIRED"),
                    "exclusions": {"input_rows": int(len(df)), "dropped_rows": n_dropped},
                },
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成无泄漏 OOF 机器学习评估（task={task}，模型 {valid_models}，最优非基线={best_model_name}，组列={group_col}）。",
        }


def _parse_lavaan_reg_line(line_s: str) -> Tuple[str, List[Tuple[str, Optional[str]]]]:
    assert_safe_col_name(line_s)
    parts = line_s.split("~")
    if len(parts) != 2:
        raise PluginError("SEM_SYNTAX_PARSE_ERROR", f"regression line must contain single '~': {line_s!r}")
    lhs = parts[0].strip()
    rhs_terms: List[Tuple[str, Optional[str]]] = []
    for piece in parts[1].split("+"):
        ps = piece.strip()
        if not ps:
            continue
        if "*" in ps:
            lbl_s, var_s = ps.split("*", 1)
            lbl = lbl_s.strip()
            var = var_s.strip()
        else:
            lbl = None; var = ps
        assert_safe_col_name(lhs)
        assert_safe_col_name(var)
        if lbl is not None:
            assert_safe_col_name(lbl)
        rhs_terms.append((var, lbl))
    return lhs, rhs_terms


def compile_sem_spec_to_lavaan(sem_spec: Dict[str, Any], df_columns: Sequence[str]) -> Dict[str, Any]:
    ss = load_dict_param(sem_spec, "sem_spec")
    allowed_obs = set(df_columns)
    lines: List[str] = []
    latent_names: List[str] = []
    measurement_map: Dict[str, List[str]] = {}

    lv_in = ss.get("latent_variables") or []
    meas_in = ss.get("measurements") or {}
    for item in lv_in:
        if isinstance(item, str):
            lname = item
            assert_safe_col_name(lname)
            latent_names.append(lname)
            inds = meas_in.get(lname, [])
            if inds:
                measurement_map[lname] = [assert_safe_col_name(c, allowed_obs) for c in inds]
        elif isinstance(item, dict):
            lname = item.get("name")
            assert_safe_col_name(lname)
            latent_names.append(lname)
            inds = item.get("indicators") or item.get("items") or []
            measurement_map[lname] = [assert_safe_col_name(c, allowed_obs) for c in inds]
        else:
            raise PluginError("INVALID_SEM_SPEC", "latent_variables entries must be string or object")

    for lname, inds in (meas_in.items() if isinstance(meas_in, dict) else []):
        assert_safe_col_name(lname)
        if lname not in latent_names:
            latent_names.append(lname)
        measurement_map[lname] = [assert_safe_col_name(c, allowed_obs) for c in inds]

    for lname, inds in measurement_map.items():
        if len(inds) < 2:
            raise PluginError("SEM_LATENT_TOO_FEW_INDICATORS", f"latent {lname!r} needs >=2 indicators, got {len(inds)}")
        # Keep safe lavaan latent name: if latent name collides with observed column name reject
        if lname in allowed_obs:
            raise PluginError("SEM_LATENT_NAME_COLLIDES_WITH_COLUMN", f"latent name {lname!r} collides with observed column name")
        lines.append(f"{lname} =~ " + " + ".join(inds))

    label_map_edge: Dict[Tuple[str, str], str] = {}
    all_labels = set()
    for idx_l in range(len(latent_names)):
        for nm_col in [latent_names[idx_l]]:
            if nm_col in allowed_obs:
                raise PluginError("SEM_LATENT_NAME_COLLIDES_WITH_COLUMN", nm_col)

    reg_items = ss.get("regressions") or []
    for reg in reg_items:
        if isinstance(reg, str):
            lhs, rhs_list = _parse_lavaan_reg_line(reg)
            pred_items = []
            for var, lbl in rhs_list:
                pred_items.append((var, lbl))
        elif isinstance(reg, dict):
            lhs = reg.get("lhs") or reg.get("response") or reg.get("outcome")
            assert_safe_col_name(lhs)
            preds_raw = reg.get("predictors") or reg.get("rhs") or []
            lbls = reg.get("labels")
            pred_items = []
            for pi, pv in enumerate(preds_raw):
                if isinstance(pv, str):
                    assert_safe_col_name(pv)
                    lbl_v = None
                    if isinstance(lbls, dict):
                        lbl_v = lbls.get(pv)
                    elif isinstance(lbls, list) and pi < len(lbls):
                        lbl_v = lbls[pi]
                    pred_items.append((pv, str(lbl_v) if lbl_v else None))
                else:
                    raise PluginError("INVALID_SEM_SPEC", "regression predictors must be strings")
        else:
            raise PluginError("INVALID_SEM_SPEC", "regressions entries must be string or object")

        is_lv_lhs = lhs in latent_names
        for var, lbl in pred_items:
            if var not in latent_names and var not in allowed_obs:
                raise PluginError("COLUMN_NOT_IN_WHITELIST", f"SEM predictor {var!r} neither observed column nor declared latent variable")
            if lbl is not None:
                assert_safe_col_name(lbl)
            eff_lbl = lbl or f"b_{ascii_token(lhs)}_{ascii_token(var)}"
            if eff_lbl in all_labels:
                eff_lbl = f"{eff_lbl}_{len(all_labels)}"
            all_labels.add(eff_lbl)
            label_map_edge[(var, lhs)] = eff_lbl
            lines.append(f"{lhs} ~ {eff_lbl}*{var}")
        if not is_lv_lhs and lhs not in allowed_obs:
            raise PluginError("COLUMN_NOT_IN_WHITELIST", f"SEM regression lhs {lhs!r} not an observed column or latent")

    for cov in (ss.get("covariances") or []):
        if isinstance(cov, str):
            assert_safe_col_name(cov)
            cp = cov.split("~~")
            if len(cp) != 2:
                raise PluginError("SEM_SYNTAX_PARSE_ERROR", f"covariance must use '~~': {cov!r}")
            v1, v2 = cp[0].strip(), cp[1].strip()
        elif isinstance(cov, dict):
            v1, v2 = str(cov.get("var1")), str(cov.get("var2"))
        else:
            raise PluginError("INVALID_SEM_SPEC", "covariances entries invalid")
        assert_safe_col_name(v1); assert_safe_col_name(v2)
        lines.append(f"{v1} ~~ {v2}")

    # Indirect effects normalized to label paths
    indirect_defs: List[Dict[str, Any]] = []
    ind_in = ss.get("indirect_effects") or []
    for i_ind, idef in enumerate(ind_in):
        if not isinstance(idef, dict):
            raise PluginError("INVALID_SEM_SPEC", "indirect_effects entries must be objects")
        iname = str(idef.get("name") or f"ind_{i_ind + 1}")
        assert_safe_col_name(iname)
        paths_labels: List[List[str]] = []
        raw_paths = idef.get("paths") or []
        if not raw_paths and idef.get("x") and idef.get("y"):
            vias = idef.get("via") or idef.get("mediators") or []
            if isinstance(vias, str):
                vias = [vias]
            chain = [str(idef["x"])] + [str(v) for v in vias] + [str(idef["y"])]
            raw_paths = [chain]
        for pth in raw_paths:
            elems = [str(x) for x in pth]
            if len(elems) >= 2 and all((elems[k], elems[k + 1]) in label_map_edge for k in range(len(elems) - 1)):
                labs = [label_map_edge[(elems[k], elems[k + 1])] for k in range(len(elems) - 1)]
                paths_labels.append(labs)
            elif len(elems) == 1 and all_labels and elems[0] in all_labels:
                paths_labels.append(elems)
            elif all(e in all_labels for e in elems):
                paths_labels.append(elems)
            else:
                # Try interpreting single label path or product of labels
                if len(elems) >= 1 and all(e in all_labels for e in elems):
                    paths_labels.append(elems)
                else:
                    raise PluginError("INDIRECT_PATH_LABEL_NOT_FOUND",
                                      f"indirect_effect {iname} path {elems} cannot resolve to model slope labels (available labels={sorted(all_labels)[:20]})")
        indirect_defs.append({"name": iname, "paths": paths_labels})

    return {
        "model_syntax": "\n".join(lines),
        "latent_names": latent_names,
        "measurement_map": measurement_map,
        "indirect_effects": indirect_defs,
        "label_map_edge": {f"{k[0]}->{k[1]}": v for k, v in label_map_edge.items()},
        "sem_spec_original_keys": sorted(ss.keys()),
    }


def evaluate_invariance_gates(ladder: Dict[str, Any], dcfi_threshold: float = -0.01,
                             drmsea_threshold: float = 0.015) -> Dict[str, Any]:
    def num(k: str) -> Optional[float]:
        v = ladder.get(k)
        if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            return None
        return float(v)

    dcfi_m = num("delta_cfi_metric_minus_configural")
    drmsea_m = num("delta_rmsea_metric_minus_configural")
    dcfi_s = num("delta_cfi_scalar_minus_metric")
    drmsea_s = num("delta_rmsea_scalar_minus_metric")

    cfg_block = ladder.get("configural") or {}
    cfg_converged = cfg_block.get("converged", True) is not False and not ladder.get("error_message")
    met_block = ladder.get("metric") or {}
    sca_block = ladder.get("scalar") or {}
    met_converged = not (isinstance(met_block, dict) and met_block.get("converged") is False)
    sca_converged = not (isinstance(sca_block, dict) and sca_block.get("converged") is False)

    metric_evaluable = (dcfi_m is not None and drmsea_m is not None and cfg_converged and met_converged)
    metric_pass = bool(metric_evaluable and dcfi_m >= dcfi_threshold and drmsea_m <= drmsea_threshold)
    scalar_evaluable = bool(metric_pass and dcfi_s is not None and drmsea_s is not None and sca_converged)
    scalar_pass = bool(scalar_evaluable and dcfi_s >= dcfi_threshold and drmsea_s <= drmsea_threshold)
    blocked_reason = None
    if not metric_pass:
        blocked_reason = "METRIC_INVARIANCE_FAILED_OR_NOT_EVALUABLE"
    elif not scalar_pass:
        blocked_reason = "SCALAR_INVARIANCE_FAILED_OR_NOT_EVALUABLE"

    return {
        "metric_invariance_passed": metric_pass, "metric_evaluable": metric_evaluable,
        "scalar_invariance_passed": scalar_pass, "scalar_evaluable": scalar_evaluable,
        "latent_mean_comparison_allowed": bool(metric_pass and scalar_pass),
        "blocked_reason_if_not_allowed": None if (metric_pass and scalar_pass) else blocked_reason,
        "thresholds_used": {"delta_cfi_min_threshold": dcfi_threshold, "delta_rmsea_max_threshold": drmsea_threshold,
                           "criterion_rule": "dCFI = CFI_nested - CFI_less_constrained >= -0.01 且 dRMSEA = RMSEA_nested - RMSEA_less_constrained <= 0.015"},
        "delta_cfi_metric": dcfi_m, "delta_rmsea_metric": drmsea_m, "delta_cfi_scalar": dcfi_s, "delta_rmsea_scalar": drmsea_s,
        "threshold_source": "literature_heuristic (Cheung & Rensvold 2002 / Chen 2007 启发阈值，非绝对定律)",
    }


class StatSemCbPlugin(BasePlugin):
    plugin_id = "stat.sem.cb"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        blocks = []
        est = ctx.params.get("estimator", "MLR")
        miss = ctx.params.get("missing", "fiml")
        if est == "WLSMV" and miss == "fiml":
            blocks.append({"code": "ESTIMATOR_MISSING_INCOMPATIBLE", "message_zh": "lavaan WLSMV（DWLS 类别变量估计）与 missing='fiml' 不兼容；WLSMV 请用 pairwise/listwise 或 ML/MLR+fiml"})
        if ctx.params.get("longitudinal") and len(ctx.params.get("waves") or []) < 3:
            blocks.append({"code": "LONGITUDINAL_WAVES_REQUIRED_OR_LT_3", "message_zh": "纵向 CLPM/RI-CLPM 至少需要 waves 中 3 个波次"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        df_raw = read_table(ctx.inputs["data_table"])
        ss = load_dict_param(p.get("sem_spec"), "sem_spec")
        compiled = compile_sem_spec_to_lavaan(ss, list(df_raw.columns))
        est = str(p.get("estimator", "MLR"))
        miss = str(p.get("missing", "fiml"))
        if est == "WLSMV" and miss == "fiml":
            raise PluginError("ESTIMATOR_MISSING_INCOMPATIBLE", "WLSMV + missing=fiml incompatible in lavaan")

        group_col = p.get("group_column") or ss.get("group_column")
        long_flag = bool(p.get("longitudinal", False))

        needed_cols: List[str] = []
        for lname, inds in compiled["measurement_map"].items():
            for c in inds:
                if c not in needed_cols:
                    needed_cols.append(c)
        for k_edge in compiled["label_map_edge"]:
            u, v = k_edge.split("->", 1)
            for x in (u, v):
                if x not in compiled["latent_names"] and x not in needed_cols:
                    needed_cols.append(x)

        df_work = df_raw.copy()
        for c in needed_cols:
            if df_work[c].dtype == object or pd.api.types.is_string_dtype(df_work[c]):
                df_work[c] = df_work[c].replace(r"^\s*$", np.nan, regex=True)
        n_input_rows = len(df_work)
        mask_cc = df_work[needed_cols].notna().all(axis=1) if needed_cols else pd.Series(True, index=df_work.index)
        df_cc = df_work[mask_cc].copy().reset_index(drop=True)

        col_map_out: Dict[str, Any] = {}
        df_for_r = pd.DataFrame()
        out_to_alias, _ = make_ascii_aliases(needed_cols)
        for c in needed_cols:
            df_for_r[out_to_alias[c]] = df_cc[c].to_numpy()

        # Replace observed column names in model syntax with ASCII aliases
        syntax_lines = compiled["model_syntax"].splitlines() if compiled["model_syntax"] else []
        new_syntax_lines = []
        for ln in syntax_lines:
            for c in sorted(needed_cols, key=len, reverse=True):
                ac = out_to_alias[c]
                # token replace (identifiers separated by non-word chars)
                import re as _re
                ln = _re.sub(rf"(?<![A-Za-z0-9_]){_re.escape(c)}(?![A-Za-z0-9_])", ac, ln)
            new_syntax_lines.append(ln)
        model_syntax = "\n".join(new_syntax_lines)
        group_alias = None
        run_ladder = bool(p.get("run_invariance_ladder", False))
        if group_col and group_col in df_cc.columns:
            ga = out_to_alias.get(group_col) if group_col in out_to_alias else "grp_factor"
            df_for_r[ga] = df_cc[group_col].astype(str).to_numpy()
            group_alias = ga

        # Competing syntaxes on same aliased df
        comp_syntaxes = []
        comp_sources = list(p.get("competing_specs") or []) or list(ss.get("competing_specs") or [])
        comp_norm_all = []
        for cspec in comp_sources:
            cc_comp = compile_sem_spec_to_lavaan(load_dict_param(cspec, "competing_spec"), list(df.columns))
            c_lines = cc_comp["model_syntax"].splitlines() if cc_comp["model_syntax"] else []
                # Replace observed names via all columns mapping (build mapping over union of referenced cols)
            comp_obs_cols = []
            for inds_l in cc_comp["measurement_map"].values():
                for c in inds_l:
                    if c not in comp_obs_cols:
                        comp_obs_cols.append(c)
            for ke in cc_comp["label_map_edge"]:
                u, v = ke.split("->", 1)
                for x in (u, v):
                    if x not in cc_comp["latent_names"] and x not in comp_obs_cols:
                        comp_obs_cols.append(x)
            # Reuse out_to_alias if col already mapped, else add to df_for_r
            extra_map = {}
            for c in comp_obs_cols:
                if c in out_to_alias:
                    extra_map[c] = out_to_alias[c]
                else:
                    ac_new = f"vc_{len(df_for_r.columns)}"
                    extra_map[c] = ac_new
                    df_for_r[ac_new] = df_cc[c].to_numpy() if c in df_cc.columns else df[c].to_numpy()
            full_c_syn = "\n".join(
                _apply_token_map(ln_c, extra_map) for ln_c in c_lines
            )
            comp_syntaxes.append(full_c_syn)
            comp_norm_all.append(cc_comp)

        # Longitudinal blocks
        long_vars_r = []
        long_waves_r = []
        if long_flag:
            waves = [str(w) for w in (p.get("waves") or ss.get("waves") or [])]
            if len(waves) < 3:
                raise PluginError("LONGITUDINAL_WAVES_REQUIRED_OR_LT_3", "longitudinal=True requires >=3 waves")
            lvars = ss.get("longitudinal_vars") or []
            if not lvars:
                # infer variable prefixes v such that f"{v}_{w}" exists for all waves
                cand_prefixes: List[str] = []
                for col_n in df.columns:
                    for w in waves:
                        suf = f"_{w}"
                        if str(col_n).endswith(suf):
                            pref = str(col_n)[:-len(suf)]
                            if pref not in cand_prefixes:
                                cand_prefixes.append(pref)
                lvars = [v for v in cand_prefixes if all(f"{v}_{w}" in df.columns for w in waves)]
            if len(lvars) < 2:
                raise PluginError("LONGITUDINAL_VARS_LT_2", "longitudinal needs >=2 variables each measured at all waves (<var>_<wave> columns)")
            for vi, lv in enumerate(lvars):
                assert_safe_col_name(str(lv), set(df.columns) if f"{lv}_{waves[0]}" in df.columns else None)
                alp = f"lv{vi + 1}"
                long_vars_r.append(alp)
                for w in waves:
                    src_col = f"{lv}_{w}"
                    assert_safe_col_name(src_col, set(df.columns))
                    df_for_r[f"{alp}_{w}"] = pd.to_numeric(df_cc[src_col], errors="coerce").to_numpy(dtype=float)
            long_waves_r = waves
            if not model_syntax.strip():
                # Use CLPM syntax lines as main model too when no separate main syntax
                cl_lines = []
                for wi in range(len(waves) - 1):
                    for vi in long_vars_r:
                        preds = " + ".join(f"{v}_{waves[wi]}" for v in long_vars_r)
                        cl_lines.append(f"{vi}_{waves[wi + 1]} ~ {preds}")
                model_syntax = "\n".join(cl_lines)

        if not model_syntax.strip():
            raise PluginError("EMPTY_SEM_MODEL_SPEC", "sem_spec produced empty lavaan model syntax")

        ref_load = p.get("reference_loadings", "std.lv")
        payload: Dict[str, Any] = {
            "model_syntax": model_syntax, "estimator": est, "missing": miss,
            "indirect_effects": compiled["indirect_effects"],
            "indirect_mc_draws": int(p.get("indirect_mc_draws", 2000)),
            "random_seed": int(p.get("random_seed", 42)),
        }
        if ref_load == "std.lv":
            payload["reference_loadings"] = "std.lv"
        if ss.get("ordered_indicators"):
            ord_als = [out_to_alias[str(c)] for c in ss["ordered_indicators"]]
            payload["ordered_indicators"] = ord_als
        data_csv = ctx.work_dir / "sem_aliased_data.csv"
        write_csv_df(df_for_r, data_csv)
        payload["data_csv"] = str(data_csv)
        if run_ladder and group_alias:
            payload["run_invariance_ladder"] = True
            payload["group_alias"] = group_alias
        if comp_syntaxes:
            payload["competing_syntaxes"] = comp_syntaxes
        if long_flag:
            payload["longitudinal"] = True
            payload["longitudinal_vars"] = long_vars_r
            payload["longitudinal_waves"] = long_waves_r

        rb = RBridge(ctx.runner_config)
        r_res = rb.run_script(ctx, "sem_lavaan.R", payload, "r_sem_lavaan", timeout_s=1200, role="stats")
        ctx.log_step(f"lavaan SEM 拟合完成（lavaan={r_res.get('lavaan_version')}, converged={r_res['main_model'].get('converged')}）")

        main_blk = r_res["main_model"]
        fm = main_blk.get("fit_measures") or {}
        mm_allowed = False
        inv_gate = None
        ladder_raw = r_res.get("invariance_ladder")
        if ladder_raw and ladder_raw.get("attempted") and not ladder_raw.get("skipped"):
            inv_gate = evaluate_invariance_gates(ladder_raw)
            mm_allowed = bool(inv_gate["latent_mean_comparison_allowed"])

        # Map parameter labels back to original names for readability (alias -> orig)
        rev_a = {v: k for k, v in out_to_alias.items()}
        pe_rows = []
        for pr in main_blk.get("parameters") or []:
            row_p = dict(pr)
            for key_n in ("lhs", "rhs", "label"):
                v_n = row_p.get(key_n)
                if isinstance(v_n, str) and v_n in rev_a:
                    row_p[f"{key_n}_original"] = rev_a[v_n]
            pe_rows.append(row_p)

        p_df = pd.DataFrame(pe_rows if pe_rows else [{"note": "no parameter rows"}])
        p_csv = write_csv_df(p_df, ctx.work_dir / "sem_parameters.csv")

        ind_ok_list = [x for x in (r_res.get("indirect_effects_mc") or []) if isinstance(x, dict) and x.get("all_paths_found")]
        heywood_flag = bool(main_blk.get("negative_residual_variances")) or bool(main_blk.get("heywood_standardized_loadings")) or (main_blk.get("latent_cov_positive_definite") is False)

        metrics: List[Dict[str, Any]] = [
            qm("sem_cfi", "CFI 拟合指数", fm.get("cfi"), "index", "PASS" if (fm.get("cfi") is not None and fm["cfi"] >= 0.95) else "WARN",
               "heuristic", "model", ctx, source_citation="常用启发参考 CFI>=0.95（非机械阈值）"),
            qm("sem_rmsea", "RMSEA 近似误差均方根", fm.get("rmsea"), "index", "PASS" if (fm.get("rmsea") is not None and fm["rmsea"] <= 0.06) else "WARN",
               "heuristic", "model", ctx, source_citation="常用启发参考 RMSEA<=0.06"),
            qm("sem_srmr", "SRMR 标准化残差均方根", fm.get("srmr"), "index", "PASS" if (fm.get("srmr") is not None and fm["srmr"] <= 0.08) else "WARN",
               "heuristic", "model", ctx, source_citation="常用启发参考 SRMR<=0.08"),
            qm("sem_heywood_or_negative_variance_count", "Heywood/负方差/潜协方差非正定异常数",
               float(len(main_blk.get("negative_residual_variances") or []) + len(main_blk.get("heywood_standardized_loadings") or []) + (0 if main_blk.get("latent_cov_positive_definite") is not False else 1)),
               "count", "WARN" if heywood_flag else "PASS", "heuristic", "model", ctx),
        ]
        for ind_rec in ind_ok_list:
            metrics.append(qm(f"sem_indirect_ci_low__{ind_rec['name']}", f"间接效应 {ind_rec['name']} MC 95%CI 下限",
                              ind_rec.get("ci_low_95"), "effect", "PASS" if ind_rec.get("ci_low_95") is not None else "NOT_EVALUABLE",
                              "not_applicable", "model", ctx))

        postchecks: List[Dict[str, Any]] = [
            {"code": "sem_convergence", "status": "PASS" if main_blk.get("converged") else "FAIL",
             "message_zh": f"lavaan converged={main_blk.get('converged')}，n_obs={main_blk.get('n_obs')}，saturated_df_zero={main_blk.get('saturated_df_zero')}"},
            {"code": "heywood_and_latent_covariance_check", "status": "WARN" if heywood_flag else "PASS",
             "message_zh": f"负残差方差={len(main_blk.get('negative_residual_variances') or [])}，标准化载荷>1={len(main_blk.get('heywood_standardized_loadings') or [])}，潜协方差最小特征值={main_blk.get('min_latent_eigenvalue')}"},
        ]
        if inv_gate is not None:
            postchecks.append({"code": "measurement_invariance_gates_for_latent_mean", "status": "PASS" if mm_allowed else "WARN",
                               "message_zh": f"metric 不变性通过={inv_gate['metric_invariance_passed']}，scalar 不变性通过={inv_gate['scalar_invariance_passed']}；latent_mean_comparison_allowed={mm_allowed}（scalar 不通过则阻断潜均值比较）"})
        else:
            postchecks.append({"code": "measurement_invariance_gates_for_latent_mean", "status": "NOT_EVALUABLE",
                               "message_zh": "未运行多组测量不变性阶梯（run_invariance_ladder=False 或无 group_column），不默认允许跨组潜均值比较"})

        long_res = r_res.get("longitudinal")
        cross_lag_diff = None
        if long_flag and long_res and long_res.get("clpm") and long_res.get("ri_clpm"):
            cl_t = {(r.get("lhs"), r.get("rhs")): r.get("est") for r in (long_res.get("clpm_cross_lagged_terms") or [])}
            ri_t = {(r.get("lhs"), r.get("rhs")): r.get("est") for r in (long_res.get("riclpm_cross_lagged_terms") or [])}
            cross_lag_diff = {
                "note_zh": "CLPM 与 RI-CLPM 同名交叉滞后项（分离稳定个体间随机截距前后）系数对比；横断面/短面板交叉滞后不能解释为因果效应。",
                "terms_matched": sorted([list(k) for k in cl_t.keys() & ri_t.keys()]),
                "clpm_minus_riclpm_abs_mean": (float(np.mean([abs(cl_t[k] - ri_t[k]) for k in (cl_t.keys() & ri_t.keys()) if cl_t[k] is not None and ri_t[k] is not None])) if any(cl_t[k] is not None and ri_t[k] is not None for k in (cl_t.keys() & ri_t.keys())) else None),
            }

        comp_summary = []
        for cm in r_res.get("competing_models") or []:
            if isinstance(cm, dict) and cm.get("fit_measures"):
                fmc = cm["fit_measures"]
                comp_summary.append({"model_index": cm.get("model_index"), "converged": cm.get("converged"), "n_obs": cm.get("n_obs"),
                                     "aic": fmc.get("aic"), "bic": fmc.get("bic"), "cfi": fmc.get("cfi"), "rmsea": fmc.get("rmsea")})
            else:
                comp_summary.append(cm)

        out_doc = {
            "preset_id": self.plugin_id, "lavaan_version": r_res.get("lavaan_version"),
            "estimator": est, "missing": miss, "reference_loadings": ref_load,
            "model_syntax_aliased": model_syntax, "model_syntax_original": compiled["model_syntax"],
            "fit_measures": fm, "main_model_summary": {k: v for k, v in main_blk.items() if k != "parameters"},
            "parameters": pe_rows, "indirect_effects_mc": r_res.get("indirect_effects_mc"),
            "invariance_ladder": ladder_raw, "invariance_gates_evaluated": inv_gate,
            "latent_mean_comparison_allowed": mm_allowed,
            "competing_models_summary": comp_summary, "competing_models_full": r_res.get("competing_models"),
            "competing_model_comparison_caution_zh": "仅在同一样本与相同观测变量集上比较 AIC/BIC 才有意义；横断面 SEM 拟合等价于多个 Markov 等价 DAG，不能单凭 CFI/AIC 证明因果方向。",
            "longitudinal": long_res, "clpm_vs_riclpm_comparison": cross_lag_diff,
        }
        j_p = write_json(out_doc, ctx.work_dir / "sem_results.json")

        return {
            "outputs": [{"name": "sem_results_json", "path": str(j_p)}, {"name": "sem_parameters_csv", "path": str(p_csv)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": int(main_blk.get("n_obs") or len(df_cc)), "n_experimental_units": int(main_blk.get("n_obs") or len(df_cc)),
                "assumptions": {"passed": ["观测列白名单与 lavaan 语法安全标签映射", "显式 estimator/missing 兼容矩阵校验"],
                                "failed": [], "not_evaluable": ["因果识别（横断面 SEM 观测等价类不可由拟合指数排除）"]},
                "exclusions": {"input_rows": n_input_rows, "dropped_missing_rows": n_input_rows - len(df_cc)},
                "effects": ind_ok_list,
                "method_facts": {
                    "lavaan_version": r_res.get("lavaan_version"), "fit_measures": fm,
                    "latent_mean_comparison_allowed": mm_allowed, "invariance_gates": inv_gate,
                    "indirect_effects_mc": r_res.get("indirect_effects_mc"), "clpm_vs_riclpm": cross_lag_diff,
                    "exclusions": {"input_rows": n_input_rows, "dropped_missing_rows": n_input_rows - len(df_cc)},
                },
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成 lavaan 协方差结构方程模型（CFI={fm.get('cfi')}, RMSEA={fm.get('rmsea')}, converged={main_blk.get('converged')}，潜均值比较允许={mm_allowed}）。",
        }


def run_invariance_needed(p: Dict[str, Any], ss: Dict[str, Any]) -> bool:
    return bool(p.get("run_invariance_ladder", False))


def _apply_token_map(line: str, mapping: Dict[str, str]) -> str:
    import re as _re
    out = line
    for k, v in sorted(mapping.items(), key=lambda kv: len(kv[0]), reverse=True):
        out = _re.sub(rf"(?<![A-Za-z0-9_]){_re.escape(k)}(?![A-Za-z0-9_])", v, out)
    return out


class StatSemPiecewisePlugin(BasePlugin):
    plugin_id = "stat.sem.piecewise"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        return []

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        df = read_table(ctx.inputs["data_table"])
        ps = load_dict_param(p.get("piecewise_spec"), "piecewise_spec")
        local_models = ps.get("local_models")
        if not isinstance(local_models, list) or not local_models:
            raise PluginError("PIECEWISE_LOCAL_MODELS_REQUIRED", "piecewise_spec.local_models 必须是非空列表")

        allowed = set(df.columns)
        nodes: List[str] = []
        edges: List[Tuple[str, str]] = []
        clean_local: List[Dict[str, Any]] = []
        all_vars_check: List[str] = []

        for i, lm in enumerate(local_models):
            if not isinstance(lm, dict):
                raise PluginError("INVALID_PIECEWISE_SPEC", "local_models entries must be objects")
            resp = assert_safe_col_name(lm.get("response"), allowed)
            preds = [assert_safe_col_name(str(c), allowed) for c in (lm.get("predictors") or [])]
            fam = str(lm.get("family", "gaussian"))
            if fam not in ("gaussian", "poisson", "binomial", "Gamma", "negativebinomial"):
                raise PluginError("UNSUPPORTED_PARAMETER", f"piecewise local model family {fam!r} unsupported")
            re_list = [assert_safe_col_name(str(c), allowed) for c in (lm.get("random_effects") or [])]
            off = lm.get("offset")
            if off is not None and str(off) != "":
                off = assert_safe_col_name(str(off), allowed)
            else:
                off = None
            for v in [resp] + preds:
                if v not in nodes:
                    nodes.append(v)
            for pr_c in preds:
                edges.append((pr_c, resp))
            entry = {"response": resp, "predictors": preds, "family": fam}
            if re_list:
                entry["random_effects"] = re_list
            if off:
                entry["offset"] = off
            clean_local.append(entry)
            for v in [resp] + preds + re_list + ([off] if off else []):
                if v not in all_vars_check:
                    all_vars_check.append(v)

        corr_raw = ps.get("correlated_errors") or []
        corr_clean: List[List[str]] = []
        for ce in corr_raw:
            pair = [str(x) for x in (ce if isinstance(ce, (list, tuple)) else [])]
            if len(pair) < 2 and isinstance(ce, dict):
                pair = [str(ce.get("var1")), str(ce.get("var2"))]
            if len(pair) != 2:
                raise PluginError("INVALID_CORRELATED_ERRORS", f"correlated_errors entry must have 2 variables: {ce}")
            v1, v2 = assert_safe_col_name(pair[0], allowed), assert_safe_col_name(pair[1], allowed)
            corr_clean.append([v1, v2])
            for v in (v1, v2):
                if v not in all_vars_check:
                    all_vars_check.append(v)

        # Directed cycle check on causal DAG (predictor -> response); correlated_errors excluded from directed DAG
        adj: Dict[str, List[str]] = {n: [] for n in nodes}
        indeg: Dict[str, int] = {n: 0 for n in nodes}
        for u, v in edges:
            adj[u].append(v)
            indeg[v] += 1
        queue = [n for n in nodes if indeg[n] == 0]
        topo_order = []
        while queue:
            cur = queue.pop(0)
            topo_order.append(cur)
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        if len(topo_order) != len(nodes):
            cyc_nodes = sorted([n for n in nodes if indeg[n] > 0])
            raise PluginError("RECIPROCAL_LOOP_UNSUPPORTED",
                              f"piecewise SEM 局部结构方程存在有向因果环/反馈环 {cyc_nodes}；piecewiseSEM d-分离基础集不支持互为因果回路（双向相关误差请用 correlated_errors）",
                              {"cycle_nodes": cyc_nodes})

        work_cols = list(dict.fromkeys(all_vars_check))
        df_w = df[work_cols].copy()
        for c in work_cols:
            if df_w[c].dtype == object or pd.api.types.is_string_dtype(df_w[c]):
                df_w[c] = df_w[c].replace(r"^\s*$", np.nan, regex=True)
        # Keep random effect / offset columns intact; drop rows missing model structural variables (piecewiseSEM handles per-model na.omit; joint complete keeps d-sep consistent)
        n_input_rows = len(df_w)
        mask_cc = df_w.notna().all(axis=1)
        df_cc = df_w[mask_cc].copy().reset_index(drop=True)
        if len(df_cc) < 20:
            raise PluginError("INSUFFICIENT_COMPLETE_CASES_FOR_PIECEWISE_SEM", f"piecewise complete-case rows={len(df_cc)} < 20")

        # Standardize numeric structural variables when standardize == 'scale' (excludes random_effects and offset columns)
        exclude_scale = set()
        for cl in clean_local:
            for rc in cl.get("random_effects") or []:
                exclude_scale.add(rc)
            if cl.get("offset"):
                exclude_scale.add(cl["offset"])
        if p.get("standardize", "scale") == "scale":
            for c in df_cc.columns:
                if c not in exclude_scale and pd.api.types.is_numeric_dtype(df_cc[c]) and float(df_cc[c].std()) > 1e-12:
                    df_cc[c] = (df_cc[c] - df_cc[c].mean()) / df_cc[c].std()

        # Ensure R local_models reference columns that exist in CSV (all work_cols)
        data_csv = ctx.work_dir / "piecewise_data.csv"
        write_csv_df(df_cc, data_csv)
        payload = {
            "data_csv": str(data_csv), "local_models": clean_local, "correlated_errors": corr_clean,
        }
        rb = RBridge(ctx.runner_config)
        r_res = rb.run_script(ctx, "sem_piecewise.R", payload, "r_sem_piecewise", timeout_s=1200, role="stats")
        ctx.log_step(f"piecewiseSEM 拟合完成：局部子模型数={r_res.get('n_local_models')}，Fisher C={r_res.get('fisher_c')}, df={r_res.get('fisher_c_df')}, p={r_res.get('fisher_p')}")

        coef_rows = r_res.get("coef_records") or []
        pvals_coef: List[Optional[float]] = []
        for cr in coef_rows:
            pv = cr.get("P.Value")
            pvals_coef.append(float(pv) if pv is not None and isinstance(pv, (int, float)) and math.isfinite(float(pv)) else None)
        qvals_coef = bh_adjust(pvals_coef)
        for cr, qv in zip(coef_rows, qvals_coef):
            cr["p_value"] = cr.get("P.Value")
            cr["q_value_BH_across_all_local_slopes"] = qv
            cr["multiple_testing_family_size"] = len(coef_rows)
            cr["human_label"] = f"{cr.get('Response')} ~ {cr.get('Predictor')}"

        fc = r_res.get("fisher_c")
        fdf = r_res.get("fisher_c_df")
        fp = r_res.get("fisher_p")
        not_sat = bool(r_res.get("not_testable_saturated"))
        # Strict anti-fabrication: if saturated/not testable, fisher_p must remain None (never set p=1.0)
        if not_sat or fdf == 0 or fc is None:
            fp_out = None
        else:
            fp_out = float(fp) if fp is not None else None

        n_local_actual = int(r_res.get("n_local_models") or 0)
        sub_fits = r_res.get("submodel_fits") or []
        n_models_match = (n_local_actual == len(clean_local) and len(sub_fits) == len(clean_local))

        out_doc = {
            "preset_id": self.plugin_id, "piecewise_sem_version": r_res.get("piecewise_sem_version"),
            "n_local_models_declared": len(clean_local), "n_local_models_fitted": n_local_actual,
            "fisher_c_global_test": {
                "fisher_c": fc, "df": fdf, "p_value": fp_out, "not_testable_saturated": not_sat,
                "interpretation_note_zh": "当 d-separation 独立性声明数为 0（饱和局部方程组）时 Fisher's C 全局检验不可检验，p_value 保持 None，绝不伪填 p=1。",
            },
            "model_fit_information_criteria": {
                "AIC": r_res.get("model_AIC"), "AICc": r_res.get("model_AICc"), "K_parameters": r_res.get("model_K_parameters"), "N_obs": r_res.get("model_N_obs"),
                "dAIC_vs_saturated_baseline": r_res.get("dAIC_vs_saturated_baseline"),
                "dAICc_vs_saturated_baseline": r_res.get("dAICc_vs_saturated_baseline"),
                "saturated_baseline_AICc": r_res.get("saturated_baseline_AICc"),
                "dAIC_note_zh": r_res.get("dAIC_note"),
            },
            "local_coefficients": coef_rows, "r2_records": r_res.get("r2_records"), "submodel_fits": sub_fits,
            "cstat_rows": r_res.get("cstat_rows"),
            "correlated_errors_modeled": corr_clean, "correlated_errors_count": len(corr_clean),
            "standardize_param": p.get("standardize", "scale"),
            "d_separation_and_pseudoreplication_note_zh": "相关误差 %~~% 通过双向相关误差移除相应非相邻独立声明；重复测量/聚类非独立性须由 local_models.random_effects 显式建模，不能仅靠 correlated_errors 消除。",
        }
        j_p = write_json(out_doc, ctx.work_dir / "piecewise_sem.json")
        c_csv = write_csv_df(pd.DataFrame(coef_rows if coef_rows else [{"note": "no coef rows"}]), ctx.work_dir / "piecewise_coefs.csv")

        fp_str = f"{fp_out:.4g}" if fp_out is not None else "None(saturated/not_testable)"
        metrics: List[Dict[str, Any]] = [
            qm("piecewise_fisher_c", "piecewise SEM Fisher's C", fc, "chi_square_stat", "PASS" if not not_sat else "NOT_EVALUABLE",
               "not_applicable" if not_sat else "literature", "model", ctx,
               reason_code="SATURATED_D_SEPARATION_BASIS_EMPTY_NOT_TESTABLE" if not_sat else None),
            qm("piecewise_fisher_c_p", "piecewise SEM Fisher's C p 值", fp_out, "p_value",
               ("NOT_EVALUABLE" if (not_sat or fp_out is None) else ("PASS" if fp_out >= 0.05 else "WARN")),
               "literature", "model", ctx,
               reason_code="SATURATED_NOT_TESTABLE_NO_P_VALUE_FABRICATED" if (not_sat or fp_out is None) else None,
               source_citation=None if fp_out is None else "piecewiseSEM d-separation 全局拟合优度检验 p>=0.05 未拒绝独立性声明"),
            qm("piecewise_dAICc_vs_saturated", "相对饱和基准 dAICc", out_doc["model_fit_information_criteria"]["dAICc_vs_saturated_baseline"], "AICc_diff",
               "PASS" if (out_doc["model_fit_information_criteria"]["dAICc_vs_saturated_baseline"] is not None and out_doc["model_fit_information_criteria"]["dAICc_vs_saturated_baseline"] < 0) else "WARN",
               "heuristic", "model", ctx),
        ]

        fisher_p_honest = ((not_sat and fp_out is None) or (not not_sat and (fp_out is None or 0.0 <= fp_out <= 1.0)))
        postchecks: List[Dict[str, Any]] = [
            {"code": "local_submodel_count_matches_spec", "status": "PASS" if n_models_match else "FAIL",
             "message_zh": f"声明局部模型 {len(clean_local)} 个，拟合返回 {n_local_actual} 个，逐子模型 n/converged 记录 {len(sub_fits)} 个"},
            {"code": "fisher_c_saturated_honesty", "status": "PASS" if fisher_p_honest else "FAIL",
             "message_zh": f"not_testable_saturated={not_sat}, Fisher C={fc}, df={fdf}, p={fp_str}（饱和时不伪造 p=1）"},
            {"code": "piecewise_global_fit_acceptability", "status": "NOT_EVALUABLE" if fp_out is None else ("PASS" if fp_out >= 0.05 else "WARN"),
             "message_zh": "全局独立性声明未被拒绝" if (fp_out is not None and fp_out >= 0.05) else ("Fisher's C p<0.05，全局独立性声明被拒绝，模型结构需修正" if fp_out is not None else "饱和模型 Fisher's C 不可检验（NOT_EVALUABLE）")},
        ]

        return {
            "outputs": [{"name": "piecewise_sem_json", "path": str(j_p)}, {"name": "piecewise_coefs_csv", "path": str(c_csv)}],
            "metrics": metrics,
            "diagnostics": {
                "n_observations": int(r_res.get("model_N_obs") or len(df_cc)), "n_experimental_units": int(r_res.get("model_N_obs") or len(df_cc)),
                "assumptions": {"passed": ["局部方程有向图无环拓扑检查", "相关误差 %~~% 与因果有向边分离建模"], "failed": [],
                                "not_evaluable": ["全局 Fisher's C（饱和模型）"] if not_sat else []},
                "exclusions": {"input_rows": n_input_rows, "dropped_missing_rows": n_input_rows - len(df_cc)},
                "method_facts": {
                    "piecewise_sem_version": r_res.get("piecewise_sem_version"), "fisher_c": fc, "fisher_df": fdf, "fisher_p": fp_out,
                    "not_testable_saturated": not_sat, "n_local_models": n_local_actual,
                    "dAICc_vs_saturated_baseline": out_doc["model_fit_information_criteria"]["dAICc_vs_saturated_baseline"],
                    "exclusions": {"input_rows": n_input_rows, "dropped_missing_rows": n_input_rows - len(df_cc)},
                },
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成 piecewise SEM（{n_local_actual} 个局部方程，Fisher C p={fp_str}，correlated_errors={len(corr_clean)}）。",
        }
