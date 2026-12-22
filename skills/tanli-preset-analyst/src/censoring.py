from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

_MISSING_TOKENS = {"", "na", "n/a", "null", "none", "nan", ".", "-"}
_ND_TOKENS = {"nd", "n.d.", "n.d", "未检出", "未检测到", "below detection", "bdl", "below lod", "<lod", "<loq"}


def parse_censored_value(raw: Any) -> Dict[str, Any]:
    raw_display = "" if raw is None else str(raw)
    if raw is None:
        return {"qualifier": "missing", "limit_value": None, "numeric_value": None, "raw_display": raw_display}
    s = raw_display.strip()
    low = s.lower()
    if low in _MISSING_TOKENS:
        return {"qualifier": "missing", "limit_value": None, "numeric_value": None, "raw_display": raw_display}
    if low in _ND_TOKENS:
        return {"qualifier": "nd", "limit_value": None, "numeric_value": None, "raw_display": raw_display}
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        v = float(raw)
        return {"qualifier": "eq", "limit_value": None, "numeric_value": v if math.isfinite(v) else None, "raw_display": raw_display}

    m = re.match(r"^([<>]=?|[≤≥])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$", s)
    if m:
        op, num = m.group(1), float(m.group(2))
        if op in ("<", "<=", "≤"):
            q = "lt"
        else:
            q = "gt"
        return {"qualifier": q, "limit_value": num, "numeric_value": None, "raw_display": raw_display}

    m2 = re.match(r"^(?:约|~|≈|≈|=)\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$", s)
    if m2:
        return {"qualifier": "approx", "limit_value": None, "numeric_value": float(m2.group(1)), "raw_display": raw_display}

    try:
        v = float(s)
        if math.isfinite(v):
            return {"qualifier": "eq", "limit_value": None, "numeric_value": v, "raw_display": raw_display}
    except ValueError:
        pass
    return {"qualifier": "text_unparsed", "limit_value": None, "numeric_value": None, "raw_display": raw_display}


def summarize_censored_column(values: List[Any]) -> Dict[str, Any]:
    parsed = [parse_censored_value(v) for v in values]
    n_total = len(values)
    counts: Dict[str, int] = {}
    for p in parsed:
        counts[p["qualifier"]] = counts.get(p["qualifier"], 0) + 1
    n_missing = counts.get("missing", 0)
    n_cens_lt = counts.get("lt", 0) + counts.get("nd", 0)
    n_cens_gt = counts.get("gt", 0)
    n_approx = counts.get("approx", 0)
    exact_vals = [p["numeric_value"] for p in parsed if p["qualifier"] == "eq" and p["numeric_value"] is not None]
    approx_vals = [p["numeric_value"] for p in parsed if p["qualifier"] == "approx" and p["numeric_value"] is not None]
    limit_vals = [p["limit_value"] for p in parsed if p["qualifier"] == "lt" and p["limit_value"] is not None]

    n_non_missing = n_total - n_missing
    stats = None
    if exact_vals:
        sv = sorted(exact_vals)
        mean = sum(exact_vals) / len(exact_vals)
        var = sum((x - mean) ** 2 for x in exact_vals) / len(exact_vals) if len(exact_vals) > 1 else 0.0
        stats = {
            "min": sv[0],
            "max": sv[-1],
            "mean": mean,
            "median": sv[len(sv) // 2] if len(sv) % 2 == 1 else 0.5 * (sv[len(sv) // 2 - 1] + sv[len(sv) // 2]),
            "std": math.sqrt(var),
            "n_exact": len(exact_vals),
            "note_zh": "统计量仅基于未删失（qualifier=eq）精确观测计算；<LOD 删失观测未当作精确值或 0 混入，需按删失模型敏感性分析解读。",
        }
    return {
        "n_total": n_total,
        "n_missing": n_missing,
        "missing_rate": (float(n_missing) / n_total) if n_total else 0.0,
        "n_censored_lt": n_cens_lt,
        "n_censored_gt": n_cens_gt,
        "censored_rate": (float(n_cens_lt + n_cens_gt) / n_non_missing) if n_non_missing else 0.0,
        "n_approx": n_approx,
        "n_nd_without_limit": counts.get("nd", 0),
        "n_text_unparsed": counts.get("text_unparsed", 0),
        "qualifier_counts": counts,
        "exact_only_stats": stats,
        "limit_min": min(limit_vals) if limit_vals else None,
        "approx_included_in_exact": False,
        "status": "OK" if n_total > 0 and (exact_vals or n_cens_lt or approx_vals) else "NOT_EVALUABLE",
    }
