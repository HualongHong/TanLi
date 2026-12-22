"""Agent A5.0: 框架整合 Agent.

整合 EDA 发现、选定 Proposal 和知识缺口，生成 ``final_study_protocol.md``。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory


class ProtocolAgent(AgentBase):
    """A5.0 框架整合 Agent.

    输入:
        - proposal_list.md: str proposal 列表路径
        - eda_findings.md: str EDA 发现路径（可选）
        - gap_analysis.md: str 缺口分析报告路径（可选）
        - selected_proposal_index: int 选中的 proposal 索引（默认 0）
        - human_input: dict 人类专家输入（可选）
        - llm_config: dict LLM 配置（可选，默认 mock）
    输出:
        - final_study_protocol.md: 最终研究方案
    """

    agent_id = "A5.0"
    name = "框架整合 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "proposal_list.md": {"type": "string"},
            "eda_findings.md": {"type": "string"},
            "gap_analysis.md": {"type": "string"},
            "selected_proposal_index": {"type": "integer", "default": 0},
            "human_input": {"type": "object"},
            "llm_config": {"type": "object"},
        },
        "required": ["proposal_list.md"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "final_study_protocol.md": {"type": "string"},
        },
        "required": ["final_study_protocol.md"],
    }
    required_capabilities: List[str] = ["llm", "document_generation"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        proposal_path = inputs.inputs.get("proposal_list.md")
        if not proposal_path:
            return self._error("缺少必填输入: proposal_list.md")

        proposal_path_obj = Path(proposal_path)
        if not proposal_path_obj.exists():
            return self._error(f"proposal 文件不存在: {proposal_path}")

        eda_path = inputs.inputs.get("eda_findings.md")
        gap_path = inputs.inputs.get("gap_analysis.md")
        selected_index = int(inputs.inputs.get("selected_proposal_index", 0))
        human_input = inputs.inputs.get("human_input", {})
        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "protocol"
        output_dir.mkdir(parents=True, exist_ok=True)

        proposal_text = proposal_path_obj.read_text(encoding="utf-8")
        selected_proposal = self._extract_selected_proposal(proposal_text, selected_index)
        if not selected_proposal:
            return self._error(f"无法提取索引为 {selected_index} 的 proposal")

        eda_text = ""
        if eda_path and Path(eda_path).exists():
            eda_text = Path(eda_path).read_text(encoding="utf-8")

        gap_text = ""
        if gap_path and Path(gap_path).exists():
            gap_text = Path(gap_path).read_text(encoding="utf-8")

        protocol = self._generate_protocol(
            selected_proposal, eda_text, gap_text, human_input, llm_config
        )
        protocol_path = output_dir / "final_study_protocol.md"
        protocol_path.write_text(protocol, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"final_study_protocol.md": str(protocol_path)},
            logs="已生成 final_study_protocol.md",
            metadata={"selected_proposal_index": selected_index},
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @staticmethod
    def _extract_selected_proposal(text: str, index: int) -> Optional[Dict[str, str]]:
        """从 proposal_list.md 中提取指定索引的 proposal。"""
        # 按 "## Proposal" 分割
        parts = re.split(r"## Proposal \d+", text)
        if len(parts) <= index + 1:
            return None
        selected = parts[index + 1]

        key_map = {
            "研究问题": "research_question",
            "question": "research_question",
            "假设": "hypothesis",
            "hypothesis": "hypothesis",
            "分析方法": "analysis_method",
            "analysis method": "analysis_method",
            "预期发现": "expected_finding",
            "expected finding": "expected_finding",
            "创新性": "novelty_score",
            "novelty": "novelty_score",
            "可行性": "feasibility_score",
            "feasibility": "feasibility_score",
        }
        proposal: Dict[str, str] = {}
        for line in selected.splitlines():
            match = re.match(r"\*\*(.+?)\*\*:\s*(.*)$", line.strip())
            if match:
                key, value = match.groups()
                key_en = key_map.get(key.strip().lower(), key.lower().replace(" ", "_"))
                proposal[key_en] = value.strip()
        return proposal if proposal else {"raw": selected.strip()}

    def _generate_protocol(
        self,
        selected_proposal: Dict[str, str],
        eda_text: str,
        gap_text: str,
        human_input: Dict[str, Any],
        llm_config: Dict[str, Any],
    ) -> str:
        """生成最终研究方案。"""
        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            prompt = self._build_protocol_prompt(
                selected_proposal, eda_text, gap_text, human_input
            )
            response = client.generate(prompt)
            content = response.content
            # 如果 LLM 输出明显不是协议文档，回退到模板
            if "# 研究方案" in content or "## 研究问题" in content:
                return content
        except Exception:  # pragma: no cover
            pass
        return self._template_protocol(selected_proposal, eda_text, gap_text, human_input)

    @staticmethod
    def _build_protocol_prompt(
        selected_proposal: Dict[str, str],
        eda_text: str,
        gap_text: str,
        human_input: Dict[str, Any],
    ) -> str:
        return (
            "你是一位临床研究方法学专家。请根据以下选定的 proposal、EDA 发现、"
            "知识缺口报告和人类专家补充信息，撰写一份中文最终研究方案预注册文档 "
            "（final_study_protocol.md）。\n\n"
            "文档应包含以下章节：\n"
            "1. 研究问题\n"
            "2. 假设\n"
            "3. 分析模型（主模型、协变量、亚组分析、敏感性分析）\n"
            "4. 假设检验标准（α、多重比较校正、效应量指标）\n"
            "5. 数据纳入排除标准\n"
            "6. 变量操作化定义\n"
            "7. 预期局限性与稳健性策略\n\n"
            "选定 Proposal:\n" + json.dumps(selected_proposal, ensure_ascii=False, indent=2) + "\n\n"
            "EDA 发现:\n" + eda_text[:1500] + "\n\n"
            "知识缺口报告:\n" + gap_text[:1500] + "\n\n"
            "人类专家输入:\n" + json.dumps(human_input, ensure_ascii=False, indent=2) + "\n\n"
            "请直接输出 Markdown 文档，不要添加额外说明。"
        )

    @staticmethod
    def _template_protocol(
        selected_proposal: Dict[str, str],
        eda_text: str,
        gap_text: str,
        human_input: Dict[str, Any],
    ) -> str:
        """当 LLM 不可用时使用模板生成协议。"""
        question = selected_proposal.get("research_question", "")
        hypothesis = selected_proposal.get("hypothesis", "")
        method = selected_proposal.get("analysis_method", "")

        lines = [
            "# 研究方案预注册",
            "",
            "## 研究问题",
            question or "待补充",
            "",
            "## 假设",
            hypothesis or "H1: 待补充",
            "",
            "## 分析模型",
            f"- 主模型: {method or '多元线性/逻辑回归（根据变量类型选择）'}",
            "- 协变量: 年龄、性别等基线变量（根据 EDA 与领域知识调整）",
            "- 亚组分析: 按性别、年龄组分层（可选）",
            "- 敏感性分析: 剔除缺失>20% 的样本后重新拟合",
            "",
            "## 假设检验标准",
            "- α = 0.05（双侧）",
            "- 多重比较校正: Bonferroni（如适用）",
            "- 效应量指标: 连续结局报告 β (95% CI)；二分类结局报告 OR (95% CI)",
            "",
            "## 数据纳入排除标准",
            "- 纳入: 完整记录关键暴露与结局变量的样本",
            "- 排除: 关键变量缺失超过 50% 的样本；明显违背纳入标准的记录",
            "",
            "## 变量操作化定义",
            "- 结局变量: 根据研究问题确定",
            "- 暴露变量: 根据研究问题确定",
            "- 协变量: 年龄、性别、BMI 等",
            "",
            "## EDA 关键提示",
            eda_text[:800] if eda_text else "（无 EDA 输入）",
            "",
            "## 知识缺口依据",
            gap_text[:800] if gap_text else "（无缺口分析报告）",
            "",
            "## 人类专家补充",
            json.dumps(human_input, ensure_ascii=False, indent=2) if human_input else "（无）",
            "",
            "*本方案由模板生成；配置 LLM 后可获得更完整的预注册文档。*",
        ]
        return "\n".join(lines)
