"""acceptance：process gate 与 science gate 分字段输出（DESIGN §3.5 / §8）。

两条门禁互不背书：process met 不代表科学问题已解决；0 validated 是合法结果；
claim 无状态/无证据等级时只能得到 not_evaluated，不得由流程状态推断。
"""
from __future__ import annotations

import cycle_config as cc
from audit import (audit_artifacts, audit_references, audit_round_coverage,
                   audit_state_hash_consistency)
from gates import CLAIM_STATUSES, run_claim_predicates


def process_gate(events, index, cfg, root) -> dict:
    """流程验收（§8.1 可计算判据子集，全部现场重算）。"""
    criteria = []
    for finding in audit_round_coverage(index, cfg):
        criteria.append({"id": "PA-1", "criterion": "round coverage/节奏/索引一致",
                         "status": finding["status"], "computed": finding["computed"]})
    artifact_findings = audit_artifacts(events, root)
    art_computed = {k: v for f in artifact_findings for k, v in f["computed"].items()}
    criteria.append({"id": "PA-2", "criterion": "每轮至少 1 个产物且存在/哈希合法",
                     "status": "pass" if all(f["status"] == "pass" for f in artifact_findings) else "fail",
                     "computed": art_computed})
    ref_findings = audit_references(events, root)
    criteria.append({"id": "PA-3", "criterion": "报告引用精确可解析",
                     "status": ref_findings[0]["status"], "computed": ref_findings[0]["computed"]})
    hash_findings = audit_state_hash_consistency(events)
    criteria.append({"id": "PA-4", "criterion": "报告/验收/closure 引用同一 state hash",
                     "status": hash_findings[0]["status"], "computed": hash_findings[0]["computed"]})
    criteria.append({"id": "PA-5", "criterion": "cycle config 锁定且 hash 未被篡改",
                     "status": "pass" if cc.verify_config_hash(cfg) else "fail",
                     "computed": {"config_sha256": cfg.get("config_sha256")}})
    status = "met" if all(c["status"] == "pass" for c in criteria) else "not_met"
    return {"status": status, "criteria": criteria}


def science_gate(claims: list) -> dict:
    """科学验证（§8.2）：只按证据规则给出 claim 状态，引擎不升级任何结论。"""
    evaluated = []
    violations = []
    for claim in claims:
        status = claim.get("status")
        if status not in CLAIM_STATUSES:
            status = "not_evaluated"
        # validated 仅当独立外部验证通过预设标准（structured 字段，不靠叙述）
        if status == "validated" and not claim.get("independent_validation"):
            status = "limited"  # 越界声明降级并留痕
            violations.append({"rule": "SCI-validated-without-independent-check",
                               "object": claim.get("claim_id"),
                               "detail": "validated 必须经独立外部验证，已降级为 limited"})
        evaluated.append({
            "claim_id": claim.get("claim_id"),
            "status": status,
            "evidence_level": claim.get("evidence_level"),
            "limitations": claim.get("limitations", []),
            "restart_condition": claim.get("restart_condition"),
        })
    for v in run_claim_predicates(claims):
        violations.append({"rule": "SCI-" + v["rule"], "object": v["object"],
                           "detail": v["detail"]})
    validated_count = sum(1 for c in evaluated if c["status"] == "validated")
    if validated_count and not violations:
        overall = "validated"
    elif any(c["status"].startswith("limited") or c["status"] == "negative"
             for c in evaluated):
        overall = "limited_negative"
    else:
        overall = "not_evaluated"
    return {
        "status": overall,
        "validated_count": validated_count,
        "claims": evaluated,
        "violations": violations,
    }


def acceptance(events, index, cfg, root, claims=None) -> dict:
    """周期验收：双门禁并列输出，禁止互写。"""
    return {
        "cycle_id": cfg["cycle_id"],
        "config_sha256": cfg.get("config_sha256"),
        "process_acceptance": process_gate(events, index, cfg, root),
        "science_acceptance": science_gate(claims or []),
    }
