"""human_gate：人类门控——只登记、待回执、阻塞推进，绝不代行（L18）。

门类型：budget / legal / privacy / external_access / ethics / publication /
human_decision。未获回执的相关路线一律阻塞；周期末默认停止，开启下一周期必须
有人类显式回执（完成判据第 5 条的工程实现）。
"""
from __future__ import annotations

GATE_TYPES = ("budget", "legal", "privacy", "external_access",
              "ethics", "publication", "human_decision")


class HumanGateError(Exception):
    pass


class HumanGateBook:
    def __init__(self, ledger):
        self.ledger = ledger

    def request(self, gate_id: str, gate_type: str, *, summary: str,
                route_id: str = None, action_hint: str = None,
                actor: str = "agent", created_at: str = None) -> dict:
        """登记门控待办；生成 await 事件，不执行任何外部动作。"""
        if gate_type not in GATE_TYPES:
            raise HumanGateError("gate_type 必须是受控词表 %s" % (GATE_TYPES,))
        return self.ledger.append("gate.requested", {
            "gate_id": gate_id, "gate_type": gate_type, "summary": summary,
            "route_id": route_id, "action_hint": action_hint,
            "status": "awaiting_human",
        }, actor=actor, created_at=created_at)

    def receipt(self, gate_id: str, *, approved_by: str, scope: str,
                budget=None, expires_at: str = None, sha256_target: str = None,
                actor: str = "human", created_at: str = None) -> dict:
        """人类回执：授权范围、预算、到期时间、可选的对象哈希。不可伪造批准人。"""
        if not approved_by or approved_by == "agent":
            raise HumanGateError("approved_by 必须是真实人类标识")
        if not scope:
            raise HumanGateError("回执必须写明授权范围 scope")
        events = self.ledger.read_all()
        if not any(e["type"] == "gate.requested" and
                   (e.get("payload") or {}).get("gate_id") == gate_id for e in events):
            raise HumanGateError("gate %s 未登记即回执（先 request 再 receipt）" % gate_id)
        return self.ledger.append("gate.human_receipt", {
            "gate_id": gate_id, "approved_by": approved_by, "scope": scope,
            "budget": budget, "expires_at": expires_at, "sha256_target": sha256_target,
        }, actor=actor, created_at=created_at)

    @staticmethod
    def pending(events) -> list:
        """未获回执的门（requested − receipted）。"""
        requested, receipted = {}, set()
        for e in events:
            p = e.get("payload") or {}
            if e["type"] == "gate.requested":
                requested[p.get("gate_id")] = p
            elif e["type"] == "gate.human_receipt":
                receipted.add(p.get("gate_id"))
        return [gid for gid in requested if gid not in receipted]

    @classmethod
    def blocked_routes(cls, events) -> set:
        return {(e.get("payload") or {}).get("route_id")
                for e in events
                if e["type"] == "gate.requested"
                and (e.get("payload") or {}).get("route_id")
                and (e.get("payload") or {}).get("gate_id") in cls.pending(events)}

    def assert_route_unblocked(self, route_id: str) -> None:
        if route_id in self.blocked_routes(self.ledger.read_all()):
            raise HumanGateError("路线 %s 有人审门未获回执，推进被阻塞" % route_id)


def require_next_cycle_approval(events) -> None:
    """周期末默认停止：开启下一周期必须有 human_decision 回执（scope 含 next_cycle）。"""
    requests = {(e.get("payload") or {}).get("gate_id"): (e.get("payload") or {})
                for e in events if e["type"] == "gate.requested"}
    for e in events:
        if e["type"] != "gate.human_receipt":
            continue
        p = e.get("payload") or {}
        req = requests.get(p.get("gate_id"), {})
        if req.get("gate_type") == "human_decision" and "next_cycle" in str(p.get("scope", "")):
            return
    raise HumanGateError("周期已结束：默认停止。开启下一周期须人类显式批准并写回执。")
