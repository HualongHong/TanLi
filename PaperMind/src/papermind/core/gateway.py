"""Decision gateways for human-in-the-loop and automated checks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class DecisionOutcome(str, Enum):
    PASS = "PASS"
    NEEDS_REWORK = "NEEDS_REWORK"
    WAIT_HUMAN = "WAIT_HUMAN"


@dataclass
class Decision:
    outcome: DecisionOutcome
    feedback: str = ""
    metadata: dict[str, Any] | None = None


class DecisionGateway:
    """决策网关。

    当前实现 G1 统计审核网关的自动化判定逻辑；H1-H8 人类决策点统一由
    :meth:`human_decision` 接收并记录。
    """

    @staticmethod
    def g1_stat_review(stat_review_path: str | None = None) -> Decision:
        """G1：统计审核网关。

        目前为可扩展占位：若传入 ``stat_review_path`` 且内容含 ``NEEDS_REWORK``，
        则返回 NEEDS_REWORK，否则 PASS。真实实现应由 A7.1 Agent 生成结构化报告后解析。
        """
        if stat_review_path:
            try:
                with open(stat_review_path, "r", encoding="utf-8") as f:
                    content = f.read()
                if "NEEDS_REWORK" in content.upper():
                    return Decision(
                        outcome=DecisionOutcome.NEEDS_REWORK,
                        feedback="Statistical review indicates rework is required.",
                    )
            except FileNotFoundError:
                return Decision(
                    outcome=DecisionOutcome.NEEDS_REWORK,
                    feedback=f"Statistical review file not found: {stat_review_path}",
                )
        return Decision(
            outcome=DecisionOutcome.PASS,
            feedback="Statistical review passed.",
        )

    @staticmethod
    def human_decision(
        decision_point: str,
        decision: dict[str, Any],
        feedback: str = "",
    ) -> Decision:
        """记录人类在 H1-H8 决策点的决策。"""
        return Decision(
            outcome=DecisionOutcome.PASS,
            feedback=feedback or f"Human decision accepted at {decision_point}.",
            metadata={"decision_point": decision_point, "decision": decision},
        )
