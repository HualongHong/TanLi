"""audit：计算式审计——所有数字、覆盖、链接、一致性都从事件/索引重算。

反模式对策（DESIGN §2.5/§5）：手写计数漂移（#6/#7）、子串匹配误报（教训 9）、
引用不同 state hash（#11）、硬编码 pass 的审计脚本（教训 4）。审计引擎不接受
"预期结论"输入，只输出计算事实。
"""
from __future__ import annotations

import re
from pathlib import Path

from artifacts import verify_artifact


def _finding(fid, rule, ok, computed, detail=""):
    return {"id": fid, "rule": rule, "status": "pass" if ok else "fail",
            "computed": computed, "detail": detail}


def computed_counts(events: list) -> dict:
    """台账计数全部从事件重算（报告不得手写 count）。"""
    counts = {}
    for event in events:
        key = event["type"]
        counts[key] = counts.get(key, 0) + 1
    return counts


def audit_round_coverage(index, cfg) -> list:
    from round_index import validate_index
    violations = validate_index(index, cfg)
    return [_finding("AUD-COVERAGE", "round-index", not violations,
                     {"violations": len(violations)},
                     "; ".join("%s@round%s" % (v["rule"], v["round"]) for v in violations[:5]))]


def audit_artifacts(events, root) -> list:
    """产物登记对账：重复 ID、文件缺失、哈希不符。"""
    findings = []
    seen = {}
    dup = 0
    registered = []
    for event in events:
        if event["type"] != "artifact.registered":
            continue
        rec = event.get("payload") or {}
        aid = rec.get("artifact_id")
        if aid in seen:
            dup += 1
        seen[aid] = True
        registered.append(rec)
    findings.append(_finding("AUD-DUP-ARTIFACT", "duplicate-artifact-id", dup == 0,
                             {"duplicates": dup}))
    missing, mismatch = 0, 0
    for rec in registered:
        problems = verify_artifact(rec, root) if rec.get("path") else ["missing-path"]
        missing += sum(1 for p in problems if p.startswith("missing-file") or p == "missing-path")
        mismatch += sum(1 for p in problems if "mismatch" in p)
    findings.append(_finding("AUD-ARTIFACT-FILES", "artifact-files-exist",
                             missing == 0, {"missing": missing}))
    findings.append(_finding("AUD-ARTIFACT-HASH", "artifact-hash-match",
                             mismatch == 0, {"mismatch": mismatch}))
    return findings


def audit_references(events, root=None) -> list:
    """引用检查：精确 ID 匹配，禁止子串（T_REGISTRY ⊂ ARTIFACT_REGISTRY 误报事故）。"""
    registered_ids = set()
    for event in events:
        if event["type"] in ("artifact.registered", "script.registered"):
            aid = (event.get("payload") or {}).get("artifact_id")
            if aid:
                registered_ids.add(aid)
    missing = []
    for event in events:
        if event["type"] != "report.published":
            continue
        for ref in (event.get("payload") or {}).get("references", []):
            # 精确匹配：ref 必须完整等于某个已登记 ID，不允许"包含即存在"
            if ref not in registered_ids:
                missing.append(ref)
    return [_finding("AUD-REFERENCES", "reference-exact-id", not missing,
                     {"checked": len(registered_ids), "missing": len(missing)},
                     "; ".join(map(str, missing[:5])))]


def audit_state_hash_consistency(events) -> list:
    """同一 cycle 内报告/验收/closure 必须引用同一 source_state_hash（#11）。"""
    hashes = set()
    for event in events:
        if event["type"] in ("report.published", "acceptance.published", "cycle.closed"):
            h = (event.get("payload") or {}).get("source_state_hash")
            if h:
                hashes.add(h)
    ok = len(hashes) <= 1
    return [_finding("AUD-STATE-HASH", "single-state-hash", ok,
                     {"distinct_hashes": len(hashes)},
                     "; ".join(sorted(hashes)[:3]) if not ok else "")]


def audit_claim_lineage(claims_current: dict, corrections: list) -> list:
    """阴性/受阻保留（#9）：correction 事件先过 G05，再查阴性结论是否仍在账。"""
    from gates import g05_negative_preserved
    violations = []
    for corr in corrections:
        violations.extend(g05_negative_preserved(claims_current, corr))
    vanished = [cid for cid, c in claims_current.items()
                if c.get("status") in ("negative", "limited_negative", "blocked")
                and c.get("present") is False]
    ok = not violations and not vanished
    return [_finding("AUD-NEGATIVE-PRESERVED", "negative-preserved", ok,
                     {"violations": len(violations), "vanished": len(vanished)})]


# ---- 对外部审计脚本的静态检查（教训 4：accept199/r5206/audit205 硬编码 pass）----

_HARDCODED_RESULT = re.compile(
    r"""(status|result|conclusion)\s*[:=]\s*['"](pass|met|partially met)['"]""")


def audit_source(script_path) -> list:
    """扫描候选审计/验收脚本：写死结果常量即违规。审计必须由计算得出。"""
    text = Path(script_path).read_text(encoding="utf-8")
    hits = _HARDCODED_RESULT.findall(text)
    return [{
        "rule": "hardcoded-audit-result",
        "object": str(script_path),
        "detail": "发现 %d 处结果常量 %s（审计结论必须由计算得出）"
                  % (len(hits), sorted(set(h[1] for h in hits))),
    }] if hits else []


def audit_manifest(manifest: dict, root) -> list:
    """交接/导出 manifest 重算校验（#13）：文件存在 + 哈希一致 + 清单无重复。"""
    findings = []
    files = manifest.get("files", [])
    paths = [f.get("path") for f in files]
    dup = len(paths) - len(set(paths))
    findings.append(_finding("AUD-MANIFEST-DUP", "manifest-duplicate-path", dup == 0,
                             {"duplicates": dup}))
    missing, mismatch = 0, 0
    for f in files:
        p = Path(root) / f["path"]
        if not p.is_file():
            missing += 1
            continue
        if f.get("sha256"):
            import hashlib
            got = hashlib.sha256(p.read_bytes()).hexdigest()
            if got != f["sha256"]:
                mismatch += 1
    findings.append(_finding("AUD-MANIFEST-FILES", "manifest-files-exist",
                             missing == 0, {"missing": missing}))
    findings.append(_finding("AUD-MANIFEST-HASH", "manifest-hash-match",
                             mismatch == 0, {"mismatch": mismatch}))
    return findings


def run_audit(events, index, cfg, root, *, claims_current=None, corrections=None) -> dict:
    """汇总审计：findings + 全部重算数字。不接受预期结果输入。"""
    findings = []
    findings += audit_round_coverage(index, cfg)
    findings += audit_artifacts(events, root)
    findings += audit_references(events, root)
    findings += audit_state_hash_consistency(events)
    if claims_current is not None:
        findings += audit_claim_lineage(claims_current, corrections or [])
    return {
        "config_sha256": cfg.get("config_sha256"),
        "computed": {"counts": computed_counts(events)},
        "findings": findings,
        "status": "pass" if all(f["status"] == "pass" for f in findings) else "fail",
    }
