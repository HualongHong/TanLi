"""acceptance 单元测试：process/science 双门禁分离（#10 互不背书）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import acceptance  # noqa: E402
import cycle_config as cc  # noqa: E402
from ledger import Ledger  # noqa: E402
from round_index import RoundIndex  # noqa: E402


def cfg():
    return cc.freeze_config({
        "cycle_id": "c", "project_round_start": 1, "project_round_end": 2,
        "microcycle_pattern": "SS", "replan_offsets": [], "acceptance_criteria": ["x"],
    })


def ok_index():
    idx = RoundIndex("c")
    for rid in (1, 2):
        idx.add({"round_id": rid, "cycle_round": rid, "round_type": "S",
                 "record_path": "r/R%d.md" % rid, "status": "closed",
                 "source_kind": "new"})
    return idx


def ok_events(tmp_path):
    import hashlib
    (tmp_path / "t.txt").write_text("data\n", encoding="utf-8")
    digest = hashlib.sha256(b"data\n").hexdigest()
    lg = Ledger(tmp_path / "e.jsonl")
    h = "deadbeef"
    for rid in (1, 2):
        lg.append("round.opened", {}, round_id=rid, created_at="2026-12-29T00:0%d:00Z" % rid)
        lg.append("artifact.registered",
                  {"artifact_id": "A-%d" % rid, "path": "t.txt", "sha256": digest,
                   "bytes": 5},
                  round_id=rid, created_at="2026-12-29T00:0%d:01Z" % rid)
        lg.append("round.closed", {"valid": True}, round_id=rid,
                  created_at="2026-12-29T00:0%d:02Z" % rid)
    lg.append("report.published", {"source_state_hash": h},
              created_at="2026-12-29T00:09:00Z")
    return lg.read_all()


def test_process_met_is_independent_of_science(tmp_path):
    """反模式 #10 核心：流程 met + 0 validated 是合法且常见的组合。"""
    claims = [{"claim_id": "F1", "status": "limited", "evidence_level": "computed"},
              {"claim_id": "F2", "status": "limited", "evidence_level": "proxy"}]
    result = acceptance.acceptance(ok_events(tmp_path), ok_index(), cfg(), tmp_path,
                                   claims=claims)
    pa, sa = result["process_acceptance"], result["science_acceptance"]
    assert pa["status"] == "met"
    assert sa["validated_count"] == 0 and sa["status"] == "limited_negative"
    # 双字段互不背书：没有任何字段把 process met 写成科学通过
    assert "process" not in str(sa["status"]).lower()
    assert not any("science" in str(c).lower() and c["status"] == "met"
                   for c in pa["criteria"])


def test_science_validated_requires_independent_validation():
    """validated 只能来自独立外部验证；否则降级留痕。"""
    claims = [{"claim_id": "F1", "status": "validated", "evidence_level": "computed"}]
    sa = acceptance.science_gate(claims)
    assert sa["validated_count"] == 0
    assert sa["claims"][0]["status"] == "limited"
    assert any(v["rule"] == "SCI-validated-without-independent-check"
               for v in sa["violations"])
    ok = [{"claim_id": "F1", "status": "validated", "evidence_level": "measured",
           "independent_validation": True}]
    sa2 = acceptance.science_gate(ok)
    assert sa2["validated_count"] == 1 and sa2["status"] == "validated"


def test_claim_without_status_gets_not_evaluated():
    """claim 无状态/词汇越界 → not_evaluated，不得由流程状态推断。"""
    sa = acceptance.science_gate([{"claim_id": "F9", "evidence_level": "computed"},
                                  {"claim_id": "F10", "status": "VeryLikely"}])
    statuses = {c["claim_id"]: c["status"] for c in sa["claims"]}
    assert statuses == {"F9": "not_evaluated", "F10": "not_evaluated"}
    assert sa["status"] == "not_evaluated"


def test_process_gate_fails_on_index_gap(tmp_path):
    idx = ok_index()
    del idx.entries[2]
    result = acceptance.acceptance(ok_events(tmp_path), idx, cfg(), tmp_path, claims=[])
    pa = result["process_acceptance"]
    assert pa["status"] == "not_met"
    assert any(c["id"] == "PA-1" and c["status"] == "fail" for c in pa["criteria"])
