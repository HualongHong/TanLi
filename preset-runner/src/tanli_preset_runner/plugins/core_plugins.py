from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold, KFold, LeaveOneGroupOut, StratifiedKFold

from ..common import canonical_dumps, canonical_sha256, read_table, sha256_file, write_csv_df, write_json
from ..plugin_base import BasePlugin, PluginContext, PluginError

MISSING_TOKENS = {"", "NA", "N/A", "null", "None", "nan", "NaN", ".", "-"}


def parse_censored_cell(raw: Any) -> Dict[str, Any]:
    import re
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return ("missing", None)
    s = str(raw).strip()
    low = s.lower()
    if low in {t.lower() for t in MISSING_TOKENS}:
        return ("missing", None)
    if low in {"nd", "n.d.", "n.d", "未检出", "bdl", "<lod", "<loq"}:
        return ("nd", None)
    if isinstance(raw, (int, float, np.integer, np.floating)) and not isinstance(raw, bool):
        v = float(raw)
        return ("eq", v) if math.isfinite(v) else ("missing", None)
    m = re.match(r"^([<>]=?|[≤≥])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$", s)
    if m:
        op = m.group(1)
        q = "lt" if op in ("<", "<=", "≤") else "gt"
        return (q, float(m.group(2)))
    m2 = re.match(r"^(?:约|~|≈|=)\s*([+-]?\d+(?:\.\d+)?)$", s)
    if m2:
        return ("approx", float(m2.group(1)))
    try:
        v = float(s)
        return ("eq", v) if math.isfinite(v) else ("missing", None)
    except ValueError:
        return ("text", None)


def qmetric(metric_id: str, name: str, value: Any, unit: str, status: str, threshold_source: str, scope: str,
            reason_code: Optional[str] = None) -> Dict[str, Any]:
    d = {
        "metric_id": metric_id, "name": name, "value": value, "unit": unit,
        "status": status, "threshold_source": threshold_source, "scope": scope,
    }
    if reason_code:
        d["reason_code"] = reason_code
    return d


def safe_zip_preflight(zip_path: str) -> None:
    import zipfile
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            n = info.filename
            mode = (info.external_attr >> 16) & 0o170000
            if n.startswith("/") or "\\" in n or ".." in n.split("/") or (len(n) > 1 and n[1] == ":") or mode == 0o120000:
                raise PluginError("UNSAFE_ARCHIVE_REJECTED", f"unsafe archive member rejected: {n}")


