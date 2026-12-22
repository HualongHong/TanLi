from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from ..common import bh_adjust, is_categorical_series_dtype
from ..plugin_base import PluginContext, PluginError
from ..schemas_util import validate_schema

_FORBIDDEN_SUBSTR = (";", "`", "system(", "source(", "library(", "require(", "$", "{", "}", "\n", "\r", "\\", "://", "<-", "=>")


def validate_metric(m: Dict[str, Any], ctx: PluginContext) -> Dict[str, Any]:
    validate_schema(m, "quality-metric-v1", ctx.runner_config)
    return m


def qm(metric_id: str, name: str, value: Any, unit: str, status: str, threshold_source: str, scope: str,
       ctx: Optional[PluginContext] = None, reason_code: Optional[str] = None,
       source_citation: Optional[str] = None, text_value: Optional[str] = None,
       n: Optional[int] = None, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    d: Dict[str, Any] = {
        "metric_id": metric_id, "name": name,
        "value": float(value) if isinstance(value, (int, float, np.number)) and not isinstance(value, bool) and math.isfinite(float(value)) else None,
        "unit": unit, "status": status, "threshold_source": threshold_source, "scope": scope,
    }
    if reason_code:
        d["reason_code"] = reason_code
    if source_citation:
        d["source_citation"] = source_citation
    if text_value is not None:
        d["text_value"] = str(text_value)
    if n is not None:
        d["n"] = int(n)
    if details is not None:
        d["details"] = details
    if ctx is not None:
        return validate_metric(d, ctx)
    return d


def holm_adjust(pvals: Sequence[Optional[float]]) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(pvals)
    idx = [(i, float(p)) for i, p in enumerate(pvals) if p is not None and math.isfinite(float(p))]
    m = len(idx)
    if m == 0:
        return out
    idx.sort(key=lambda t: t[1])
    prev = 0.0
    for rank0, (orig_i, pv) in enumerate(idx):
        val = min(1.0, max(prev, (m - rank0) * pv))
        out[orig_i] = val
        prev = val
    return out


def adjust_pvalues(pvals: Sequence[Optional[float]], method: str) -> Tuple[List[Optional[float]], str]:
    m_up = (method or "BH").upper()
    if m_up in ("BH", "FDR", "FDR_BH", "BH(FDR)"):
        return bh_adjust(list(pvals)), "BH"
    if method == "holm":
        return holm_adjust(pvals), "holm"
    if method == "none":
        return [None if p is None or not math.isfinite(float(p)) else float(p) for p in pvals], "none"
    raise PluginError("UNSUPPORTED_PARAMETER", f"unsupported multiple_testing method {method!r}")


def assert_safe_col_name(name: Any, allowed: Optional[set] = None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise PluginError("INVALID_COLUMN_NAME", f"column name must be non-empty string, got {name!r}")
    low = name.lower()
    for tok in _FORBIDDEN_SUBSTR:
        if tok.lower() in low:
            raise PluginError("FORMULA_INJECTION_REJECTED", f"forbidden token {tok!r} in column name {name!r}")
    if allowed is not None and name not in allowed:
        raise PluginError("COLUMN_NOT_IN_WHITELIST", f"column {name!r} not in whitelist ({len(allowed)} columns)")
    return name


def load_dict_param(value: Any, label: str) -> Dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        p = Path(value)
        if p.is_file():
            obj = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        s = value.strip()
        if s.startswith("{"):
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
    raise PluginError("INVALID_SPEC_PARAM", f"{label} must be an object or JSON file path")


def make_ascii_aliases(names: Sequence[str]) -> Tuple[Dict[str, str], Dict[str, str]]:
    out: Dict[str, str] = {}
    rev: Dict[str, str] = {}
    used = set()
    for i, col in enumerate(names):
        col_s = str(col)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", col_s or ""):
            cand = col_s
        else:
            slug = re.sub(r"[^A-Za-z0-9]+", "_", col_s or "").strip("_")
            cand = f"v_{slug}" if slug and slug[0].isalpha() else f"v_{i + 1}"
        base = cand
        k = 1
        while cand in used or cand.lower() in ("intercept", "y_outcome", "offset_col", "sample_id"):
            k += 1
            cand = f"{base}_{k}"
        used.add(cand)
        out[col_s] = cand
        rev[cand] = col_s
    return out, rev


def ascii_token(text: Any) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", str(text)).strip("_")
    if not s or s[0].isdigit():
        s = "l_" + s
    if re.search(r"[^A-Za-z0-9_]", str(text)):
        import hashlib
        s = s[:24] + "_" + hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:6]
    return s[:60]


def term_columns(t: Dict[str, Any]) -> List[str]:
    cols = t.get("columns")
    if cols is None and t.get("column") is not None:
        cols = [t["column"]]
    if not isinstance(cols, list) or not cols:
        raise PluginError("EMPTY_TERM_COLUMNS", f"model term {t} requires non-empty column(s)")
    return [str(c) for c in cols]


def normalize_model_spec(model_spec: Dict[str, Any], df_columns: Sequence[str],
                         allow_smooth: bool = False) -> Dict[str, Any]:
    ms = load_dict_param(model_spec, "model_spec")
    allowed = set(df_columns)
    outcome = ms.get("outcome") or ms.get("response")
    outcome = assert_safe_col_name(outcome, allowed)
    raw_terms = ms.get("terms")
    if raw_terms is None and ms.get("predictors"):
        raw_terms = [{"kind": "main", "column": c} for c in ms["predictors"]]
    if not isinstance(raw_terms, list) or not raw_terms:
        raise PluginError("MODEL_SPEC_TERMS_REQUIRED", "model_spec.terms must be a non-empty list")

    ref_levels_in = ms.get("reference_levels") if isinstance(ms.get("reference_levels"), dict) else {}
    cols_to_alias: List[str] = [outcome]
    clean_terms: List[Dict[str, Any]] = []
    for t in raw_terms:
        if not isinstance(t, dict):
            raise PluginError("INVALID_TERM", "each model_spec term must be an object")
        kind = t.get("kind", "main")
        if kind not in ("main", "interaction", "smooth", "tensor", "offset", "random_intercept"):
            raise PluginError("UNSUPPORTED_PARAMETER", f"unsupported model term kind {kind!r}")
        if kind in ("smooth", "tensor", "random_intercept") and not allow_smooth:
            raise PluginError("UNSUPPORTED_PARAMETER", f"term kind {kind!r} requires GAM target (not supported for GLM preset)")
        cols = term_columns(t)
        for c in cols:
            assert_safe_col_name(c, allowed)
            if c not in cols_to_alias:
                cols_to_alias.append(c)
        by_c = t.get("by")
        if by_c:
            assert_safe_col_name(by_c, allowed)
            if by_c not in cols_to_alias:
                cols_to_alias.append(by_c)
        clean: Dict[str, Any] = {"kind": kind, "columns": cols}
        for opt in ("bs", "k", "smooth_type", "full_factorial", "by"):
            if opt in t and t[opt] is not None:
                clean[opt] = t[opt]
        if kind == "smooth":
            bs = clean.get("bs", "tp")
            if bs not in ("tp", "cr", "cs", "ts", "cc", "re"):
                raise PluginError("UNSUPPORTED_BS", f"smooth basis bs={bs!r} not in certified whitelist")
            clean["bs"] = bs
            if "k" in clean and (not isinstance(clean["k"], int) or clean["k"] < 3):
                raise PluginError("INVALID_SMOOTH_K", "smooth k must be integer >= 3")
        if kind == "tensor":
            st = clean.get("smooth_type", "te")
            if st not in ("te", "ti"):
                raise PluginError("UNSUPPORTED_PARAMETER", "tensor smooth_type must be 'te' or 'ti'")
            clean["smooth_type"] = st
        clean_terms.append(clean)

    for k_ref in ref_levels_in:
        assert_safe_col_name(k_ref, allowed)
        if k_ref not in cols_to_alias:
            cols_to_alias.append(k_ref)

    aliases, rev_aliases = make_ascii_aliases(cols_to_alias)
    r_terms: List[Dict[str, Any]] = []
    for ct in clean_terms:
        rt: Dict[str, Any] = {"kind": ct["kind"]}
        if ct["kind"] == "main" or ct["kind"] == "offset":
            rt["column"] = aliases[ct["columns"][0]]
            rt["columns"] = [aliases[ct["columns"][0]]]
        else:
            rt["columns"] = [aliases[c] for c in ct["columns"]]
        for opt in ("bs", "k", "smooth_type", "full_factorial"):
            if opt in ct:
                rt[opt] = ct[opt]
        if "by" in ct:
            rt["by"] = aliases[ct["by"]]
        r_terms.append(rt)

    ref_alias_map = {aliases[k]: str(v) for k, v in ref_levels_in.items()}
    return {
        "outcome": outcome,
        "outcome_alias": aliases[outcome],
        "terms": clean_terms,
        "r_terms": r_terms,
        "aliases": aliases,
        "reverse_aliases": rev_aliases,
        "reference_levels": ref_alias_map,
        "intercept": ms.get("intercept", True),
    }


def is_categorical_series(s: pd.Series, force_cat: bool = False) -> bool:
    return bool(force_cat or is_categorical_series_dtype(s))


def build_design_matrix(df_cc: pd.DataFrame, spec_norm: Dict[str, Any],
                        extra_ref_levels: Optional[Dict[str, str]] = None) -> Tuple[pd.DataFrame, np.ndarray, List[Dict[str, Any]], Dict[str, List[str]], List[str]]:
    """Deterministic treatment-contrast design matrix with ASCII names and explicit human labels."""
    aliases = spec_norm["aliases"]
    ref_map = dict(spec_norm.get("reference_levels") or {})
    for k, v in (extra_ref_levels or {}).items():
        if k in aliases:
            ref_map[aliases[k]] = str(v)
        else:
            assert_safe_col_name(k)
            ref_map[k] = str(v)

    cat_cols: Dict[str, List[str]] = {}
    term_col_lists: List[Tuple[Dict[str, Any], List[str]]] = []
    for t in spec_norm["terms"]:
        kind = t["kind"]
        cols = t["columns"]
        if kind == "offset":
            term_col_lists.append((t, []))
            continue
        blocks_per_col = []
        for c in cols:
            ac = aliases[c]
            s = df_cc[c]
            force_cat = ac in ref_map or c in (spec_norm.get("categorical_columns") or [])
            if is_categorical_series(s, force_cat=force_cat):
                non_na = [str(v) for v in s.dropna().unique().tolist()]
                lv_sorted = sorted(non_na)
                ref = ref_map.get(ac)
                if ref is not None:
                    if ref not in lv_sorted:
                        raise PluginError("REFERENCE_LEVEL_NOT_OBSERVED", f"reference level {ref!r} not observed for {c!r}")
                    lv_sorted = [ref] + [x for x in lv_sorted if x != ref]
                if len(lv_sorted) < 2:
                    raise PluginError("CATEGORICAL_COLUMN_SINGLE_LEVEL", f"categorical column {c!r} has <2 levels in complete cases")
                cat_cols[c] = lv_sorted
                blk = []
                for lv in lv_sorted[1:]:
                    dname = f"{ac}__{ascii_token(lv)}"
                    vals = (s.astype(str) == lv).to_numpy(dtype=float)
                    blk.append((dname, vals, f"{c}={lv}"))
                blocks_per_col.append(blk)
            else:
                vals = pd.to_numeric(s, errors="raise").to_numpy(dtype=float)
                blk = [(ac, vals, f"{c}")]
                blocks_per_col.append(blk)

        expanded: List[Tuple[str, np.ndarray, str]] = []
        full_fac = t.get("full_factorial", True)
        if kind == "main":
            expanded = list(blocks_per_col[0])
        elif kind == "interaction":
            subsets = []
            if full_fac:
                for r in range(1, len(blocks_per_col) + 1):
                    import itertools
                    for comb in itertools.combinations(range(len(blocks_per_col)), r):
                        subsets.append(comb)
            else:
                subsets = [tuple(range(len(blocks_per_col)))]
            import itertools
            for comb in subsets:
                sub_blks = [blocks_per_col[i] for i in comb]
                for prod in itertools.product(*sub_blks):
                    nm = "*".join(p[0] for p in prod)
                    arr = np.ones(len(df_cc), dtype=float)
                    for p in prod:
                        arr = arr * p[1]
                    lbl = " × ".join(p[2] for p in prod)
                    expanded.append((nm, arr, lbl))
        else:
            raise PluginError("UNSUPPORTED_PARAMETER", f"term kind {kind} not supported in linear GLM design")
        term_col_lists.append((t, expanded))

    cols_dict: Dict[str, np.ndarray] = {}
    col_meta: List[Dict[str, Any]] = []
    if spec_norm.get("intercept", True):
        cols_dict["Intercept"] = np.ones(len(df_cc), dtype=float)
        col_meta.append({"name": "Intercept", "human_label": "Intercept (参考水平截距)", "is_intercept": True, "role": "intercept"})
    for t, expanded in term_col_lists:
        for nm, vals, lbl in expanded:
            base_nm = nm
            k = 1
            final_nm = nm
            while final_nm in cols_dict:
                k += 1
                final_nm = f"{base_nm}_{k}"
            cols_dict[final_nm] = vals
            col_meta.append({"name": final_nm, "human_label": lbl, "is_intercept": False, "term_kind": t["kind"]})

    X_df = pd.DataFrame(cols_dict, index=df_cc.index)
    off_cols = [aliases[c] for t in spec_norm["terms"] if t["kind"] == "offset" for c in t["columns"]]
    off_sum = np.zeros(len(df_cc), dtype=float)
    for ac in off_cols:
        orig = spec_norm["reverse_aliases"].get(ac, ac)
        off_sum = off_sum + pd.to_numeric(df_cc[orig], errors="raise").to_numpy(dtype=float)
    offset_arr = off_sum
    return X_df, offset_arr, col_meta, cat_cols, off_cols


def firth_logistic_fit(X: np.ndarray, y: np.ndarray, max_iter: int = 200, tol: float = 1e-7) -> Dict[str, Any]:
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)

    def loglik_and_info(beta: np.ndarray) -> Tuple[float, np.ndarray, np.ndarray]:
        eta = np.clip(X @ beta, -40.0, 40.0)
        p = 1.0 / (1.0 + np.exp(-eta))
        ll = float(np.sum(y * np.log(np.clip(p, 1e-15, 1.0)) + (1.0 - y) * np.log(np.clip(1.0 - p, 1e-15, 1.0))))
        w = np.maximum(p * (1.0 - p), 1e-12)
        info = X.T @ (X * w[:, None])
        sign, logdet = np.linalg.slogdet(info)
        pll = ll + 0.5 * float(logdet) if sign > 0 else -1e300
        try:
            i_inv = np.linalg.pinv(info)
            h = w * np.einsum("ij,jk,ik->i", X, i_inv, X)
        except Exception:
            h = np.zeros_like(p)
        u = X.T @ (y - p + h * (0.5 - p))
        return pll, u, info

    beta = np.zeros(X.shape[1], dtype=float)
    pll, u, info = loglik_and_info(beta)
    converged = False
    steps_taken = 0
    for it in range(1, max_iter + 1):
        steps_taken = it
        try:
            step = np.linalg.solve(info, u)
        except np.linalg.LinAlgError:
            step = np.linalg.pinv(info) @ u
        norm_s = float(np.max(np.abs(step)))
        if norm_s > 5.0:
            step = step * (5.0 / norm_s)
        t = 1.0
        accepted = False
        for _ in range(30):
            cand = beta + t * step
            pll_c, u_c, info_c = loglik_and_info(cand)
            if pll_c >= pll - 1e-10:
                beta, pll, u, info = cand, pll_c, u_c, info_c
                accepted = True
                break
            t *= 0.5
        if not accepted:
            break
        if float(np.max(np.abs(t * step))) < tol:
            converged = True
            break
    cov = np.linalg.pinv(info)
    se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    return {
        "converged": converged, "iterations": steps_taken, "penalized_loglik": pll,
        "coefficients": beta.tolist(), "std_errors": se.tolist(),
    }
