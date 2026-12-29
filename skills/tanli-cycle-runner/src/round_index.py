"""round index：轮次索引——每条轮次恰好一条 canonical 记录的唯一事实源。

防的反模式（DESIGN §2.5）：靠文件名推断轮次类型、编号缺口/重号、goal 计数与
项目轮次混用。过渡轮（transition）必须显式声明，不伪造记录。
"""
from __future__ import annotations

import json
from pathlib import Path

from cycle_config import VALID_ROUND_TYPES, expected_round_types

SOURCE_TRANSITION = "transition_no_round_log"
SOURCE_GOAL_ROUND = "goal_round"

VALID_STATUS = ("planned", "open", "closed", "blocked", "skipped")


class RoundIndex:
    def __init__(self, cycle_id: str):
        self.cycle_id = cycle_id
        self.entries = {}  # round_id -> entry dict

    def add(self, entry: dict) -> None:
        if not isinstance(entry, dict) or "round_id" not in entry:
            raise ValueError("轮次记录必须至少含 round_id")
        rid = entry["round_id"]
        if rid in self.entries:
            raise ValueError("duplicate canonical record for round %s" % rid)
        self.entries[rid] = dict(entry)

    def get(self, round_id):
        return self.entries.get(round_id)

    def __len__(self):
        return len(self.entries)

    def save(self, path) -> None:
        rows = [self.entries[k] for k in sorted(self.entries)]
        Path(path).write_text(
            json.dumps({"cycle_id": self.cycle_id, "rounds": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8")

    @staticmethod
    def load(path) -> "RoundIndex":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        idx = RoundIndex(data["cycle_id"])
        for entry in data["rounds"]:
            rid = entry["round_id"]
            if rid in idx.entries:
                raise ValueError("duplicate round_id %s in %s" % (rid, path))
            idx.entries[rid] = entry
        return idx


def validate_index(index: RoundIndex, cfg: dict) -> list:
    """对锁定 config 校验索引，返回违规列表（空 = 通过）。全部判定可复算。"""
    violations = []
    start, end = cfg["project_round_start"], cfg["project_round_end"]
    expected = expected_round_types(cfg)
    declared_transition = set()

    for rid, entry in sorted(index.entries.items()):
        src = entry.get("source_kind", "new")
        if src == SOURCE_TRANSITION:
            declared_transition.add(rid)
        if src == SOURCE_GOAL_ROUND:
            violations.append({
                "round": rid, "rule": "goal-round-mixed-with-project-rounds",
                "detail": "goal 计数不得充当项目轮次（source_kind=%s）" % src})
        rtype = entry.get("round_type")
        if src != SOURCE_TRANSITION and rtype not in VALID_ROUND_TYPES:
            violations.append({"round": rid, "rule": "bad-round-type", "detail": repr(rtype)})
        status = entry.get("status", "planned")
        if status not in VALID_STATUS:
            violations.append({"round": rid, "rule": "bad-status", "detail": repr(status)})
        if src == SOURCE_TRANSITION:
            if entry.get("record_path"):
                violations.append({
                    "round": rid, "rule": "transition-with-record",
                    "detail": "过渡轮不得伪造轮次记录；作为普通 artifact 另行登记"})
        elif not entry.get("record_path"):
            violations.append({"round": rid, "rule": "missing-record-path", "detail": ""})
        if entry.get("goal_round") is not None and entry["goal_round"] != rid:
            violations.append({
                "round": rid, "rule": "goal-round-mismatch",
                "detail": "goal_round=%s 与项目轮次 %s 不一致（双计数器必须显式分离）"
                          % (entry["goal_round"], rid)})

    # 覆盖：配置范围内每个轮次必须恰好一条记录，或为显式声明的过渡轮
    for offset, rid in enumerate(range(start, end + 1)):
        entry = index.entries.get(rid)
        if entry is None:
            violations.append({
                "round": rid, "rule": "round-gap",
                "detail": "配置范围内缺少轮次记录；若为过渡轮须声明 source_kind=%s" % SOURCE_TRANSITION})
        elif rid not in declared_transition:
            want = expected[offset]
            got = entry.get("round_type")
            if got != want:
                violations.append({
                    "round": rid, "rule": "round-type-mismatch",
                    "detail": "cycle_round=%d 期望 %s，登记 %s" % (offset + 1, want, got)})

    # cycle_round 连续且不重复（除过渡轮外）
    seen_cycle_rounds = {}
    for rid, entry in sorted(index.entries.items()):
        cr = entry.get("cycle_round")
        if cr is None or entry.get("source_kind") == SOURCE_TRANSITION:
            continue
        if not (isinstance(cr, int) and 1 <= cr <= end - start + 1):
            violations.append({"round": rid, "rule": "bad-cycle-round", "detail": repr(cr)})
        elif cr in seen_cycle_rounds:
            violations.append({
                "round": rid, "rule": "duplicate-cycle-round",
                "detail": "cycle_round=%d 同时被轮次 %s 与 %s 占用" % (cr, seen_cycle_rounds[cr], rid)})
        else:
            seen_cycle_rounds[cr] = rid
    return violations
