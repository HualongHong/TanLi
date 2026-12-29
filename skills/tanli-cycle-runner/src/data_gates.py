"""data_gates：数据门禁状态机（DESIGN §2.4-5 / §3.5）。

blocked/partial 必须带可核查说明；blocked 相关分析只能落预定义审计/敏感性/阴性
模板；blocked 路线有轮次预算；数据到达按重启条件重开。决策了大部分轮次上限的是
数据可得性，不是模型勤奋程度（NEXT100 教训 6）。
"""
from __future__ import annotations

GATE_STATUSES = ("complete", "partial", "blocked", "missing", "unknown")
# blocked/missing 时允许的降级模板（其余分析一律拒绝 close）
ALLOWED_BLOCKED_TEMPLATES = ("audit", "sensitivity", "negative")


class DataGateError(Exception):
    pass


class DataGateBook:
    def __init__(self):
        self.gates = {}       # dataset_id -> gate dict
        self._blocked_rounds = {}  # (route_id, dataset_id) -> int
        self._budget = {}     # dataset_id -> max blocked rounds

    def update(self, dataset_id: str, *, status: str, round_id: int,
               explanation: str = None, action: str = None, missing=None,
               restart_condition: str = None, owner: str = None) -> dict:
        """登记/变更门禁状态；blocked/partial 必须给可核查说明。"""
        if status not in GATE_STATUSES:
            raise DataGateError("status 必须是受控词表 %s" % (GATE_STATUSES,))
        if status in ("blocked", "partial") and not explanation:
            raise DataGateError("blocked/partial 必须带 explanation（可核查说明），"
                                "不允许用 metadata 糊过去")
        gate = self.gates.get(dataset_id, {})
        gate.update({
            "dataset_id": dataset_id,
            "status": status,
            "last_checked_round": round_id,
            "explanation": explanation,
            "action": action,
            "missing": missing,
            "restart_condition": restart_condition,
            "owner": owner,
            "changed_since": gate.get("status") != status,
        })
        self.gates[dataset_id] = gate
        return gate

    def snapshot(self) -> dict:
        return {k: dict(v) for k, v in self.gates.items()}

    def check_round_entry(self, dataset_ids, template_kind) -> list:
        """轮级门禁：引用 blocked/missing 数据集时，template_kind 必须降级。"""
        problems = []
        for ds in dataset_ids or []:
            gate = self.gates.get(ds)
            if not gate:
                problems.append({"rule": "DG-unknown-dataset", "dataset": ds,
                                 "detail": "数据集未建门禁档案即被引用"})
                continue
            if gate["status"] in ("blocked", "missing") \
                    and template_kind not in ALLOWED_BLOCKED_TEMPLATES:
                problems.append({
                    "rule": "DG-blocked-requires-template",
                    "dataset": ds,
                    "detail": "status=%s 时分析只能落 %s 模板，得到 %r"
                              % (gate["status"], ALLOWED_BLOCKED_TEMPLATES, template_kind)})
        return problems

    def set_blocked_budget(self, dataset_id: str, max_blocked_rounds: int) -> None:
        self._budget[dataset_id] = max_blocked_rounds

    def track_blocked_round(self, route_id: str, dataset_id: str) -> int:
        key = (route_id, dataset_id)
        self._blocked_rounds[key] = self._blocked_rounds.get(key, 0) + 1
        return self._blocked_rounds[key]

    def budget_violations(self) -> list:
        """blocked 预算：同一路线在同一 blocked 数据集上消耗超限即违规。"""
        problems = []
        for (route_id, dataset_id), n in self._blocked_rounds.items():
            budget = self._budget.get(dataset_id)
            if budget is not None and n > budget:
                problems.append({
                    "rule": "DG-blocked-budget-exceeded",
                    "route": route_id, "dataset": dataset_id,
                    "detail": "blocked 消耗 %d 轮 > 预算 %d 轮（应重规划或显式收束）" % (n, budget)})
        return problems

    def reopen_triggers(self) -> list:
        """数据到达（状态变好）且带重启条件的数据集：触发路线重开审查。"""
        return [ds for ds, g in self.gates.items()
                if g.get("changed_since") and g["status"] == "complete"
                and g.get("restart_condition")]
