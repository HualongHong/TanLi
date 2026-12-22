"""Agent A3.2: Proposal 草拟 Agent.

基于知识缺口分析报告与对比矩阵，生成若干候选研究 proposal。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory


class ProposalAgent(AgentBase):
    """A3.2 Proposal 草拟 Agent.

    输入:
        - gap_analysis.md: str 缺口分析报告路径
        - comparison_matrix.csv: str 对比矩阵路径
        - llm_config: dict LLM 配置（可选，默认 mock）
        - max_proposals: int 最大 proposal 数量（默认 5）
    输出:
        - proposal_list.md: 候选 proposal 列表
    """

    agent_id = "A3.2"
    name = "Proposal 草拟 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "gap_analysis.md": {"type": "string"},
            "comparison_matrix.csv": {"type": "string"},
            "llm_config": {"type": "object"},
            "max_proposals": {"type": "integer", "default": 5},
        },
        "required": ["gap_analysis.md", "comparison_matrix.csv"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "proposal_list.md": {"type": "string"},
        },
        "required": ["proposal_list.md"],
    }
    required_capabilities: List[str] = ["llm", "creative_writing"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        gap_path = inputs.inputs.get("gap_analysis.md")
        matrix_path = inputs.inputs.get("comparison_matrix.csv")
        if not gap_path or not matrix_path:
            return self._error("缺少必填输入: gap_analysis.md 和 comparison_matrix.csv")

        gap_path_obj = Path(gap_path)
        matrix_path_obj = Path(matrix_path)
        if not gap_path_obj.exists():
            return self._error(f"缺口分析报告不存在: {gap_path}")
        if not matrix_path_obj.exists():
            return self._error(f"对比矩阵不存在: {matrix_path}")

        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))
        max_proposals = int(inputs.inputs.get("max_proposals", 5))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "protocol"
        output_dir.mkdir(parents=True, exist_ok=True)

        gap_text = gap_path_obj.read_text(encoding="utf-8")
        matrix_df = pd.read_csv(matrix_path_obj)

        try:
            proposals = self._generate_proposals(gap_text, matrix_df, llm_config, max_proposals)
        except Exception as exc:  # pragma: no cover
            return self._error(f"生成 proposal 失败: {exc}")

        proposal_path = output_dir / "proposal_list.md"
        proposal_path.write_text(self._render_proposals(proposals), encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"proposal_list.md": str(proposal_path)},
            logs=f"已生成 {len(proposals)} 个 candidate proposals",
            metadata={"proposal_count": len(proposals)},
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    def _generate_proposals(
        self,
        gap_text: str,
        matrix_df: pd.DataFrame,
        llm_config: Dict[str, Any],
        max_proposals: int,
    ) -> List[Dict[str, Any]]:
        client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
        matrix_text = matrix_df.head(30).to_csv(index=False)

        prompt = (
            "你是一位科研选题专家。请根据以下知识缺口分析报告和对比矩阵，"
            f"生成最多 {max_proposals} 个候选研究 proposal。\n\n"
            "每个 proposal 需包含：\n"
            "- research_question（研究问题，中文）\n"
            "- hypothesis（假设，中文）\n"
            "- analysis_method（拟用分析方法）\n"
            "- expected_finding（预期发现）\n"
            "- novelty_score（创新性 1-10）\n"
            "- feasibility_score（可行性 1-10）\n\n"
            "请按 'novelty_score * feasibility_score' 综合得分从高到低排序，"
            "以 JSON 数组格式输出，不要添加额外说明。\n\n"
            "知识缺口分析报告:\n" + gap_text[:2000] + "\n\n"
            "对比矩阵:\n" + matrix_text + "\n"
        )

        try:
            response = client.generate(prompt)
            proposals = self._parse_proposals(response.content)
            if proposals:
                return proposals[:max_proposals]
        except Exception:  # pragma: no cover
            pass

        # 回退到模板生成
        return self._template_proposals(matrix_df, max_proposals)

    @staticmethod
    def _parse_proposals(text: str) -> List[Dict[str, Any]]:
        """解析 LLM 返回的 JSON proposal 列表。"""
        text = text.strip()
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
        proposals = json.loads(text)
        if isinstance(proposals, dict):
            proposals = proposals.get("proposals", [proposals])
        if not isinstance(proposals, list):
            return []

        # 规范化字段名
        normalized: List[Dict[str, Any]] = []
        for p in proposals:
            if not isinstance(p, dict):
                continue
            normalized.append({
                "research_question": p.get("research_question", p.get("question", "")),
                "hypothesis": p.get("hypothesis", ""),
                "analysis_method": p.get("analysis_method", p.get("method", "")),
                "expected_finding": p.get("expected_finding", p.get("expected", "")),
                "novelty_score": int(p.get("novelty_score", 5)),
                "feasibility_score": int(p.get("feasibility_score", 5)),
            })
        return normalized

    def _template_proposals(
        self, matrix_df: pd.DataFrame, max_proposals: int
    ) -> List[Dict[str, Any]]:
        """当 LLM 不可用时，基于对比矩阵生成简单 proposal。"""
        if matrix_df.empty:
            return [{
                "research_question": "请补充数据以生成具体 proposal",
                "hypothesis": "待定",
                "analysis_method": "待定",
                "expected_finding": "待定",
                "novelty_score": 5,
                "feasibility_score": 5,
            }]

        questions = matrix_df[["question_id", "question_cn", "outcome", "exposure"]].drop_duplicates()
        proposals: List[Dict[str, Any]] = []
        for _, row in questions.head(max_proposals).iterrows():
            proposals.append({
                "research_question": row["question_cn"],
                "hypothesis": f"{row['exposure']} 与 {row['outcome']} 存在关联",
                "analysis_method": "多元回归 / 逻辑回归（根据变量类型选择）",
                "expected_finding": f"{row['exposure']} 对 {row['outcome']} 具有显著影响",
                "novelty_score": 6,
                "feasibility_score": 8,
            })
        return proposals

    @staticmethod
    def _render_proposals(proposals: List[Dict[str, Any]]) -> str:
        lines = ["# Candidate Proposal List", ""]
        for i, p in enumerate(proposals, 1):
            score = p.get("novelty_score", 5) * p.get("feasibility_score", 5)
            lines.extend([
                f"## Proposal {i} （综合得分: {score}）",
                "",
                f"**研究问题**: {p.get('research_question', '')}",
                "",
                f"**假设**: {p.get('hypothesis', '')}",
                "",
                f"**分析方法**: {p.get('analysis_method', '')}",
                "",
                f"**预期发现**: {p.get('expected_finding', '')}",
                "",
                f"**创新性**: {p.get('novelty_score', '')} / 10 | **可行性**: {p.get('feasibility_score', '')} / 10",
                "",
            ])
        return "\n".join(lines)
