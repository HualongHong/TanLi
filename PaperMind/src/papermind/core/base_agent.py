"""Abstract base class for all PaperMind agents."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from .agent_input import AgentInput, AgentResult, ValidationReport


class AgentBase(ABC):
    """通用 Agent 接口。

    所有 Agent 必须继承此类，并实现 :meth:`execute` 与 :meth:`validate_output`。
    """

    agent_id: ClassVar[str] = ""
    name: ClassVar[str] = ""
    input_schema: ClassVar[dict[str, Any]] = {}
    output_schema: ClassVar[dict[str, Any]] = {}
    required_capabilities: ClassVar[list[str]] = []

    @abstractmethod
    def execute(self, inputs: AgentInput) -> AgentResult:
        """执行 Agent 任务。

        Args:
            inputs: 包含 task_id、agent_id、inputs、context、config 的输入载荷。

        Returns:
            AgentResult: 执行结果，包括输出文件路径、日志、下一步建议等。
        """
        raise NotImplementedError

    def validate_output(self, result: AgentResult) -> ValidationReport:
        """校验输出是否符合 schema 与质量要求。

        子类可覆盖此方法来添加自定义校验。默认仅校验输出文件路径非空（当状态成功时）。
        """
        report = ValidationReport(valid=True)
        if result.is_success() and not result.outputs:
            report.add_warning("Agent marked success but produced no outputs.")
        return report

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} {self.agent_id}: {self.name}>"
