"""ledger 单元测试：append-only、哈希链、事务原子性、崩溃恢复、单一写者。"""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ledger import GENESIS_HASH, Ledger, LedgerError, LedgerLocked  # noqa: E402


def test_append_and_read_back(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    e1 = lg.append("round.opened", {"summary": "r1"}, round_id=1, actor="agent",
                   created_at="2026-12-29T00:00:00Z")
    e2 = lg.append("round.closed", {"valid": True}, round_id=1,
                   created_at="2026-12-29T00:05:00Z")
    events = lg.read_all()
    assert [e["event_id"] for e in events] == ["E-000001", "E-000002"]
    assert e1["prev_hash"] == GENESIS_HASH
    assert e2["prev_hash"] == e1["event_hash"]
    assert lg.verify_chain() == []


def test_chain_detects_tampering(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {"a": 1}, created_at="2026-12-29T00:00:00Z")
    lg.append("round.closed", {"valid": True}, created_at="2026-12-29T00:01:00Z")
    lines = (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ev = json.loads(lines[0])
    ev["payload"]["a"] = 999  # 静默改写历史
    lines[0] = json.dumps(ev, ensure_ascii=False)
    (tmp_path / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    problems = lg.verify_chain()
    assert problems and any("bad event_hash" in p for p in problems)


def test_transaction_all_or_nothing(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {}, created_at="2026-12-29T00:00:00Z")
    with pytest.raises(ValueError):
        lg.extend_transaction([
            ("artifact.registered", {"artifact_id": "A-1"}, {"created_at": "2026-12-29T00:01:00Z"}),
            ("artifact.registered", "not-a-dict", {"created_at": "2026-12-29T00:01:01Z"}),
        ])
    events = lg.read_all()
    assert len(events) == 1  # 半提交被拒
    assert lg.verify_chain() == []


def test_single_writer_lock(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    lock = tmp_path / "events.jsonl.lock"
    lock.write_text("held", encoding="utf-8")
    with pytest.raises(LedgerLocked):
        lg.append("round.opened", {}, created_at="2026-12-29T00:00:00Z")
    # 陈旧锁自动清理后可用
    old = time.time() - 400
    os_utime = __import__("os").utime
    os_utime(str(lock), (old, old))
    lg.append("round.opened", {}, created_at="2026-12-29T00:00:00Z")
    assert len(lg.read_all()) == 1


def test_rejects_write_on_broken_chain(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {}, created_at="2026-12-29T00:00:00Z")
    with (tmp_path / "events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write('{"event_id": "E-000099", "type": "forged", "event_hash": "x", "prev_hash": "y"}\n')
    with pytest.raises(LedgerError):
        lg.append("round.closed", {}, created_at="2026-12-29T00:01:00Z")


def test_recover_truncates_partial_line(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    e1 = lg.append("round.opened", {}, created_at="2026-12-29T00:00:00Z")
    with (tmp_path / "events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write('{"event_id": "E-000002", "type": "half')  # 崩溃留下的半行
    problems = lg.recover()
    assert problems and "truncated" in problems[0]
    events = lg.read_all()
    assert len(events) == 1 and events[0]["event_hash"] == e1["event_hash"]
    assert lg.verify_chain() == []
    # 恢复后可继续追加，链不断
    e2 = lg.append("round.closed", {}, created_at="2026-12-29T00:02:00Z")
    assert e2["prev_hash"] == e1["event_hash"]


def test_state_hash_grows_with_events(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    h0 = lg.state_hash()
    lg.append("round.opened", {}, created_at="2026-12-29T00:00:00Z")
    h1 = lg.state_hash()
    lg.append("round.closed", {}, created_at="2026-12-29T00:01:00Z")
    assert h0 == GENESIS_HASH and h1 != lg.state_hash()


def test_correction_via_new_event_not_mutation(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    bad = lg.append("artifact.registered", {"artifact_id": "A-1", "path": "a.csv"},
                    created_at="2026-12-29T00:00:00Z")
    fix = lg.append("correction.appended", {"artifact_id": "A-1", "path": "a_final.csv"},
                    correction_of=bad["event_id"], created_at="2026-12-29T00:01:00Z")
    assert fix["correction_of"] == bad["event_id"]
    assert lg.verify_chain() == []
    assert not hasattr(lg, "update") and not hasattr(lg, "delete")
