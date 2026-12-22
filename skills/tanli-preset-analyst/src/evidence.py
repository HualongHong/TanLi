from __future__ import annotations

import csv
import html
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from canonical import canonical_dumps, canonical_sha256, new_id, utc_now_iso, verify_self_hash
from contracts import assert_valid, load_schema
from fingerprint import sha256_file
from http_transport import redact_url
from provenance import build_provenance_bundle

_NEGATIVE_NUM_RE = re.compile(r"^-\d+(\.\d+)?([eE][+-]?\d+)?$")


class EvidenceExportError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def safe_csv_cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            return ""
        return str(v)
    s = str(v)
    s = s.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    if "://" in s and ("?" in s or "@" in s):
        s = re.sub(r"https?://[^\s'\"<>]+", lambda m: redact_url(m.group(0)), s)
    if s.startswith(("=", "+", "@", "\t")):
        return "'" + s
    if s.startswith("-") and not _NEGATIVE_NUM_RE.match(s):
        return "'" + s
    return s


def write_safe_csv(path: Path, header: List[str], rows: List[List[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow([safe_csv_cell(h) for h in header])
        for r in rows:
            w.writerow([safe_csv_cell(c) for c in r])


def _esc(x: Any) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def render_evidence_html(bundle: Dict[str, Any]) -> str:
    rows = []
    for c in bundle["claims"]:
        rows.append("<li><strong>%s</strong>（confidence=%s, type=%s）：%s<br/><em>限制</em>：%s</li>" % (
            _esc(c["claim_id"]), _esc(c["confidence"]), _esc(c["claim_type"]),
            _esc(c["text_zh"]), _esc(c["limitations_zh"])))
    a = bundle["assumptions"]
    assum_html = (
        "<p>PASS 前提：%s</p><p>失败前提：%s</p><p>NOT_EVALUABLE 前提（不算 PASS）：%s</p>"
        % (_esc(", ".join(a["passed"]) or "（无）"), _esc(", ".join(a["failed"]) or "（无）"),
           _esc(", ".join(a["not_evaluable"]) or "（无）"))
    )
    return (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"/>"
        "<title>证据包 %s</title></head><body>"
        "<h1>证据包摘要（静态 HTML，全字段转义）</h1>"
        "<ul><li>run_id: %s</li><li>preset_id: %s</li><li>review_outcome: %s</li>"
        "<li>n_observations: %s</li><li>n_experimental_units: %s</li>"
        "<li>sensitivity_consistency: %s</li></ul>"
        "<h2>核心结论与置信度</h2><ul>%s</ul>"
        "<h2>前提检查</h2>%s"
        "</body></html>\n"
        % (_esc(bundle["bundle_id"]), _esc(bundle["run_id"]), _esc(bundle["preset_id"]),
           _esc(bundle["review_outcome"]), _esc(bundle["n_observations"]),
           _esc(bundle["n_experimental_units"]), _esc(bundle["sensitivity_consistency"]),
           "".join(rows), assum_html)
    )


def _clean_nonfinite(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, list):
        return [_clean_nonfinite(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _clean_nonfinite(v) for k, v in obj.items()}
    return obj


def _build_methods_md(plan: Dict[str, Any], rr: Dict[str, Any]) -> str:
    diag = rr.get("diagnostics") or {}
    mf = diag.get("method_facts") or {}
    lines = [
        "# 方法学事实记录（仅陈述本次实际执行内容）",
        "",
        "- preset_id: `%s`（版本 %s）" % (plan["preset_id"], plan.get("preset_version", "")),
        "- run_id: `%s`；plan_sha256: `%s`" % (plan["run_id"], plan["plan_sha256"]),
        "- 运行器环境/软件版本（实际采集）:",
    ]
    versions = mf.get("software_versions") or {}
    if versions:
        for k in sorted(versions):
            lines.append("  - %s: `%s`" % (k, versions[k]))
    else:
        lines.append("  - （运行器未返回额外软件版本字段；Python/运行器版本见 diagnostics）")

    lines.append("")
    lines.append("实际执行步骤（executed_steps，按顺序）：")
    steps = mf.get("executed_steps") or diag.get("executed_steps") or []
    for s in steps:
        lines.append("  - %s" % str(s).replace("\n", " "))
    if not steps:
        lines.append("  - %s" % rr.get("status"))

    lines.append("")
    lines.append("本次生效参数（resolved_params）：")
    for k in sorted(plan.get("resolved_params", {})):
        val = json.dumps(plan["resolved_params"][k], ensure_ascii=False)
        val = re.sub(r"https?://[^\s'\"]+", lambda m: redact_url(m.group(0)), val)
        lines.append("  - `%s` = `%s`" % (k, val[:300]))

    excl = mf.get("exclusions") or {}
    if excl:
        lines.append("")
        lines.append("实际排除/剔除记录（不隐去）：")
        for k in sorted(excl):
            lines.append("  - %s: `%s`" % (k, json.dumps(excl[k], ensure_ascii=False)[:300]))

    nobs = diag.get("n_observations")
    neunit = diag.get("n_experimental_units")
    lines.append("")
    lines.append("- n_observations（观测行数，非独立样本量）：%s" % nobs)
    lines.append("- n_experimental_units（独立实验单元数，未知时如实为 null）：%s" % neunit)
    lines.append("")
    lines.append("边界声明：本文件只描述已真实运行的步骤和版本，不为未运行的敏感性或检验背书；宿主导出原生数据时 provenance 丢失点已标注 provenance_dropped_export。")
    return "\n".join(lines) + "\n"


_CONF_ORDER = {"high": 0, "moderate": 1, "exploratory": 2, "tentative": 3, "downgraded": 4}


def export_evidence(plan: Dict[str, Any], run_result: Dict[str, Any], review_report: Dict[str, Any],
                    out_dir: str, result_dir: Optional[str] = None) -> Dict[str, str]:
    if not verify_self_hash(review_report, "review_sha256"):
        raise EvidenceExportError("REVIEW_REPORT_HASH_INVALID", "review_report review_sha256 self-hash mismatch")
    outcome = review_report.get("outcome")
    if outcome in ("BLOCK", "NEEDS_REWORK"):
        raise EvidenceExportError("REVIEW_PREVENTS_EXPORT", "review outcome %s 阻止导出正式证据包（须先修复）" % outcome)
    if run_result.get("plan_sha256") != plan.get("plan_sha256") or review_report.get("run_id") != run_result.get("run_id"):
        raise EvidenceExportError("EVIDENCE_BINDING_MISMATCH", "plan/run_result/review_report 绑定关系不一致")

    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    art_root = d / "artifacts"
    art_root.mkdir(parents=True, exist_ok=True)

    rdir = Path(result_dir).resolve() if result_dir else None
    copied_artifacts: List[Dict[str, Any]] = []
    for i, o in enumerate(run_result.get("outputs", [])):
        p = Path(o["path"])
        src = (rdir / p) if (rdir is not None and not p.is_absolute()) else p
        if not src.is_file():
            raise EvidenceExportError("EVIDENCE_SOURCE_ARTIFACT_MISSING", "declared output artifact missing: %s" % src)
        got_sha = sha256_file(str(src))
        if got_sha != o["sha256"]:
            raise EvidenceExportError("EVIDENCE_ARTIFACT_HASH_MISMATCH", "artifact hash mismatch before packaging: %s" % src.name)
        dest_name = "%02d_%s" % (i, "".join(ch if ch.isalnum() or ch in ("_", "-", ".") else "_" for ch in src.name))
        dest = art_root / dest_name
        shutil.copyfile(str(src), str(dest))
        copied_artifacts.append({"name": o.get("name", src.name), "path": "artifacts/" + dest_name, "sha256": got_sha})

    prov = build_provenance_bundle(plan, run_result)
    prov_path = d / "provenance.json"
    prov_path.write_text(json.dumps(prov, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (d / "run-result.json").write_text(json.dumps(run_result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (d / "review_report.json").write_text(json.dumps(review_report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    methods_md = _build_methods_md(plan, run_result)
    methods_path = d / "methods_factual_zh.md"
    methods_path.write_text(methods_md, encoding="utf-8")

    diag = run_result.get("diagnostics") or {}
    sens_cons = run_result.get("sensitivity_consistency") or "not_applicable"
    claims_in = diag.get("candidate_claims") or []
    if not claims_in:
        claims_in = [{
            "claim_id": "C_descriptive_summary",
            "text_zh": run_result.get("claim_summary_zh") or "本次预设运行生成了结构化输出与质控指标，具体数值解释见随附结果表。",
            "confidence": "moderate",
            "claim_type": "descriptive",
        }]

    claims_out = []
    for i, c in enumerate(claims_in):
        conf = c.get("confidence", "moderate")
        if conf not in _CONF_ORDER:
            conf = "moderate"
        lim_extra = ""
        if outcome == "WARN_HUMAN" or sens_cons in ("direction_disagrees", "direction_consistent_magnitude_varies"):
            cap = "downgraded" if sens_cons == "direction_disagrees" else "tentative"
            if _CONF_ORDER[conf] < _CONF_ORDER[cap]:
                conf = cap
            lim_extra = "（因审查存在 WARN_HUMAN/NOT_EVALUABLE 或敏感性一致性问题，结论置信度已按规则强制下调。）"
        ctype = c.get("claim_type", "associational")
        if ctype not in ("descriptive", "associational", "predictive", "causal_design_based", "mechanistic_hypothesis"):
            ctype = "associational"
        if not diag.get("design_based_causal_allowed") and ctype == "causal_design_based":
            ctype = "associational"
            lim_extra += "（横断面/观察性数据不允许直接因果措辞，已降为关联性结论。）"
        base_lim = c.get("limitations_zh") or "需结合实验设计与外部重复验证解读。"
        claims_out.append({
            "claim_id": str(c.get("claim_id") or ("claim_%d" % (i + 1))),
            "text_zh": str(c.get("text_zh") or ""),
            "confidence": conf,
            "claim_type": ctype,
            "evidence_refs": list(c.get("evidence_refs") or ["run-result.json"]),
            "limitations_zh": base_lim + lim_extra,
        })

    effects = _clean_nonfinite(diag.get("effects") or [])
    stress_tests = _clean_nonfinite(diag.get("stress_tests") or diag.get("sensitivity_runs") or [])
    assum = diag.get("assumptions") or {"passed": [], "failed": [], "not_evaluable": ["assumptions_not_supplied"]}
    assum_clean = {
        "passed": list(assum.get("passed") or []),
        "failed": list(assum.get("failed") or []),
        "not_evaluable": list(assum.get("not_evaluable") or []),
    }

    # CSV tabular export of effects if rows contain flat scalar fields
    if effects and all(isinstance(e, dict) for e in effects):
        flat_keys: List[str] = []
        for e in effects[:50]:
            for k, v in e.items():
                if isinstance(v, (str, int, float, bool)) or v is None:
                    if k not in flat_keys:
                        flat_keys.append(k)
        if flat_keys:
            csv_rows = [[e.get(k) for k in flat_keys] for e in effects]
            csv_path = d / "effects_summary.csv"
            write_safe_csv(csv_path, flat_keys, csv_rows)
            copied_artifacts.append({"name": "effects_summary_csv", "path": "effects_summary.csv", "sha256": sha256_file(str(csv_path))})

    bundle = {
        "schema_version": "evidence-bundle/v1",
        "bundle_id": new_id("evb"),
        "run_id": run_result["run_id"],
        "preset_id": run_result["preset_id"],
        "generated_at": utc_now_iso(),
        "plan_sha256": plan["plan_sha256"],
        "inputs_sha256": canonical_sha256(plan.get("input_hashes") or {}),
        "n_observations": diag.get("n_observations"),
        "n_experimental_units": diag.get("n_experimental_units"),
        "effects": effects,
        "assumptions": assum_clean,
        "stress_tests": stress_tests,
        "sensitivity_consistency": sens_cons,
        "claims": claims_out,
        "artifacts": copied_artifacts,
        "review_outcome": outcome,
        "methods_factual_zh_file": "methods_factual_zh.md",
        "methods_factual_zh_sha256": sha256_file(str(methods_path)),
        "provenance_ref": "provenance.json",
        "environment_locks": plan.get("environment_locks", {}),
    }
    bundle_for_schema = dict(bundle)
    assert_valid(bundle_for_schema, load_schema("evidence-bundle-v1"), "evidence-bundle-v1")

    eb_path = d / "evidence-bundle.json"
    eb_path.write_text(json.dumps(bundle_for_schema, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    html_path = d / "evidence.html"
    html_path.write_text(render_evidence_html(bundle_for_schema), encoding="utf-8")
    return {
        "evidence_bundle_json": str(eb_path),
        "provenance_json": str(prov_path),
        "review_report_json": str(d / "review_report.json"),
        "methods_factual_md": str(methods_path),
        "evidence_html": str(html_path),
    }
