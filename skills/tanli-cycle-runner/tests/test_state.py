"""state 投影单元测试：可重建、与 ledger 一致、检出手工改写（半提交/旁路）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cycle_config as cc  # noqa: E402
from ledger import Ledger  # noqa: E402
from state import build_state, load_state, projection_matches, save_state  # noqa: E402


def cfg():
    return cc.freeze_config({
        "cycle_id": "demo", "project_round_start": 1, "project_round_end": 2,
        "microcycle_pattern": "SS", "replan_offsets": [], "acceptance_criteria": ["ok"],
    })


def test_projection_tracks_round_lifecycle(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {}, round_id=1, created_at="2026-12-29T00:00:00Z")
    lg.append("artifact.registered", {"artifact_id": "A-0001-01"}, round_id=1,
              created_at="2026-12-29T00:02:00Z")
    lg.append("round.closed", {"valid": True}, round_id=1, created_at="2026-12-29T00:05:00Z")
    lg.append("round.opened", {}, round_id=2, created_at="2026-12-29T00:06:00Z")
    state = build_state(lg.read_all(), cfg())
    assert state["rounds"]["1"]["status"] == "closed"
    assert state["rounds"]["1"]["valid"] is True
    assert state["rounds"]["1"]["artifact_ids"] == ["A-0001-01"]
    assert state["rounds"]["2"]["status"] == "open"
    assert state["counts"]["artifacts"] == 1
    assert state["last_event_id"] == "E-000004"
    assert projection_matches(state, lg.read_all(), cfg()) == []


def test_hand_edited_state_detected(tmp_path):
    """反模式：state 被旁路改写 → 投影比对必须失败。"""
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {}, round_id=1, created_at="2026-12-29T00:00:00Z")
    state = build_state(lg.read_all(), cfg())
    state["rounds"]["1"]["status"] = "closed"  # 没有对应事件，手工改状态
    problems = projection_matches(state, lg.read_all(), cfg())
    assert "state-rounds-mismatch" in problems


def test_stale_state_detected_after_new_events(tmp_path):
    """半提交/滞后投影：ledger 前进后旧 state 必须被判过期。"""
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {}, round_id=1, created_at="2026-12-29T00:00:00Z")
    state = build_state(lg.read_all(), cfg())
    lg.append("round.closed", {"valid": True}, round_id=1, created_at="2026-12-29T00:01:00Z")
    problems = projection_matches(state, lg.read_all(), cfg())
    assert any(p.startswith("state-stale-or-rewound") for p in problems)


def test_save_load_roundtrip(tmp_path):
    lg = Ledger(tmp_path / "events.jsonl")
    lg.append("round.opened", {}, round_id=1, created_at="2026-12-29T00:00:00Z")
    state = build_state(lg.read_all(), cfg())
    p = tmp_path / "state.json"
    save_state(p, state)
    assert load_state(p) == state
