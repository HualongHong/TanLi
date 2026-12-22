from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple


def evaluate_policy(action: str, context: Dict[str, Any]) -> Dict[str, Any]:
    ctx = dict(context or {})
    conditions: List[str] = []
    reasons: List[str] = []
    rule_ids: List[str] = []
    decision = "ALLOW"

    def deny(code: str, why: str) -> Dict[str, Any]:
        return {"decision": "DENY", "code": code, "conditions": conditions, "reasons_zh": [why], "rule_ids": ["POLICY_" + code]}

    if ctx.get("tombstoned"):
        return deny("SOURCE_WITHDRAWN_TOMBSTONE", "数据源或快照存在撤回墓碑标记，禁止继续使用旧缓存结果；需重新获取并核验上游。")
    if ctx.get("untrusted_pickle_request") and not ctx.get("signature_verified"):
        return deny("UNSIGNED_PICKLE_MODEL_BLOCKED", "未经签名验证的 sklearn pickle 模型存在代码执行风险，拒绝加载。")

    redist = ctx.get("redistribution_policy", "unknown")
    classification = ctx.get("classification", "internal")
    lic = ctx.get("license_spdx") or ctx.get("license") or ""

    if action in ("redistribute_source_snapshot", "export_source_raw", "external_llm_disclosure", "external_upload"):
        if redist == "prohibited" or "ODbL" in lic and ctx.get("odbl_derivative_share_open") is False:
            return deny("LICENSE_PROHIBITS_REDISTRIBUTION", "来源许可禁止再分发当前导出动作。")
        if classification in ("confidential", "unpublished") and action in ("external_llm_disclosure", "external_upload"):
            if ctx.get("human_g3_external_disclosure_approved"):
                decision = "ALLOW_WITH_CONDITIONS"
                conditions.extend(["only_deidentified_aggregate_summary_to_external_llm", "no_raw_rows_no_identifiers", "record_external_service_terms"])
                rule_ids.append("POL_CONF_G3_DISCLOSURE")
            else:
                return deny("UNPUBLISHED_CONFIDENTIAL_EXTERNAL_DISCLOSURE_DENIED", "未发表/机密数据禁止向外部 LLM 或外部服务披露原始或明细内容（根 README 第136行亦提示宿主条款决定数据流）。")
        elif redist == "restricted" and not ctx.get("human_g3_redistribution_approved"):
            return deny("RESTRICTED_REDISTRIBUTION_NEEDS_HUMAN_G3", "restricted 来源再分发需要显式 G3 人类批准。")

        if redist == "noncommercial_only" or "NonCommercial" in lic or "-NC-" in lic:
            if decision == "ALLOW":
                decision = "ALLOW_WITH_CONDITIONS"
            conditions.extend(["noncommercial_use_only", "must_attribute_original_source"])
            rule_ids.append("POL_NONCOMMERCIAL_LICENSE")
        if redist == "share_alike" or "ShareAlike" in lic or "-SA" in lic:
            if decision == "ALLOW":
                decision = "ALLOW_WITH_CONDITIONS"
            conditions.append("share_alike_derivative_under_compatible_license")
            rule_ids.append("POL_SHARE_ALIKE_LICENSE")
        if classification == "sensitive_coordinates" and action in ("export_source_raw", "external_llm_disclosure", "export_coordinates"):
            return deny("SENSITIVE_COORDINATES_RAW_EXPORT_DENIED", "敏感坐标分类禁止直接导出精确经纬度。")

    if action == "export_coordinates":
        if ctx.get("contains_coordinates"):
            grid = ctx.get("grid_deg") or ctx.get("grid_size")
            if not grid or float(grid) <= 0:
                if decision == "ALLOW":
                    decision = "ALLOW_WITH_CONDITIONS"
                conditions.append("spatial_generalization_grid_required_before_export")
                rule_ids.append("POL_SPATIAL_GENERALIZATION_REQUIRED")
        if ctx.get("min_cell_n") and ctx.get("cell_counts"):
            small = sum(1 for c in ctx["cell_counts"] if c < ctx["min_cell_n"])
            if small > 0 and not ctx.get("small_cell_suppression_applied"):
                if decision == "ALLOW":
                    decision = "ALLOW_WITH_CONDITIONS"
                conditions.append("suppress_cells_below_min_cell_n")
                rule_ids.append("POL_SMALL_CELL_SUPPRESSION")

    if not rule_ids:
        reasons.append("当前动作未触发额外限制规则；仍须遵守通用隐私与来源引用规范。")
    return {"decision": decision, "conditions": sorted(set(conditions)), "reasons_zh": reasons, "rule_ids": sorted(set(rule_ids))}


def generalize_coordinates(coords: List[Dict[str, float]], grid_deg: float) -> List[Dict[str, Any]]:
    if grid_deg is None or float(grid_deg) <= 0:
        raise ValueError("grid_deg must be > 0 for coordinate generalization")
    g = float(grid_deg)
    out = []
    for c in coords:
        lat = float(c["lat"])
        lon = float(c["lon"])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise ValueError("coordinate out of valid lon/lat range")
        lon_cell = math.floor(lon / g) * g + g / 2.0
        lat_cell = math.floor(lat / g) * g + g / 2.0
        out.append({
            "lat_generalized": round(lat_cell, 6),
            "lon_generalized": round(lon_cell, 6),
            "grid_deg": g,
            "cell_key": "grid:%.4f,%.4f" % (round(lon_cell, 4), round(lat_cell, 4)),
            "precision_note_zh": "已泛化到约 %.2f° 网格中心（高纬度经度向米距变短）；不输出原始精确坐标。" % g,
        })
    return out


def suppress_small_cells(rows: List[Dict[str, Any]], group_keys: List[str], min_cell_n: int = 5) -> Dict[str, Any]:
    if min_cell_n < 1:
        raise ValueError("min_cell_n must be >= 1")
    counts: Dict[Tuple[Any, ...], int] = {}
    for r in rows:
        k = tuple(r.get(gk) for gk in group_keys)
        counts[k] = counts.get(k, 0) + 1
    kept = []
    suppressed_keys = 0
    for r in rows:
        k = tuple(r.get(gk) for gk in group_keys)
        if counts[k] >= min_cell_n:
            kept.append(r)
    suppressed_groups = sum(1 for v in counts.values() if v < min_cell_n)
    suppressed_rows = sum(v for v in counts.values() if v < min_cell_n)
    return {
        "rows": kept,
        "n_input_rows": len(rows),
        "n_kept_rows": len(kept),
        "suppressed_group_count": suppressed_groups,
        "suppressed_row_count": suppressed_rows,
        "min_cell_n": min_cell_n,
        "rule_source": "heuristic_min_cell_threshold_not_a_complete_statistical_disclosure_control_guarantee",
    }
