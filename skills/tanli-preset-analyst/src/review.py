from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from canonical import new_id, utc_now_iso, verify_self_hash, with_self_hash
from contracts import assert_valid, load_schema, validate
from decisions import compute_plan_hash
from fingerprint import sha256_file

CRITICAL_CATEGORIES = ("schema", "hash_integrity", "plan_binding", "security", "provenance")


def review_run_result(plan: Dict[str, Any], run_result: Dict[str, Any], result_dir: Optional[str] = None) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def add(cid: str, category: str, status: str, msg: str, details: Optional[Dict[str, Any]] = None) -> None:
        assert status in ("PASS", "WARN", "FAIL", "NOT_EVALUABLE")
        checks.append({"check_id": cid, "category": category, "status": status,
                       "message_zh": msg, "details": details or {}})

    errs = validate(run_result, load_schema("run-result-v1"))
    add("C01_SCHEMA_VALID", "schema", "PASS" if not errs else "FAIL",
        "run-result 通过 run-result-v1 Schema 校验" if not errs else "run-result Schema 校验失败: %s" % errs[:3])

    if "result_sha256" in run_result:
        ok_self = verify_self_hash(run_result, "result_sha256")
        add("C02_RESULT_SELF_HASH", "hash_integrity", "PASS" if ok_self else "FAIL",
            "run-result result_sha256 自哈希校验%s" % ("通过" if ok_self else "失败（文件被篡改）"))
    else:
        add("C02_RESULT_SELF_HASH", "hash_integrity", "NOT_EVALUABLE", "run-result 未携带 result_sha256 自哈希字段")

    plan_self_ok = compute_plan_hash(plan) == plan.get("plan_sha256")
    bind_ok = plan_self_ok and run_result.get("plan_sha256") == plan.get("plan_sha256") and run_result.get("run_id") == plan.get("run_id")
    add("C03_PLAN_BINDING", "plan_binding", "PASS" if bind_ok else "FAIL",
        "plan_sha256/run_id 与已批准 RunPlan 一致" if bind_ok else "plan_sha256 或 run_id 与 RunPlan 不匹配（跨计划混入或计划篡改）")

    run_ok = run_result.get("status") == "succeeded" and run_result.get("exit_code") == 0
    add("C04_EXECUTION_SUCCEEDED", "postcheck", "PASS" if run_ok else "FAIL",
        "运行器真实执行成功退出码 0" if run_ok else "运行状态非 succeeded 或退出码非 0：status=%s exit_code=%s" % (run_result.get("status"), run_result.get("exit_code")))

    rdir = Path(result_dir).resolve() if result_dir else None
    if rdir is not None and (rdir / "run-manifest.json").is_file():
        rm = json.loads((rdir / "run-manifest.json").read_text(encoding="utf-8"))
        in_ok = rm.get("input_hashes") == plan.get("input_hashes") and rm.get("plan_sha256") == plan.get("plan_sha256")
        add("C05_INPUT_HASH_BINDING", "hash_integrity", "PASS" if in_ok else "FAIL",
            "实际执行输入内容哈希与计划声明完全一致" if in_ok else "manifest 输入哈希与计划 input_hashes 不一致")
    else:
        add("C05_INPUT_HASH_BINDING", "hash_integrity", "NOT_EVALUABLE", "未提供 result_dir/run-manifest.json，输入哈希复核未执行")

    out_ok = True
    out_missing = []
    out_bad = []
    if rdir is None:
        add("C06_OUTPUT_FILE_HASHES", "hash_integrity", "NOT_EVALUABLE", "未提供 result_dir，无法重算产物文件哈希")
    else:
        for o in run_result.get("outputs", []):
            p = Path(o["path"])
            cand = (rdir / p) if not p.is_absolute() else p
            if not cand.is_file():
                out_missing.append(str(p))
                out_ok = False
            elif sha256_file(str(cand)) != o["sha256"]:
                out_bad.append(str(p))
                out_ok = False
        add("C06_OUTPUT_FILE_HASHES", "hash_integrity", "PASS" if out_ok else "FAIL",
            "全部 %d 个声明产物重算 SHA-256 一致" % len(run_result.get("outputs", [])) if out_ok else "产物缺失或哈希不符: %s %s" % (out_missing[:5], out_bad[:5]))

    diag = run_result.get("diagnostics") or {}
    post = diag.get("postchecks") or []
    if isinstance(post, list) and post:
        statuses = [str(p.get("status", "NOT_EVALUABLE")).upper() for p in post if isinstance(p, dict)]
        if "FAIL" in statuses:
            st = "FAIL"
        elif "NOT_EVALUABLE" in statuses:
            st = "NOT_EVALUABLE"
        elif "WARN" in statuses:
            st = "WARN"
        else:
            st = "PASS"
        add("C07_PLUGIN_POSTCHECKS", "postcheck", st, "插件后验检查汇总（%d 项，NOT_EVALUABLE 不计入 PASS）" % len(post),
            {"statuses": statuses})
    else:
        add("C07_PLUGIN_POSTCHECKS", "postcheck", "NOT_EVALUABLE", "诊断中无结构化 postchecks 列表，不当作 PASS")

    assum = diag.get("assumptions")
    if isinstance(assum, dict) and {"passed", "failed", "not_evaluable"}.issubset(set(assum.keys())):
        if assum["failed"]:
            ast = "FAIL"
        elif assum["not_evaluable"]:
            ast = "NOT_EVALUABLE"
        elif assum["passed"]:
            ast = "PASS"
        else:
            ast = "NOT_EVALUABLE"
        add("C08_ASSUMPTIONS", "statistical_assumption", ast,
            "统计/模型前提通过 %d 项、失败 %d 项、未评估 %d 项" % (len(assum["passed"]), len(assum["failed"]), len(assum["not_evaluable"])),
            {"failed": assum["failed"][:10], "not_evaluable": assum["not_evaluable"][:10]})
    else:
        add("C08_ASSUMPTIONS", "statistical_assumption", "NOT_EVALUABLE", "未提供结构化 assumptions(passed/failed/not_evaluable)，不当作前提通过")

    sens = run_result.get("sensitivity_consistency") or "not_applicable"
    if sens == "direction_disagrees":
        add("C09_SENSITIVITY_CONSISTENCY", "statistical_assumption", "WARN", "不同方法/深度敏感性方向冲突，结论置信度必须降级")
    elif sens == "direction_consistent_magnitude_varies":
        add("C09_SENSITIVITY_CONSISTENCY", "statistical_assumption", "WARN", "敏感性方向一致但量级变化较大，需提示不确定性")
    else:
        add("C09_SENSITIVITY_CONSISTENCY", "statistical_assumption", "PASS" if sens in ("consistent", "not_applicable") else "WARN",
            "敏感性一致性状态: %s" % sens)

    qval = run_result.get("qza_validation") or []
    prov_ref = run_result.get("provenance_ref")
    if not prov_ref:
        add("C10_PROVENANCE_PRESENT", "provenance", "FAIL", "缺少 provenance_ref")
    elif qval:
        all_pass = all(bool(q.get("passed")) for q in qval if isinstance(q, dict))
        add("C10_PROVENANCE_PRESENT", "provenance", "PASS" if all_pass else "FAIL",
            "PROV 引用存在且 %d 个 QIIME .qza 通过 validate --level max" % len(qval) if all_pass else "部分 .qza 未通过 validate --level max")
    else:
        add("C10_PROVENANCE_PRESENT", "provenance", "PASS", "PROV 引用存在（非 QIIME 链或无 QZA 清单）")

    claim_text = str(run_result.get("claim_summary_zh") or "")
    boundary_issues = []
    if run_result.get("preset_id") == "seq.amplicon.diff_abund":
        if "绝对细胞量增加" in claim_text and "非绝对" not in claim_text:
            boundary_issues.append("差异丰度 claim 未声明组成性相对份额限制")
    if "显著导致" in claim_text or "因果证明" in claim_text:
        boundary_issues.append("claim_summary_zh 含未经设计支持的强因果措辞")
    add("C11_CLAIM_AND_SECURITY_BOUNDARY", "claim_boundary", "WARN" if boundary_issues else "PASS",
        "禁用措辞检查通过" if not boundary_issues else "; ".join(boundary_issues))

    fails = [c for c in checks if c["status"] == "FAIL"]
    warns_or_ne = [c for c in checks if c["status"] in ("WARN", "NOT_EVALUABLE")]
    if any(c["category"] in CRITICAL_CATEGORIES for c in fails):
        outcome = "BLOCK"
    elif fails:
        outcome = "NEEDS_REWORK"
    elif warns_or_ne:
        outcome = "WARN_HUMAN"
    else:
        outcome = "PASS"

    summary_zh = (
        "审查结论 %s：共 %d 项检查，PASS %d、WARN %d、FAIL %d、NOT_EVALUABLE %d。"
        "（NOT_EVALUABLE 不计作 PASS；本结论仅由结构化 JSON 计算，不解析任何 Markdown 文本。）"
        % (outcome, len(checks),
           sum(1 for c in checks if c["status"] == "PASS"),
           sum(1 for c in checks if c["status"] == "WARN"),
           len(fails), sum(1 for c in checks if c["status"] == "NOT_EVALUABLE"))
    )

    report = {
        "schema_version": "review-report/v1",
        "review_id": new_id("rev"),
        "run_id": run_result["run_id"],
        "preset_id": run_result["preset_id"],
        "reviewed_at": utc_now_iso(),
        "outcome": outcome,
        "checks": checks,
        "summary_zh": summary_zh,
    }
    report = with_self_hash(report, "review_sha256")
    assert_valid(report, load_schema("review-report-v1"), "review-report-v1")
    return report


def write_review_report(out_dir: str, report: Dict[str, Any]) -> Dict[str, str]:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    jp = d / "review_report.json"
    jp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    mp = d / "review_report.md"
    lines = [
        "# 结构化审查报告（人类阅读版）",
        "",
        "> 说明：机器决策只读取 `review_report.json`；本 Markdown 仅供阅读，永不作为状态转移依据。",
        "",
        "- outcome: **%s**" % report["outcome"],
        "- run_id: `%s`" % report["run_id"],
        "- %s" % report["summary_zh"],
        "",
        "| check_id | category | status | message |",
        "|---|---|---|---|",
    ]
    for c in report["checks"]:
        msg = c["message_zh"].replace("|", "/").replace("\n", " ")
        lines.append("| %s | %s | %s | %s |" % (c["check_id"], c["category"], c["status"], msg))
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"review_json": str(jp), "review_md": str(mp)}
