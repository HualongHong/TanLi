"""state：台账的可重建投影。

state 永远由 ledger 事件重算生成，不提供"直接改 state"的 API；projection_matches
负责发现手工改写（半提交或旁路修改）——这是"state 手写笔记"反模式的工程对策。
"""
from __future__ import annotations

import json
from pathlib import Path

# 事件类型 → 计数键（覆盖、审计的全部数字必须从事件重算，见 DESIGN §2.5）
COUNTED_TYPES = {
    "artifact.registered": "artifacts",
    "script.registered": "scripts",
    "data_gate.updated": "data_gate_events",
    "decision.appended": "decisions",
    "anomaly.updated": "anomaly_events",
    "route.changed": "route_events",
    "gate.requested": "gates_requested",
    "gate.human_receipt": "gates_receipted",
    "correction.appended": "corrections",
    "snapshot.created": "snapshots",
}


def build_state(events: list, cfg: dict = None) -> dict:
    rounds = {}
    counts = {v: 0 for v in COUNTED_TYPES.values()}
    last_event_id = None
    for event in events:
        last_event_id = event["event_id"]
        key = COUNTED_TYPES.get(event["type"])
        if key:
            counts[key] += 1
        rid = event.get("round_id")
        if rid is None:
            continue
        slot = rounds.setdefault(rid, {
            "status": "open", "opened_at": None, "closed_at": None,
            "valid": None, "artifact_ids": [], "corrections": 0,
        })
        if event["type"] == "round.opened":
            slot["status"] = "open"
            slot["opened_at"] = event["created_at"]
        elif event["type"] == "round.closed":
            payload = event.get("payload") or {}
            slot["status"] = "closed"
            slot["closed_at"] = event["created_at"]
            slot["valid"] = payload.get("valid")
        elif event["type"] == "artifact.registered":
            aid = (event.get("payload") or {}).get("artifact_id")
            if aid and aid not in slot["artifact_ids"]:
                slot["artifact_ids"].append(aid)
        elif event["type"] == "correction.appended":
            slot["corrections"] += 1
    state = {
        "cycle_id": cfg["cycle_id"] if cfg else None,
        "rounds": {str(k): rounds[k] for k in sorted(rounds)},
        "counts": counts,
        "last_event_id": last_event_id,
        "config_sha256": (cfg or {}).get("config_sha256"),
    }
    return state


def projection_matches(state: dict, events: list, cfg: dict = None) -> list:
    """重算投影并与给定 state 比对，返回差异列表（空 = 一致）。"""
    rebuilt = build_state(events, cfg)
    problems = []
    if state.get("rounds") != rebuilt["rounds"]:
        problems.append("state-rounds-mismatch")
    if state.get("counts") != rebuilt["counts"]:
        problems.append("state-counts-mismatch")
    if state.get("last_event_id") != rebuilt["last_event_id"]:
        problems.append("state-stale-or-rewound: last_event_id=%s 重算=%s"
                        % (state.get("last_event_id"), rebuilt["last_event_id"]))
    return problems


def save_state(path, state: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def load_state(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))