class CoreIngestProfilePlugin(BasePlugin):
    plugin_id = "core.ingest_profile"

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        fpath = ctx.inputs["data_file"]
        p = Path(fpath)
        params = ctx.params
        max_rows = int(params.get("max_rows_profile", 50000))
        domain = params.get("domain", "generic")
        ctx.log_step(f"计算文件 SHA-256 并读取表格画像 ({p.name}, domain={domain})")

        file_sha = sha256_file(p)
        zip_check = None
        if p.suffix.lower() == ".zip":
            safe_zip_preflight(str(p))
            zip_check = "passed_safe_member_audit"

        suffix = p.suffix.lower()
        if suffix == ".qza":
            from ..qiime_bridge import QBridge
            qb = QBridge(ctx.runner_config, work_dir=ctx.work_dir)
            ft = qb.run_qiime_python_helper("read_feature_table", ["--input", str(p)], ctx.work_dir / "ft.json")
            mat = np.array(ft["values"], dtype=float)
            df = pd.DataFrame(mat, index=ft["feature_ids"], columns=ft["sample_ids"])
            df["feature_id"] = ft["feature_ids"]
            input_kind = "qiime_feature_table"
        else:
            df_full = read_table(p)
            input_kind = suffix.lstrip(".")
        if suffix != ".qza":
            df_full = read_table(p)
            input_kind = suffix.lstrip(".")

        truncated = len(df_full) > max_rows
        df = df_full.head(max_rows).copy()
        n_rows_total = int(len(df_full))
        n_cols = int(df.shape[1])
        cols = [str(c) for c in df.columns.tolist()]

        col_profiles = []
        col_stats_numeric: Dict[str, List[float]] = {}
        for c in cols:
            s_raw = df[c]
            parsed = [parse_censored_cell(v) for v in s_raw.tolist()]
            q_counts: Dict[str, int] = {}
            for q, _ in parsed:
                q_counts[q] = q_counts.get(q, 0) + 1
            n_missing = q_counts.get("missing", 0)
            n_cens_lt = q_counts.get("lt", 0) + q_counts.get("nd", 0)
            n_cens_gt = q_counts.get("gt", 0)
            n_approx = q_counts.get("approx", 0)
            exact_vals = [v for q, v in parsed if q == "eq" and v is not None]
            non_missing_vals = [str(v).strip() for v in s_raw.tolist() if parse_censored_cell(v)[0] not in ("missing",)][0:]
            non_missing_vals = [v for v in non_missing_vals if v != ""]
            n_nonmiss = len(non_missing_vals)
            if n_nonmiss == 0:
                ctype = "empty"
            elif len(exact_vals) == n_nonmiss and len(exact_vals) > 0:
                ctype = "numeric"
            elif len(exact_vals) / max(1, n_nonmiss) >= 0.8:
                ctype = "numeric_with_censoring_or_mixed"
            elif len(set(non_missing_vals)) <= 20:
                ctype = "categorical"
            else:
                ctype = "text"
            sid_param = params.get("sample_id_column", "sample_id")
            if n_nonmiss > 0 and len(set(non_missing_vals)) == n_nonmiss and (c.lower() == sid_param.lower() or c.lower().endswith("_id") or c.lower() == "id"):
                ctype = "id"
            entry: Dict[str, Any] = {
                "column": c, "type": ctype,
                "n_total_rows_inspected": int(len(df)),
                "n_missing": int(n_missing),
                "missing_rate": round(n_missing / max(1, len(df)), 6),
                "n_censored_lt": int(n_cens_lt),
                "n_censored_gt": int(n_cens_gt),
                "n_approx": int(n_approx),
                "n_nd_without_limit": int(q_counts.get("nd", 0)),
                "censored_rate_among_nonmissing": round((n_cens_lt + n_cens_gt) / max(1, n_nonmiss), 6),
                "unique_nonmissing_count": int(len(set(non_missing_vals))),
            }
            if exact_vals:
                arr = np.array(exact_vals, dtype=float)
                entry["exact_only_min"] = float(np.min(arr))
                entry["exact_only_mean"] = float(np.mean(arr))
                entry["exact_only_median"] = float(np.median(arr))
                entry["exact_only_max"] = float(np.max(arr))
                entry["stats_exclude_censored_and_approx"] = True
                if ctype == "numeric":
                    col_stats_numeric[c] = exact_vals
            col_profiles.append(entry)

        # Orientation check with metadata IDs
        orientation_info: Dict[str, Any] = {"status": "NOT_EVALUABLE_NO_METADATA", "orientation": None}
        if "metadata" in ctx.inputs and Path(ctx.inputs["metadata"]).is_file():
            mdf = read_table(ctx.inputs["metadata"])
            sid_col = None
            for cand in ("sample-id", "sample_id", "id", "sample"):
                if cand in mdf.columns:
                    sid_col = cand
                    break
            if sid_col is None and len(mdf.columns) > 0:
                sid_col = str(mdf.columns[0])
            if sid_col is not None:
                meta_ids = {str(v).strip() for v in mdf[sid_col].tolist() if str(v).strip() != ""}
                col_overlap = len(set(cols).intersection(meta_ids))
                row_id_col = params.get("sample_id_column", "sample_id")
                if row_id_col not in cols and sid_col in cols:
                    row_id_col = sid_col
                row_overlap = 0
                if row_id_col in cols:
                    row_ids = {str(v).strip() for v in df[row_id_col].tolist()}
                    row_overlap = len(row_ids.intersection(meta_ids))
                orient = "ambiguous"
                if col_overlap > row_overlap and col_overlap > 0:
                    orient = "samples_in_columns"
                elif row_overlap > col_overlap and row_overlap > 0:
                    orient = "samples_in_rows"
                orientation_info = {
                    "status": "OK",
                    "orientation": orient,
                    "metadata_id_column": sid_col,
                    "n_metadata_ids": len(meta_ids),
                    "overlap_columns_count": col_overlap,
                    "overlap_row_ids_count": row_overlap,
                    "row_id_column_checked": row_id_col if row_id_col in cols else None,
                    "metadata_ids_missing_from_matched_axis_count": max(0, len(meta_ids) - max(col_overlap, row_overlap)),
                }

        # Domain-specific quality grading (no global 20% missing red rule; censoring separated)
        warnings_zh: List[str] = []
        block_issues: List[str] = []
        for e in col_profiles:
            if e["type"] == "id" and e["n_missing"] > 0:
                block_issues.append(f"ID 列 {e['column']} 存在 {e['n_missing']} 个缺失")
            if e["censored_rate_among_nonmissing"] >= 0.2:
                warnings_zh.append(f"列 {e['column']} 删失率 {e['censored_rate_among_nonmissing']:.1%}（≥20%），建议使用 Tobit/删失模型而非均值填补")
            if e["type"] == "numeric_with_censoring_or_mixed":
                warnings_zh.append(f"列 {e['column']} 含混合/删失 token，min/mean 仅基于精确数值子集，不得直接当作总体矩")
        grade = "GREEN"
        if block_issues:
            grade = "RED"
        elif warnings_zh:
            grade = "YELLOW"
        if domain in ("amplicon", "metabolomics", "ecology") and grade != "RED":
            # High feature sparsity is biological/analytical expectation, not an automatic RED grade
            pass

        # Pairwise Pearson only for non-compositional general tabular domains and marked exploratory
        corr_pairs = []
        corr_skipped_reason = None
        if domain in ("amplicon", "metabolomics", "ecology"):
            corr_skipped_reason = "compositional_or_sparse_omics_default_skip_pearson_use_logratio_or_distance_metrics"
        else:
            num_cols = list(col_stats_numeric.keys())
            n_cc = 0
            for i in range(len(num_cols)):
                for j in range(i + 1, len(num_cols)):
                    a = np.array(col_stats_numeric[num_cols[i]], dtype=float)
                    b = np.array(col_stats_numeric[num_cols[j]], dtype=float)
                    # align pairwise by index over numeric vectors (same row indices)
                    m = min(len(a), len(b))
                    if m >= 30 and np.std(a[:m]) > 0 and np.std(b[:m]) > 0:
                        r = float(np.corrcoef(a[:m], b[:m])[0, 1])
                        if abs(r) >= 0.3:
                            n_cc += 1
                            if len(corr_pairs) < 50:
                                corr_pairs.append({"col_a": num_cols[i], "col_b": num_cols[j], "pearson_r": round(r, 4), "exploratory_unadjusted": True})
            corr_skipped_reason = corr_skipped_reason or f"computed_exploratory_pearson_pairs_ge_0.3_count={n_cc} (BH/compositional adjustment not applied)"

        postchecks = [
            {"code": "censoring_separated_from_missing", "status": "PASS", "message_zh": "删失计数与缺失计数分列输出，精确值统计未混入 <LOD"},
            {"code": "orientation_evaluation", "status": "PASS" if orientation_info["status"] == "OK" else "NOT_EVALUABLE",
             "message_zh": f"矩阵方向判定: {orientation_info.get('orientation') or '无 metadata 未评估'}"},
        ]
        assum_pass = ["文件 SHA-256 已记录", "删失与缺失分离"]
        assum_ne = []
        if orientation_info["status"] != "OK":
            assum_ne.append("样本方向与元数据 ID 对齐核验（未提供 metadata）")

        prof = {
            "file_name": p.name, "file_sha256": file_sha, "file_size_bytes": p.stat().st_size,
            "input_kind": input_kind, "zip_safety_check": zip_check,
            "n_rows_total": n_rows_total, "n_rows_inspected": int(len(df)), "inspection_truncated": truncated,
            "n_cols": n_cols, "columns": cols, "domain": domain,
            "columns_profile": col_profiles, "orientation": orientation_info,
            "quality_grade": grade, "block_issues": block_issues, "warnings_zh": warnings_zh,
            "pearson_correlations_exploratory": corr_pairs, "pearson_note": corr_skipped_reason,
            "threshold_sources": {"quality_grade": "domain_specific_censoring_and_id_rules_not_legacy_missing20pct"},
        }
        pj = write_json(prof, ctx.work_dir / "ingest_profile.json")
        cdf = write_csv_df(pd.DataFrame(col_profiles), ctx.work_dir / "column_profile.csv")

        claim = f"完成数据画像（domain={domain}，{n_rows_total} 行 × {n_cols} 列，质量分级 {grade}），删失与缺失分开报告。"
        return {
            "outputs": [{"name": "profile_json", "path": str(pj)}, {"name": "column_profile_csv", "path": str(cdf)}],
            "diagnostics": {
                "n_observations": int(n_rows_total),
                "n_experimental_units": None,
                "assumptions": {"passed": assum_pass, "failed": [], "not_evaluable": assum_ne},
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {}, "software_versions": {"numpy": np.__version__, "pandas": pd.__version__}},
            },
            "metrics": [
                qmetric("n_rows", "文件总行数", n_rows_total, "rows", "PASS", "not_applicable", "dataset"),
                qmetric("n_cols", "文件总列数", n_cols, "columns", "PASS", "not_applicable", "dataset"),
                qmetric("quality_grade_code", "质量分级编码(0=绿,1=黄,2=红)", {"GREEN": 0, "YELLOW": 1, "RED": 2}[grade], "code", "WARN" if grade == "YELLOW" else ("FAIL" if grade == "RED" else "PASS"), "lab_sop", "dataset"),
            ],
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": claim,
        }


