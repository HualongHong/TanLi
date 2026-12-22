"""Agents A9.1-A9.5: 论文撰写 Agent.

支持方法、结果、讨论、引言等章节的生成，
输出到 ``manuscript/`` 目录。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory


SECTION_PROMPTS: Dict[str, str] = {
    "methods": (
        "你是一位医学/生命科学论文写作专家。请根据以下研究方案、实际分析脚本和 EDA 发现，"
        "撰写论文的 **方法（Methods）** 部分。要求：\n"
        "1. 包含研究设计、数据来源、变量定义、统计分析方法。\n"
        "2. 使用过去时态、被动语态。\n"
        "3. 足够详细，使他人可重复。\n"
        "4. 引用统计软件/库版本。\n"
    ),
    "results": (
        "你是一位医学/生命科学论文写作专家。请根据以下模型结果、图表和 EDA 发现，"
        "撰写论文的 **结果（Results）** 部分。要求：\n"
        "1. 按逻辑顺序呈现主要发现。\n"
        "2. 必须包含效应量、95% 置信区间和 p 值。\n"
        "3. 不对现象做解释（解释留在讨论部分）。\n"
        "4. 数字必须与输入完全一致。\n"
    ),
    "discussion": (
        "你是一位医学/生命科学论文写作专家。请根据以下主要发现、文献对比和知识缺口，"
        "撰写论文的 **讨论（Discussion）** 部分。要求：\n"
        "1. 总结核心发现。\n"
        "2. 与已有文献对比：一致、矛盾或新发现。\n"
        "3. 探讨可能的机制。\n"
        "4. 说明局限性与未来研究方向。\n"
    ),
    "introduction": (
        "你是一位医学/生命科学论文写作专家。请根据以下领域背景、文献计量摘要和知识缺口，"
        "撰写论文的 **引言（Introduction）** 部分。要求：\n"
        "1. 从宏观背景逐步聚焦到具体问题。\n"
        "2. 清晰陈述研究缺口。\n"
        "3. 末尾明确本研究目的与创新点。\n"
    ),
}


class ManuscriptAgent(AgentBase):
    """通用论文撰写 Agent.

    输入:
        - section: str 章节名称 (methods|results|discussion|introduction)
        - final_study_protocol.md: str 方案路径
        - model_results.json: str 模型结果路径（results 时需要）
        - eda_findings.md: str EDA 发现路径（可选）
        - gap_analysis.md: str 缺口报告路径（可选）
        - bibliometric_report.md: str 文献计量报告路径（可选）
        - figure_stats_mapping.json: str 图表映射路径（可选）
        - llm_config: dict LLM 配置（可选，默认 mock）
    输出:
        - manuscript/{section}.md
    """

    agent_id = "A9.x"
    name = "论文撰写 Agent"
    section: str = ""
    output_filename: str = ""

    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "section": {"type": "string", "enum": list(SECTION_PROMPTS.keys())},
            "final_study_protocol.md": {"type": "string"},
            "model_results.json": {"type": "string"},
            "eda_findings.md": {"type": "string"},
            "gap_analysis.md": {"type": "string"},
            "bibliometric_report.md": {"type": "string"},
            "figure_stats_mapping.json": {"type": "string"},
            "llm_config": {"type": "object"},
        },
        "required": ["section", "final_study_protocol.md"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "manuscript.md": {"type": "string"},
        },
        "required": ["manuscript.md"],
    }
    required_capabilities: List[str] = ["llm", "technical_writing"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        section = inputs.inputs.get("section") or self.section
        protocol_path = inputs.inputs.get("final_study_protocol.md")
        if not section or not protocol_path:
            return self._error("缺少必填输入: section 和 final_study_protocol.md")

        protocol_path_obj = Path(protocol_path)
        if not protocol_path_obj.exists():
            return self._error(f"研究方案不存在: {protocol_path}")

        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        manuscript_dir = project_dir / "manuscript"
        manuscript_dir.mkdir(parents=True, exist_ok=True)

        context = self._build_context(inputs)
        context["section"] = section
        context["protocol"] = protocol_path_obj.read_text(encoding="utf-8")

        try:
            text = self._generate_section(context, llm_config)
        except Exception as exc:  # pragma: no cover
            return self._error(f"生成章节失败: {exc}")

        output_path = manuscript_dir / f"{section}.md"
        output_path.write_text(text, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"manuscript.md": str(output_path)},
            logs=f"已生成 {section} 章节",
            metadata={"section": section},
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @staticmethod
    def _build_context(inputs: AgentInput) -> Dict[str, str]:
        context: Dict[str, str] = {}
        keys = [
            "model_results.json",
            "eda_findings.md",
            "gap_analysis.md",
            "bibliometric_report.md",
            "figure_stats_mapping.json",
        ]
        for key in keys:
            path = inputs.inputs.get(key)
            if path and Path(path).exists():
                content = Path(path).read_text(encoding="utf-8")
                if key.endswith(".json"):
                    try:
                        data = json.loads(content)
                        content = json.dumps(data, ensure_ascii=False, indent=2)[:3000]
                    except Exception:
                        pass
                context[key] = content[:3000]
        return context

    def _generate_section(
        self, context: Dict[str, str], llm_config: Dict[str, Any]
    ) -> str:
        section = context["section"]
        prompt = SECTION_PROMPTS.get(section, SECTION_PROMPTS["methods"])
        prompt += "\n\n研究方案:\n" + context.get("protocol", "")[:2000]

        for key in ["model_results.json", "eda_findings.md", "gap_analysis.md", "bibliometric_report.md", "figure_stats_mapping.json"]:
            if key in context:
                prompt += f"\n\n{key}:\n" + context[key]

        prompt += "\n\n请直接输出 Markdown 格式的章节内容，不要添加额外说明。"

        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            response = client.generate(prompt)
            content = response.content
            if content.strip():
                return content
        except Exception:  # pragma: no cover
            pass

        return self._template_section(section, context)

    @staticmethod
    def _template_section(section: str, context: Dict[str, str]) -> str:
        protocol = context.get("protocol", "")
        title = protocol.splitlines()[0] if protocol else f"{section.capitalize()} Section"
        return f"# {title}\\n\\n*{section.capitalize()} section generated by PaperMind A9.x.*\\n\\n（配置 LLM 后可生成完整内容）\\n"


class MethodsAgent(ManuscriptAgent):
    agent_id = "A9.1"
    name = "方法撰写 Agent"
    section = "methods"


class ResultsAgent(ManuscriptAgent):
    agent_id = "A9.2"
    name = "结果撰写 Agent"
    section = "results"


class DiscussionAgent(ManuscriptAgent):
    agent_id = "A9.4"
    name = "讨论撰写 Agent"
    section = "discussion"


class IntroductionAgent(ManuscriptAgent):
    agent_id = "A9.5"
    name = "引言撰写 Agent"
    section = "introduction"
