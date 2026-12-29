"""gates：守门谓词 v1（结构化字段判定，非关键词扫描）。

每条谓词对应六包中的真实事故（DESIGN §2.5 / §5 #9）。判定只依赖 claim /
artifact 的结构化字段；输出 violation 带规则号、对象与理由，供审计引擎汇总。
"""
from __future__ import annotations

# claim 状态机（science gate 词汇表，DESIGN §3.5）
CLAIM_STATUSES = ("validated", "supported", "limited", "limited_negative",
                  "diagnostic_only", "negative", "blocked", "not_evaluated")

# 因果表述需要的研究设计（缺省即禁止写因果）
CAUSAL_DESIGNS = ("rct", "natural_experiment", "instrumental_variable",
                  "diff_in_diff", "regression_discontinuity", "intervention_time_series")


def _v(rule, obj_id, detail):
    return {"rule": rule, "object": obj_id, "detail": detail}


def g01_proxy_not_measured(claim: dict) -> list:
    """代理数据不得宣称为实测（proxy flux / Comtrade 事故）。"""
    if claim.get("evidence_level") == "proxy" and claim.get("stated_as") == "measured":
        return [_v("G01-proxy-as-measured", claim["claim_id"],
                   "证据等级为 proxy 却按 measured 陈述")]
    return []


def g02_threshold_needs_ci(claim: dict) -> list:
    """阈值/点估计必须带不确定区间。"""
    if claim.get("kind") == "threshold" and not claim.get("interval"):
        return [_v("G02-threshold-without-ci", claim["claim_id"],
                   "阈值结论缺少 interval（点估计不单独成立）")]
    return []


def g03_no_causation_without_design(claim: dict) -> list:
    """关联设计不得写出因果结论。"""
    if claim.get("statement_kind") == "causal" and claim.get("design") not in CAUSAL_DESIGNS:
        return [_v("G03-causation-without-design", claim["claim_id"],
                   "design=%r 不支持因果表述" % claim.get("design"))]
    return []


def g04_missing_not_zero(claim: dict) -> list:
    """缺失不得报成 0（缺失≠0 事故）。"""
    if claim.get("value") == 0 and claim.get("data_status") in ("missing", "unknown", "blocked"):
        return [_v("G04-missing-as-zero", claim["claim_id"],
                   "data_status=%s 时 value 不得为 0" % claim["data_status"])]
    return []


def g05_negative_preserved(claims_before: dict, correction: dict) -> list:
    """阴性/受阻结论不得在无证据升级的情况下被改正为正面（阴性保留）。

    claims_before: claim_id -> claim dict；correction: correction.appended 事件 payload。
    """
    target = correction.get("claim_id")
    before = claims_before.get(target)
    if not before:
        return []
    negative = {"negative", "limited_negative", "blocked"}
    upgraded_positive = {"supported", "validated"}
    if before.get("status") in negative and correction.get("new_status") in upgraded_positive \
            and not correction.get("evidence_upgraded"):
        return [_v("G05-negative-flipped-without-evidence", target,
                   "阴性/受阻结论被改为正面但 evidence_upgraded 未置位")]
    return []


def g06_external_independence(external_records: list, *, key_fields=("site_id", "coord")) -> list:
    """外部独立性预检：声明独立的外部数据源不得共享站点/坐标（Rhone 0.0 km 事故）。"""
    problems = []
    seen = {}
    for rec in external_records:
        if not rec.get("claimed_independent"):
            continue
        keys = tuple(rec.get(k) for k in key_fields)
        if any(k is None for k in keys):
            problems.append(_v("G06-independence-incomplete-key", rec.get("source_id", "?"),
                               "claimed_independent=True 但 site_id/coord 不完整"))
            continue
        if keys in seen:
            problems.append(_v("G06-independence-duplicate", rec.get("source_id", "?"),
                               "与 %s 共享站点/坐标 %s，独立性不成立"
                               % (seen[keys], keys)))
        else:
            seen[keys] = rec.get("source_id", "?")
    return problems


PREDICATES = (g01_proxy_not_measured, g02_threshold_needs_ci,
              g03_no_causation_without_design, g04_missing_not_zero)


def run_claim_predicates(claims: list) -> list:
    """对 claim 集合运行全部适用谓词，汇总 violations。"""
    violations = []
    for claim in claims:
        for pred in PREDICATES:
            violations.extend(pred(claim))
    return violations
