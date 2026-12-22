"""Finite state machine for the PaperMind workflow."""

from __future__ import annotations

from enum import Enum
from typing import Any


class WorkflowState(str, Enum):
    """工作流状态码。"""

    S0_IDLE = "S0_IDLE"
    S1_DATA_READY = "S1_DATA_READY"
    S2_LIT_CORPUS = "S2_LIT_CORPUS"
    S3_PROPOSAL = "S3_PROPOSAL"
    S4_EDA = "S4_EDA"
    S5_PROTOCOL = "S5_PROTOCOL"
    S6_ANALYSIS = "S6_ANALYSIS"
    S7_STAT_REVIEW = "S7_STAT_REVIEW"
    S8_FIGURES = "S8_FIGURES"
    S9_WRITING = "S9_WRITING"
    S10_FINALIZE = "S10_FINALIZE"
    S11_COMPLETE = "S11_COMPLETE"
    S7_REWORK = "S7_REWORK"


class StateMachine:
    """管理工作流状态的推进、回退与重试计数。"""

    TRANSITIONS: dict[WorkflowState, WorkflowState] = {
        WorkflowState.S0_IDLE: WorkflowState.S1_DATA_READY,
        WorkflowState.S1_DATA_READY: WorkflowState.S2_LIT_CORPUS,
        WorkflowState.S2_LIT_CORPUS: WorkflowState.S3_PROPOSAL,
        WorkflowState.S3_PROPOSAL: WorkflowState.S4_EDA,
        WorkflowState.S4_EDA: WorkflowState.S5_PROTOCOL,
        WorkflowState.S5_PROTOCOL: WorkflowState.S6_ANALYSIS,
        WorkflowState.S6_ANALYSIS: WorkflowState.S7_STAT_REVIEW,
        WorkflowState.S7_STAT_REVIEW: WorkflowState.S8_FIGURES,
        WorkflowState.S8_FIGURES: WorkflowState.S9_WRITING,
        WorkflowState.S9_WRITING: WorkflowState.S10_FINALIZE,
        WorkflowState.S10_FINALIZE: WorkflowState.S11_COMPLETE,
    }

    def __init__(
        self,
        initial_state: WorkflowState = WorkflowState.S0_IDLE,
        max_rework: int = 3,
    ) -> None:
        self.state = initial_state
        self.max_rework = max_rework
        self.rework_count = 0

    def advance(self) -> WorkflowState:
        """状态推进到下一阶段。"""
        if self.state == WorkflowState.S7_REWORK:
            self.state = WorkflowState.S6_ANALYSIS
        else:
            self.state = self.TRANSITIONS.get(self.state, self.state)
        return self.state

    def request_rework(self) -> WorkflowState:
        """触发回退到 S6_ANALYSIS。超过最大重试次数则抛出异常。"""
        if self.state != WorkflowState.S7_STAT_REVIEW:
            raise ValueError(f"Cannot rework from state {self.state.value}")
        self.rework_count += 1
        if self.rework_count > self.max_rework:
            raise RuntimeError(
                f"Max rework limit ({self.max_rework}) exceeded; human intervention required."
            )
        self.state = WorkflowState.S7_REWORK
        return self.state

    def is_terminal(self) -> bool:
        """是否到达终态。"""
        return self.state == WorkflowState.S11_COMPLETE

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "max_rework": self.max_rework,
            "rework_count": self.rework_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StateMachine:
        return cls(
            initial_state=WorkflowState(data.get("state", WorkflowState.S0_IDLE.value)),
            max_rework=data.get("max_rework", 3),
        )
