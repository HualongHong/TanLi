"""Workflow orchestrator that coordinates agents, state, and audit/logging."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

from .agent_input import AgentInput, AgentResult
from .audit_logger import AuditLogger
from .base_agent import AgentBase
from .context import ContextManager
from .gateway import DecisionGateway, DecisionOutcome
from .message_bus import MessageBus
from .state_machine import StateMachine, WorkflowState


class WorkflowOrchestrator:
    """工作流编排器。

    维护状态机、上下文、审计日志和消息总线，按阶段调用已注册的 Agent。
    """

    def __init__(
        self,
        project_dir: str | Path,
        max_rework: int = 3,
    ) -> None:
        self.project_dir = Path(project_dir)
        self.context = ContextManager(self.project_dir)
        self.logger = AuditLogger(self.project_dir / "logs")
        self.bus = MessageBus(self.project_dir / "logs")
        self.state_machine = StateMachine(max_rework=max_rework)
        self._agents: dict[str, AgentBase] = {}

    def register_agent(self, agent: AgentBase) -> None:
        """注册 Agent 实例。"""
        self._agents[agent.agent_id] = agent

    def _input_hash(self, inputs: dict[str, Any]) -> str:
        payload = "|".join(f"{k}={v}" for k, v in sorted(inputs.items())).encode("utf-8")
        return f"sha256:{hashlib.sha256(payload).hexdigest()}"

    def run_agent(
        self,
        agent_id: str,
        inputs: dict[str, Any],
        config: dict[str, Any] | None = None,
    ) -> AgentResult:
        """运行指定 Agent 并记录审计日志和事件。"""
        agent = self._agents.get(agent_id)
        if agent is None:
            raise ValueError(f"Agent '{agent_id}' is not registered.")

        stage = self._agent_stage(agent_id)
        task_id = f"{self.project_dir.name}-{agent_id}-{int(time.time())}"
        shared_context = self.context.all_outputs()
        shared_context["project_dir"] = str(self.project_dir)
        agent_input = AgentInput(
            task_id=task_id,
            agent_id=agent_id,
            inputs=inputs,
            context=shared_context,
            config=config or {},
        )

        start = time.time()
        result = agent.execute(agent_input)
        duration = time.time() - start

        # Persist output references
        output_files: list[str] = []
        for name, path in result.outputs.items():
            resolved = self.context.register_output(stage, agent_id, name, path)
            output_files.append(str(resolved))

        # Audit log
        self.logger.log(
            stage=stage,
            agent_id=agent_id,
            event="agent_executed",
            status=result.status.value,
            input_hash=self._input_hash(inputs),
            output_files=output_files,
            duration_sec=round(duration, 3),
            metadata=result.metadata,
        )

        # Message bus
        self.bus.publish(
            event_type="agent_complete",
            agent_id=agent_id,
            stage=stage,
            status=result.status.value,
            output_files=output_files,
            next_action=result.next_recommendation.value,
            metadata=result.metadata,
        )

        return result

    def _agent_stage(self, agent_id: str) -> int:
        """根据 agent_id 前缀推断阶段编号，例如 A1.1 -> 1。"""
        if agent_id.startswith("A"):
            try:
                return int(agent_id.split(".")[0][1:])
            except ValueError:
                pass
        return 0

    def advance_state(self) -> WorkflowState:
        """推进状态机。"""
        return self.state_machine.advance()

    def evaluate_gateway(self, stat_review_path: str | None = None) -> DecisionOutcome:
        """评估 G1 网关，可能触发回退。"""
        decision = DecisionGateway.g1_stat_review(stat_review_path)
        if decision.outcome == DecisionOutcome.NEEDS_REWORK:
            self.state_machine.request_rework()
        else:
            self.state_machine.advance()
        return decision.outcome

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_dir": str(self.project_dir),
            "state_machine": self.state_machine.to_dict(),
            "registered_agents": list(self._agents.keys()),
        }
