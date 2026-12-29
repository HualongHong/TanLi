"""engine：轮次计划与关闭事务——长短轮自动化的执行内核。

单轮最小闭包（DESIGN §2.2）：可证伪问题 + 真实动作 + 可检查产物 + 五步记录。
close_round 把"产物登记 + round.closed"放进同一个 ledger 事务；无产物指针、L 轮
新开主实验、blocked 数据未走降级模板，一律拒绝关闭。stall 跟踪把"连续无新增"
转成强制的反证/整理轮，不空转。
"""
from __future__ import annotations

from pathlib import Path

import cycle_config as cc
from artifacts import build_artifact
from data_gates import DataGateBook
from ledger import Ledger
from round_index import RoundIndex

FIVE_STEPS = ("目标回溯与覆盖审计", "发现与证据状态", "异常与支线",
              "缺口池与选择", "下一轮目标与路线指纹")

DEFAULT_STALL_THRESHOLD = 3


class RoundRefused(Exception):
    """轮级门禁拒绝关闭/开启。"""


class CycleEngine:
    def __init__(self, root, cfg: dict, ledger: Ledger, index: RoundIndex,
                 gates: DataGateBook = None, *, stall_threshold: int = DEFAULT_STALL_THRESHOLD):
        self.root = Path(root)
        self.cfg = cfg
        self.ledger = ledger
        self.index = index
        self.gates = gates or DataGateBook()
        self.stall_threshold = stall_threshold
        self._stall = 0

    # ---- 计划 ----
    def plan_round(self, round_id: int) -> dict:
        """按 index/config 返回轮次规格；类型不靠文件名推断。"""
        entry = self.index.get(round_id)
        if entry is None:
            raise RoundRefused("轮次 %s 不在索引中（先建索引再计划）" % round_id)
        if entry.get("source_kind") == "transition_no_round_log":
            raise RoundRefused("轮次 %s 是显式声明的过渡轮，不产生轮次计划" % round_id)
        rtype = entry["round_type"]
        spec = {"round_id": round_id, "cycle_round": entry["cycle_round"],
                "round_type": rtype, "record_path": entry["record_path"],
                "required_sections": list(FIVE_STEPS),
                "artifact_required": True, "forced_kind": None,
                "constraints": []}
        if self._stall >= self.stall_threshold:
            spec["forced_kind"] = "counter_or_organize"
            spec["constraints"].append("连续 %d 轮无新增：本轮只能做反证/整理，"
                                       "并记录 blocked 原因" % self._stall)
        if rtype == "L":
            prev = [e["round_id"] for e in sorted(self.index.entries.values(),
                    key=lambda e: e["round_id"]) if e["round_id"] < round_id
                    and e.get("round_type") == "S"][-4:]
            spec["short_round_ids"] = prev
            spec["constraints"].append("长轮只综合：不得新开主实验/新拟合")
        elif rtype == "R":
            spec["window_round_ids"] = list(range(
                max(self.cfg["project_round_start"],
                    round_id - self.cfg["replan_offsets"][0] + 1), round_id + 1))
            spec["constraints"].append("重规划：覆盖审计/查重/异常审查/下一窗口计划，不新拟合")
        return spec

    # ---- 执行 ----
    def open_round(self, round_id: int, *, created_at: str = None,
                   actor: str = "agent") -> dict:
        entry = self.index.get(round_id)
        if entry is None:
            raise RoundRefused("轮次 %s 不在索引中" % round_id)
        if entry.get("status") == "closed":
            raise RoundRefused("轮次 %s 已关闭，禁止重复打开" % round_id)
        event = self.ledger.append("round.opened", {"cycle_round": entry["cycle_round"]},
                                   round_id=round_id, actor=actor, created_at=created_at)
        entry["status"] = "open"
        return event

    def close_round(self, round_id: int, *, record_path: str, summary: str,
                    artifact_paths: list, artifact_type: str = "table",
                    evidence_level: str = "computed", route_id: str = None,
                    novelty: bool = True, new_experiment: bool = False,
                    template_kind: str = None, dataset_ids: list = None,
                    actor: str = "agent", created_at: str = None) -> list:
        """单轮事务：产物登记 + round.closed 一次提交。违反轮级门禁则整体拒绝。"""
        entry = self.index.get(round_id)
        if entry is None:
            raise RoundRefused("轮次 %s 不在索引中" % round_id)
        rtype = entry.get("round_type")
        if rtype == "L" and new_experiment:
            raise RoundRefused("L 轮（长轮）只综合，禁止新开主实验/新拟合")
        if not artifact_paths:
            raise RoundRefused("无产物指针的轮次不得关闭（有动作+可检查产物=有效轮）")
        record = self.root / record_path
        if not record.is_file():
            raise RoundRefused("canonical 记录不存在: %s" % record_path)
        gate_problems = self.gates.check_round_entry(dataset_ids, template_kind)
        if gate_problems:
            raise RoundRefused("数据门禁拒绝: %s" % "; ".join(
                p["rule"] for p in gate_problems))

        items = []
        artifact_ids = []
        for i, rel in enumerate(artifact_paths, start=1):
            art = build_artifact(
                artifact_id="A-%04d-%02d" % (round_id, i), round_id=round_id,
                path=rel, type=artifact_type, evidence_level=evidence_level,
                route_id=route_id, root=self.root)
            artifact_ids.append(art["artifact_id"])
            items.append(("artifact.registered", art,
                          {"round_id": round_id, "actor": actor,
                           "created_at": created_at or None}))
        items.append(("round.closed",
                      {"valid": True, "artifact_ids": artifact_ids, "summary": summary},
                      {"round_id": round_id, "actor": actor, "created_at": created_at}))
        stall_after = 0 if novelty else self._stall + 1
        if stall_after >= self.stall_threshold:
            items.append(("stall.blocked",
                          {"stall_rounds": stall_after,
                           "action": "强制下一轮换反证/整理；仍无新增则该分支标记 blocked"},
                          {"round_id": round_id, "actor": actor,
                           "created_at": created_at or None}))
        events = self.ledger.extend_transaction(items)
        entry["status"] = "closed"
        self._stall = stall_after
        return events
