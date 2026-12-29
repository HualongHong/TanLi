"""review：5/20 轮评审包——先出结构化 pack，叙述交给 LLM（教训 L15）。

pack 内所有数字由事件重算；叙述中的每个数字必须能回指 pack 字段。mini=最近 5 轮
合并/去重/修剪；anchor=最近 20 轮换向：覆盖审计、查重、异常审查、下一窗口计划。
"""
from __future__ import annotations

from audit import computed_counts
from cycle_config import expected_round_types
from round_index import validate_index


def _closed_rounds(events):
    opened, closed = {}, {}
    for e in events:
        if e["type"] == "round.opened":
            opened[e.get("round_id")] = e["created_at"]
        elif e["type"] == "round.closed":
            closed[e.get("round_id")] = (e.get("payload") or {})
    return opened, closed


def build_review_pack(events, index, cfg, kind: str, *, window: int = None) -> dict:
    if kind not in ("mini", "anchor"):
        raise ValueError("kind 必须是 mini|anchor")
    if window is None:
        window = 5 if kind == "mini" else 20
    opened, closed = _closed_rounds(events)
    recent = sorted(r for r in closed if r is not None)[-window:]

    artifact_paths = {}
    for e in events:
        if e["type"] == "artifact.registered":
            p = (e.get("payload") or {}).get("path")
            artifact_paths.setdefault(p, []).append(e.get("round_id"))
    duplicates = {p: rids for p, rids in artifact_paths.items() if p and len(rids) > 1}

    pack = {
        "kind": kind,
        "cycle_id": cfg["cycle_id"],
        "config_sha256": cfg.get("config_sha256"),
        "window_rounds": recent,
        "computed": {
            "counts": computed_counts(events),
            "closed_in_window": len(recent),
            "artifact_paths_total": len([p for p in artifact_paths if p]),
            "duplicate_paths": duplicates,
        },
        "index_violations": validate_index(index, cfg),
        "next_window_plan_skeleton": [
            {"round_id": rid, "round_type": t, "record_path":
             (index.get(rid) or {}).get("record_path")}
            for rid, t in _next_window(index, cfg, recent, window)
        ],
    }
    if kind == "anchor":
        pack["coverage"] = _coverage(index, cfg)
        pack["required_actions"] = [
            "重读原始目标，输出目标—路线覆盖表",
            "列出至少 2 个新方向（至少 1 个来自未使用的视角）",
            "全历史查重（duplicate_paths 必须清空或标 alias）",
            "异常银行审查与休眠路线重启条件核对",
            "明确下一窗口不做什么",
        ]
    else:
        pack["required_actions"] = [
            "合并/去重最近 5 轮线索与产物",
            "纠正来源，重算优先级",
            "选择下一 5 轮主题",
        ]
    return pack


def _next_window(index, cfg, recent, window):
    if not recent:
        start = cfg["project_round_start"]
    else:
        start = max(recent) + 1
    out = []
    for rid in range(start, min(start + window, cfg["project_round_end"] + 1)):
        entry = index.get(rid)
        if entry and entry.get("source_kind") == "transition_no_round_log":
            continue
        seq = expected_round_types(cfg)
        out.append((rid, seq[rid - cfg["project_round_start"]]))
    return out


def _coverage(index, cfg):
    """按类型与路线的覆盖矩阵（重算，不靠叙述）。"""
    seq = expected_round_types(cfg)
    cov = {"by_type": {"S": 0, "L": 0, "R": 0}, "by_route": {}}
    for offset, rid in enumerate(range(cfg["project_round_start"], cfg["project_round_end"] + 1)):
        entry = index.get(rid)
        if not entry or entry.get("source_kind") == "transition_no_round_log":
            continue
        if entry.get("status") != "closed":  # 覆盖只算已关闭轮次
            continue
        cov["by_type"][seq[offset]] += 1
        route = entry.get("route_id") or "unassigned"
        cov["by_route"][route] = cov["by_route"].get(route, 0) + 1
    return cov