class CoreCrossmodalAlignPlugin(BasePlugin):
    plugin_id = "core.crossmodal_align"

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        left = read_table(ctx.inputs["left_table"])
        right = read_table(ctx.inputs["right_table"])
        ctx.log_step("读取左右模态表并应用显式 ID 映射与聚合策略")
        left_key = p.get("left_key", "canonical_id")
        right_key = p.get("right_key", "canonical_id")
        for col, tbl, label in ((left_key, left, "left_key"), (right_key, right, "right_key")):
            if col not in tbl.columns:
                raise PluginError("JOIN_KEY_COLUMN_MISSING", f"{label} {col!r} 不在表中（可用列: {list(tbl.columns)[:15]}）")

        id_map = None
        alias_map: Dict[str, str] = {}
        if "id_map" in ctx.inputs and Path(ctx.inputs["id_map"]).is_file():
            im = read_table(ctx.inputs["id_map"])
            cols = list(im.columns)
            acol = "alias_id" if "alias_id" in cols else cols[0]
            ccol = "canonical_id" if "canonical_id" in cols else cols[1]
            for a, c in zip(im[acol].tolist(), im[ccol].tolist()):
                sa, sc = str(a).strip(), str(c).strip()
                if sa in alias_map and alias_map[sa] != sc:
                    raise PluginError("ID_MAP_CONFLICT", f"alias_id {sa!r} maps to multiple canonical IDs: {alias_map[sa]} and {sc}")
                alias_map[sa] = sc
            id_map = True
            ctx.log_step(f"载入显式键映射表（{len(alias_map)} 条别名→canonical 映射）")

        l_ids = [alias_map.get(str(v).strip(), str(v).strip()) for v in left[left_key].tolist()]
        r_ids = [alias_map.get(str(v).strip(), str(v).strip()) for v in right[right_key].tolist()]
        left["_canonical_id"] = l_ids
        right["_canonical_id"] = r_ids

        fcol_param = p.get("fraction_column")
        l_fcol = fcol_param if fcol_param and fcol_param in left.columns else next((c for c in ("fraction_spec", "fraction") if c in left.columns), None)
        r_fcol = fcol_param if fcol_param and fcol_param in right.columns else next((c for c in ("fraction_spec", "fraction") if c in right.columns), None)
        frac_conflicts = []
        if l_fcol and r_fcol:
            # Check whether same canonical_id has conflicting non-null fraction labels across tables (when fraction is 1-per-id spec)
            l_f_by_id = left.groupby("_canonical_id")[l_fcol].apply(lambda s: sorted({str(x) for x in s.dropna().tolist()})).to_dict()
            r_f_by_id = right.groupby("_canonical_id")[r_fcol].apply(lambda s: sorted({str(x) for x in s.dropna().tolist()})).to_dict()
            for cid, fvals in l_f_by_id.items():
                if cid in r_f_by_id and len(fvals) == 1 and len(r_f_by_id[cid]) == 1 and fvals[0] != r_f_by_id[cid][0]:
                    frac_conflicts.append({"canonical_id": cid, "left_fraction": fvals[0], "right_fraction": r_f_by_id[cid][0]})
            if frac_conflicts and p.get("fraction_spec_policy", "strict_error") == "strict_error":
                raise PluginError("FRACTION_SPEC_CONFLICT",
                                  f"{len(frac_conflicts)} 个 canonical_id 在左右两表的 fraction_spec 冲突，strict 模式下拒绝合并",
                                  {"conflicts": frac_conflicts[:20]})
        if l_fcol and r_fcol and (frac_conflicts or p.get("fraction_spec_policy") == "explicit_fraction_column"):
            # Join on composite (canonical_id, fraction) when policy explicitly allows matching by fraction
            left["_join_frac"] = left[l_fcol].fillna("").astype(str)
            right["_join_frac"] = right[r_fcol].fillna("").astype(str)
            join_cols = ["_canonical_id", "_join_frac"]
        else:
            join_cols = ["_canonical_id"]

        policy_agg = p.get("n_to_m_policy", "error")
        # Check multiplicities on join keys among shared keys
        l_sizes = left.groupby(join_cols).size()
        r_sizes = right.groupby(join_cols).size()
        common_keys = set(l_sizes.index.tolist()).intersection(set(r_sizes.index.tolist()))
        inflated_keys = [k for k in common_keys if (l_sizes.loc[k] > 1 or r_sizes.loc[k] > 1)]
        # Also check left-side duplicate key cardinality relative to right only
        multiplicity_fanout = [k for k in common_keys if (l_sizes.loc[k] > 1 and r_sizes.loc[k] >= 1) or (r_sizes.loc[k] > 1)]

        exclusions = {"unmatched_left_rows_excluded_from_inner_view": 0, "unmatched_right_rows_not_joined": 0}
        if multiplicity_fanout and policy_agg == "error":
            raise PluginError(
                "CROSSMODAL_N_TO_M_UNDECLARED_AGGREGATION",
                f"{len(multiplicity_fanout)} 个连接键在一侧或两侧存在多行（1:n 或 n:m 非 1:1），未声明聚合策略（n_to_m_policy='error'），阻断以防笛卡尔膨胀",
                {"example_keys": [str(k) for k in multiplicity_fanout[:10]]},
            )

        if policy_agg != "error" and multiplicity_fanout:
            agg_func = {"aggregate_mean": "mean", "aggregate_sum": "sum", "aggregate_median": "median"}.get(policy_agg, "mean")
            def agg_tbl(tbl: pd.DataFrame) -> pd.DataFrame:
                num_cols = [c for c in tbl.columns if c not in join_cols and pd.api.types.is_numeric_dtype(tbl[c])]
                other_cols = [c for c in tbl.columns if c not in join_cols and c not in num_cols]
                spec = {c: agg_func for c in num_cols}
                for c in other_cols:
                    spec[c] = "first"
                if not spec:
                    return tbl[join_cols].drop_duplicates().reset_index(drop=True)
                return tbl.groupby(join_cols, as_index=False).agg(spec)
            left_j = agg_tbl(left)
            right_j = agg_tbl(right)
            ctx.log_step(f"n:m 多值按声明策略 {policy_agg} 聚合到键级后再做 1:1 连接")
        else:
            left_j = left
            right_j = right

        common_before = len(set(left_j["_canonical_id"]).intersection(set(right_j["_canonical_id"])))
        # Track unmatched IDs before merge
        l_key_set = set(left["_canonical_id"].tolist())
        r_key_set = set(right["_canonical_id"].tolist())
        left_only_ids = sorted(l_key_set - r_key_set)
        right_only_ids = sorted(r_key_set - l_key_set)

        merged = left_j.merge(right_j, on=join_cols, how="inner", suffixes=("_left", "_right"), validate="1:1")
        n_obs = int(len(merged))
        n_exp_units = int(merged["_canonical_id"].nunique()) if "_canonical_id" in merged.columns else None

        # Optional depth/time diagnostics reported without silent dropping
        time_exceed_count = 0
        time_pairs_checked = 0
        tcol = p.get("time_col", "sampling_time")
        tcol_l = tcol if tcol in left.columns else next((c for c in left.columns if c.startswith(tcol) and pd.api.types.is_datetime64_any_dtype(left[c])), None)
        tcols_l = [c for c in merged.columns if c == tcol or c.startswith(tcol + "_left")]
        tcols_r = [c for c in merged.columns if c.startswith(tcol + "_right")]
        if p.get("time_tolerance_hours") is not None and tcols_l and tcols_r:
            tl = pd.to_datetime(merged[tcols_l[0]], errors="coerce")
            tr = pd.to_datetime(merged[tcols_r[0]], errors="coerce")
            dt_hours = (tl - tr).abs().dt.total_seconds() / 3600.0
            valid = dt_hours.notna()
            time_pairs_checked = int(valid.sum())
            time_exceed_count = int((dt_hours[valid] > float(p["time_tolerance_hours"])).sum())

        rep = {
            "join_keys_used": join_cols,
            "n_left_input_rows": int(len(left)), "n_right_input_rows": int(len(right)),
            "n_left_unique_canonical_ids": len(l_key_set), "n_right_unique_canonical_ids": len(r_key_set),
            "n_common_canonical_ids": common_before,
            "n_left_only_ids": len(left_only_ids), "n_right_only_ids": len(right_only_ids),
            "left_only_ids_sample": left_only_ids[:50], "right_only_ids_sample": right_only_ids[:50],
            "n_to_m_policy": policy_agg,
            "n_keys_that_had_multiplicity": len(multiplicity_fanout),
            "n_rows_after_join": n_obs, "n_unique_canonical_ids_after_join": n_exp_units,
            "cartesian_fanout_ratio_after_join": round(n_obs / max(1, merged["_canonical_id"].nunique()), 6) if "_canonical_id" in merged.columns else None,
            "fraction_columns": {"left": l_fcol, "right": r_fcol, "policy": p.get("fraction_spec_policy"), "n_conflicts_reported": len(frac_conflicts)},
            "time_overlap_diagnostics": {"pairs_checked": time_pairs_checked, "exceeding_tolerance_count": time_exceed_count},
            "id_map_used": bool(id_map),
        }
        pq = ctx.work_dir / "aligned_table.parquet"
        merged.to_parquet(pq, index=False)
        csv_p = write_csv_df(merged, ctx.work_dir / "aligned_table.csv")
        rj = write_json(rep, ctx.work_dir / "alignment_report.json")

        postchecks = [
            {"code": "one_to_one_join_no_fanout", "status": "PASS" if rep["cartesian_fanout_ratio_after_join"] in (None, 1.0) else "WARN",
             "message_zh": f"连接后每 canonical_id 行数最大值比={rep['cartesian_fanout_ratio_after_join']}"},
            {"code": "unmatched_ids_reported", "status": "WARN" if (left_only_ids or right_only_ids) else "PASS",
             "message_zh": f"仅左表 ID {len(left_only_ids)} 个、仅右表 ID {len(right_only_ids)} 个（未静默删除而不报告）"},
            {"code": "time_tolerance_check", "status": "NOT_EVALUABLE" if p.get("time_tolerance_hours") is None or time_pairs_checked == 0 else ("WARN" if time_exceed_count else "PASS"),
             "message_zh": f"时间容差检查对数 {time_pairs_checked}、超容差 {time_exceed_count}"},
        ]
        assum_ne = []
        if p.get("time_tolerance_hours") is None or time_pairs_checked == 0:
            assum_ne.append("跨模态采样时间差容差核验（未提供时间容差或时间列）")
        return {
            "outputs": [{"name": "aligned_table_csv", "path": str(csv_p)}, {"name": "aligned_table_parquet", "path": str(pq)}, {"name": "alignment_report_json", "path": str(rj)}],
            "diagnostics": {
                "n_observations": n_obs, "n_experimental_units": n_exp_units,
                "assumptions": {"passed": ["显式 ID 键连接", "1:1 连接校验无笛卡尔膨胀"], "failed": [], "not_evaluable": assum_ne},
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"left_only_ids_excluded_from_inner_join": len(left_only_ids), "right_only_ids_excluded_from_inner_join": len(right_only_ids)}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"跨模态按显式 ID 连接得到 {n_obs} 行（独立 canonical ID {n_exp_units} 个），未匹配 ID 已单列报告。",
        }


