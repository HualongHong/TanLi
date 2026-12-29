"""audit 单元测试：计算式审计与反模式回归（#7 硬编码审计、#9 阴性保留、#11/#13）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import audit  # noqa: E402
import cycle_config as cc  # noqa: E402
from ledger import Ledger  # noqa: E402
from round_index import RoundIndex  # noqa: E402


def cfg():
    return cc.freeze_config({
        "cycle_id": "c", "project_round_start": 1, "project_round_end": 3,
        "microcycle_pattern": "SSS", "replan_offsets": [], "acceptance_criteria": ["x"],
    })


def index3():
    idx = RoundIndex("c")
    for rid in (1, 2, 3):
        idx.add({"round_id": rid, "cycle_round": rid, "round_type": "S",
                 "record_path": "r/R%d.md" % rid, "status": "closed",
                 "source_kind": "new"})
    return idx


def test_computed_counts_never_handwritten(tmp_path):
    lg = Ledger(tmp_path / "e.jsonl")
    lg.append("artifact.registered", {"artifact_id": "A-1"}, created_at="2026-12-29T00:00:00Z")
    lg.append("artifact.registered", {"artifact_id": "A-2"}, created_at="2026-12-29T00:01:00Z")
    lg.append("decision.appended", {}, created_at="2026-12-29T00:02:00Z")
    counts = audit.computed_counts(lg.read_all())
    assert counts["artifact.registered"] == 2 and counts["decision.appended"] == 1
    # 与 state.py 的投影口径一致（单一事实源）
    from state import build_state
    state = build_state(lg.read_all(), cfg())
    assert state["counts"]["artifacts"] == 2 and state["counts"]["decisions"] == 1


def test_regression_hardcoded_audit_script_detected(tmp_path):
    """反模式 #7：accept199.py / r5206.py 式硬编码 pass 必须被静态检出。"""
    bad = tmp_path / "audit205.py"
    bad.write_text("checks = [...]\nresult = 'pass'\nstatus='met'\n", encoding="utf-8")
    findings = audit.audit_source(bad)
    assert findings and findings[0]["rule"] == "hardcoded-audit-result"
    clean = tmp_path / "verify_package.py"
    clean.write_text("result = compute(events)\nassert result.ok\n", encoding="utf-8")
    assert audit.audit_source(clean) == []


def test_reference_exact_match_not_substring(tmp_path):
    """事故对策：T_REGISTRY 是 ARTIFACT_REGISTRY 的子串，子串匹配会误报/漏报。"""
    events = [{"type": "artifact.registered",
               "payload": {"artifact_id": "ARTIFACT_REGISTRY"}},
              {"type": "report.published",
               "payload": {"references": ["ARTIFACT_REGISTRY", "T_REGISTRY"]}}]
    finding = audit.audit_references(events)[0]
    assert finding["status"] == "fail"  # T_REGISTRY 未精确登记 → 检出
    assert finding["computed"]["missing"] == 1


def test_regression_state_hash_consistency(tmp_path):
    """反模式 #11：报告/验收/closure 引用不同 state hash 必须 fail。"""
    same = [{"type": "report.published", "payload": {"source_state_hash": "h1"}},
            {"type": "acceptance.published", "payload": {"source_state_hash": "h1"}},
            {"type": "cycle.closed", "payload": {"source_state_hash": "h1"}}]
    assert audit.audit_state_hash_consistency(same)[0]["status"] == "pass"
    diff = same + [{"type": "report.published", "payload": {"source_state_hash": "h2"}}]
    assert audit.audit_state_hash_consistency(diff)[0]["status"] == "fail"


def test_negative_preserved_in_audit(tmp_path):
    """反模式 #9：阴性结论无证据升级被翻转，审计必须 fail。"""
    claims = {"C1": {"status": "negative", "present": True}}
    corr = [{"claim_id": "C1", "new_status": "supported"}]
    assert audit.audit_claim_lineage(claims, corr)[0]["status"] == "fail"
    ok_corr = [{"claim_id": "C1", "new_status": "supported", "evidence_upgraded": True}]
    assert audit.audit_claim_lineage(claims, ok_corr)[0]["status"] == "pass"


def test_manifest_recomputation(tmp_path):
    """反模式 #13：交接 manifest 必须可独立重算。"""
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    import hashlib
    good = {"files": [{"path": "a.txt",
                       "sha256": hashlib.sha256(b"hello").hexdigest()}]}
    assert all(f["status"] == "pass" for f in audit.audit_manifest(good, tmp_path))
    bad = {"files": [{"path": "a.txt", "sha256": "0" * 64},
                     {"path": "gone.txt", "sha256": "1" * 64},
                     {"path": "a.txt", "sha256": "0" * 64}]}
    results = {f["id"]: f["status"] for f in audit.audit_manifest(bad, tmp_path)}
    assert results["AUD-MANIFEST-HASH"] == "fail"
    assert results["AUD-MANIFEST-FILES"] == "fail"
    assert results["AUD-MANIFEST-DUP"] == "fail"


def test_run_audit_aggregates(tmp_path):
    import hashlib
    lg = Ledger(tmp_path / "e.jsonl")
    (tmp_path / "t.csv").write_text("x\n", encoding="utf-8")
    lg.append("artifact.registered",
              {"artifact_id": "A-1", "path": "t.csv",
               "sha256": hashlib.sha256(b"x\n").hexdigest(), "bytes": 2},
              created_at="2026-12-29T00:00:00Z")
    result = audit.run_audit(lg.read_all(), index3(), cfg(), tmp_path)
    assert result["computed"]["counts"]["artifact.registered"] == 1
    ids = {f["id"]: f["status"] for f in result["findings"]}
    assert ids["AUD-ARTIFACT-FILES"] == "pass" and ids["AUD-ARTIFACT-HASH"] == "pass"
    assert ids["AUD-COVERAGE"] == "pass"
    assert result["status"] == "pass"