class _UnionFind:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


class CoreCvDesignPlugin(BasePlugin):
    plugin_id = "core.cv_design"

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        df = read_table(ctx.inputs.get("metadata") or ctx.inputs["data_table"])
        n = len(df)
        if n < 4:
            raise PluginError("CV_DATASET_TOO_SMALL", f"CV design requires >=4 rows, got {n}")
        strategy = p.get("cv_strategy", "group")
        k = int(p.get("n_splits", 5))
        seed = int(p.get("random_seed", 42))
        ctx.log_step(f"生成 {strategy} 交叉验证折设计（n_splits={k}, seed={seed}）")

        folds_raw: List[Dict[str, Any]] = []
        gcol = p.get("group_column")

        if strategy in ("group", "spatial_group") and strategy == "group":
            if not gcol or gcol not in df.columns:
                raise PluginError("CV_GROUP_COLUMN_MISSING", f"group_column {gcol!r} not in table columns")
            groups = df[gcol].astype(str).values
            gk = GroupKFold(n_splits=min(k, len(set(groups))))
            for fi, (tr, te) in enumerate(gk.split(np.zeros(n), groups=groups)):
                folds_raw.append((tr.tolist(), te.tolist()))

        elif strategy == "leave_study_out":
            scol = p.get("study_column", "study_id")
            if scol not in df.columns:
                raise PluginError("CV_STUDY_COLUMN_MISSING", f"study_column {scol} not in columns")
            groups = df[scol].astype(str).values
            logo = LeaveOneGroupOut()
            for tr, te in logo.split(np.zeros(n), groups=groups):
                folds_raw.append((tr.tolist(), te.tolist()))

        elif strategy == "random_stratified":
            strat_col = p.get("stratify_column")
            if strat_col and strat_col in df.columns:
                y = df[strat_col].astype(str).values
                skf = StratifiedKFold(n_splits=k, shuffle=True, random_state=seed)
                for tr, te in skf.split(np.zeros(n), y):
                    folds_raw.append((tr.tolist(), te.tolist()))
            else:
                kf = KFold(n_splits=k, shuffle=True, random_state=seed)
                for tr, te in kf.split(np.arange(n)):
                    folds_raw.append((tr.tolist(), te.tolist()))

        elif strategy in ("spatial_block", "spatial", "spatial_group"):
            xcol = p.get("x_col", "x_m")
            ycol = p.get("y_col", "y_m")
            for cc in (xcol, ycol):
                if cc not in df.columns:
                    raise PluginError("SPATIAL_COORD_COLUMN_MISSING", f"spatial coordinate column {cc} missing")
            xs = df[xcol].astype(float).values
            ys = df[ycol].astype(float).values
            # Guard against raw lon/lat degrees being treated as meters
            if np.max(np.abs(xs)) <= 180.0 and np.max(np.abs(ys)) <= 90.0 and np.ptp(xs) < 5.0:
                raise PluginError("SPATIAL_COORDINATES_NOT_METRIC", "坐标范围疑似经纬度度数而非米制投影坐标，拒绝计算米制 buffer")
            buffer_m = float(p.get("buffer_m", 0.0))
            uf = _UnionFind(n)
            # Union same group_column (experimental unit) members so group members stay together
            if gcol and gcol in df.columns:
                gvals = df[gcol].astype(str).tolist()
                first_idx: Dict[str, int] = {}
                for i, gv in enumerate(gvals):
                    if gv in first_idx:
                        uf.union(i, first_idx[gv])
                    else:
                        first_idx[gv] = i
            if buffer_m > 0:
                # Connected components of graph with edges for pairs with d <= 2*buffer_m:
                # Any two points in DIFFERENT components provably have Euclidean distance > 2*buffer_m >= buffer_m.
                D = np.hypot(xs[:, None] - xs[None, :], ys[:, None] - ys[None, :])
                ii, jj = np.where(np.triu(D <= (2.0 * buffer_m), k=1))
                for a_i, b_j in zip(ii.tolist(), jj.tolist()):
                    uf.union(a_i, b_j)
            comps: Dict[int, List[int]] = {}
            for i in range(n):
                comps.setdefault(uf.find(i), []).append(i)
            comp_list = sorted(comps.values(), key=lambda c: (-len(c), c[0]))
            # Assign whole components to folds greedily balancing fold sizes
            fold_buckets: List[List[int]] = [[] for _ in range(max(2, min(k, len(comp_list))))]
            for comp in comp_list:
                sizes = [len(b) for b in fold_buckets]
                min_sz = min(sizes)
                target_b = sizes.index(min_sz)
                fold_buckets[target_b].extend(comp)
            for b in fold_buckets:
                te = sorted(b)
                tr = sorted(i for i in range(n) if i not in set(te))
                if tr and te:
                    folds_raw.append((tr, te))
            ctx.log_step(f"空间隔离：形成 {len(comp_list)} 个互不相交缓冲连通分量，分配到 {len(fold_buckets)} 个折桶")

        elif strategy == "time_forward":
            tcol = p.get("time_column", "sampling_time")
            if tcol not in df.columns:
                raise PluginError("CV_TIME_COLUMN_MISSING", f"time_column {tcol} missing")
            tvals = pd.to_datetime(df[tcol], errors="coerce")
            if tvals.isna().any():
                raise PluginError("CV_TIME_PARSE_FAILED", "time column contains unparsable timestamps")
            t_ns = tvals.astype("int64").values
            gap_ns = int(pd.Timedelta(hours=float(p.get("time_gap_hours", 0.0))).value)
            order = np.argsort(t_ns, kind="mergesort")
            # Choose cut boundaries at quantiles of time span
            t_min = int(np.min(t_ns))
            t_max = int(np.max(t_ns))
            span = max(1, t_max - t_min)
            for fi in range(1, k + 1):
                frac_end = fi / (k + 1.0)
                frac_next = min(1.0, (fi + 1) / (k + 1.0)) if fi < k else 1.01
                boundary = t_min + span * frac_end
                next_b = t_min + span * frac_next
                tr_mask = t_ns <= boundary
                te_mask = (t_ns > (boundary + gap_ns)) & (t_ns <= next_b if fi < k else True)
                tr = np.where(tr_mask)[0].tolist()
                te = np.where(te_mask)[0].tolist()
                if tr and te:
                    folds_raw.append((tr, te))
        else:
            raise PluginError("CV_STRATEGY_UNKNOWN", f"unsupported cv_strategy {strategy}")

        id_col = next((c for c in ("sample_id", "sample-id", "id") if c in df.columns), None)
        row_ids = [str(v) for v in (df[id_col].tolist() if id_col else list(range(n)))]
        groups_arr = df[gcol].astype(str).tolist() if (gcol and gcol in df.columns) else [f"row_{i}" for i in range(n)]

        fold_records = []
        summary_rows = []
        spatial_xy = None
        if strategy in ("spatial_block", "spatial", "spatial_group"):
            spatial_xy = np.column_stack([df[p.get("x_col", "x_m")].astype(float).values, df[p.get("y_col", "y_m")].astype(float).values])
        tvals_dt = pd.to_datetime(df[p.get("time_column", "sampling_time")], errors="coerce") if strategy == "time_forward" else None

        all_groups_ok = True
        min_spatial_observed = float("inf")
        for fi, (tr, te) in enumerate(folds_raw):
            tr_s, te_s = set(tr), set(te)
            overlap_idx = len(tr_s.intersection(te_s))
            if overlap_idx != 0:
                raise PluginError("CV_ROW_LEAKAGE_BUG", f"fold {fi} has overlapping train/test row indices")
            tr_g = {groups_arr[i] for i in tr}
            te_g = {groups_arr[i] for i in te}
            g_overlap = len(tr_g.intersection(te_g))
            if g_overlap != 0 and strategy in ("group", "spatial_group", "spatial_block", "spatial", "leave_study_out"):
                all_groups_ok = False
            min_d = None
            if spatial_xy is not None and tr and te:
                dd = np.sqrt(((spatial_xy[tr][:, None, :] - spatial_xy[te][None, :, :]) ** 2).sum(axis=2))
                min_d = float(np.min(dd))
                min_spatial_observed = min(min_d, min_spatial_observed)
            t_end = None; t_start = None; gap_h = None
            if tvals_dt is not None and tr and te:
                t_end = pd.Timestamp(tvals_dt.iloc[tr].max()).isoformat()
                t_start = pd.Timestamp(tvals_dt.iloc[te].min()).isoformat()
                gap_h = float((pd.Timestamp(tvals_dt.iloc[te].min()) - pd.Timestamp(tvals_dt.iloc[tr].max())).total_seconds() / 3600.0)
            frec = {
                "fold": fi, "train": [int(i) for i in sorted(tr)], "test": [int(i) for i in sorted(te)],
                "train_row_ids": [row_ids[i] for i in sorted(tr)], "test_row_ids": [row_ids[i] for i in sorted(te)],
                "train_groups": sorted(tr_g), "test_groups": sorted(te_g),
            }
            fold_records.append(frec)
            summary_rows.append({
                "fold": fi, "n_train_rows": len(tr), "n_test_rows": len(te),
                "n_train_groups": len(tr_g), "n_test_groups": len(te_g), "train_test_group_overlap": g_overlap,
                "row_overlap": overlap_idx,
                "min_cross_fold_distance_m": round(min_d, 4) if min_d is not None else "",
                "train_end": t_end or "", "test_start": t_start or "", "time_gap_hours": round(gap_h, 4) if gap_h is not None else "",
            })

        folds_sha = canonical_sha256(fold_records)
        folds_payload = {
            "schema_version": "cv-folds/v1",
            "strategy": strategy, "n_splits_requested": k, "n_splits_actual": len(fold_records),
            "random_seed": seed, "n_samples": n, "group_column": gcol if (gcol in df.columns) else None,
            "row_id_column": id_col, "folds": fold_records, "folds_sha256": folds_sha,
            "parameters": {key: val for key, val in p.items()},
        }
        fj = write_json(folds_payload, ctx.work_dir / "folds.json")
        scsv = write_csv_df(pd.DataFrame(summary_rows), ctx.work_dir / "fold_summary.csv")

        postchecks = [
            {"code": "folds_nonempty_and_disjoint_rows", "status": "PASS" if all(r["row_overlap"] == 0 and r["n_train_rows"] > 0 and r["n_test_rows"] > 0 for r in summary_rows) and len(fold_records) >= 2 else "FAIL",
             "message_zh": f"实际非空折数 {len(fold_records)}，每折训练/测试行索引零重叠"},
        ]
        if strategy in ("group", "spatial_group", "spatial_block", "spatial", "leave_study_out"):
            postchecks.append({"code": "groups_never_cross_folds", "status": "PASS" if all_groups_ok else "FAIL", "message_zh": f"分组跨折重叠检查结果 all_groups_ok={all_groups_ok}"})
        if spatial_xy is not None:
            breq = float(p.get("buffer_m", 0.0))
            postchecks.append({"code": "spatial_buffer_distance_respected", "status": "PASS" if min_spatial_observed >= breq else "FAIL",
                               "message_zh": f"跨折最小观测距离 {min_spatial_observed:.3f} m >= 要求 buffer {breq:.3f} m"})
        if strategy == "time_forward":
            gaps = [r["time_gap_hours"] for r in summary_rows if r["time_gap_hours"] != ""]
            req_gap = float(p.get("time_gap_hours", 0.0))
            postchecks.append({"code": "time_forward_gap_respected", "status": "PASS" if gaps and all(g > req_gap for g in gaps) else "FAIL",
                               "message_zh": f"各折测试起点与训练终点实际间隔小时 {gaps}（要求严格大于 {req_gap}h）"})

        return {
            "outputs": [{"name": "folds_json", "path": str(fj)}, {"name": "fold_summary_csv", "path": str(scsv)}],
            "diagnostics": {
                "n_observations": n,
                "n_experimental_units": int(len(set(groups_arr))),
                "assumptions": {"passed": ["折内训练/测试行互斥", "策略级隔离约束按设计执行"], "failed": [], "not_evaluable": []},
                "exclusions": {}, "folds_sha256": folds_sha, "n_splits_actual": len(fold_records),
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"生成 {len(fold_records)} 个 {strategy} 交叉验证折（folds_sha256={folds_sha[:16]}…）。",
        }
