"""Agents A10.1-A10.3: 终稿生成 Agent.

生成结构化摘要、候选关键词和题名建议。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory


STOPWORDS: set[str] = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "as", "is", "was", "are", "were", "be", "been", "being", "have", "has",
    "had", "do", "does", "did", "will", "would", "could", "should", "may", "might", "can",
    "this", "that", "these", "those", "it", "its", "they", "them", "their", "we", "our",
    "us", "i", "me", "my", "he", "she", "his", "her", "him", "you", "your",
    "的", "了", "在", "是", "和", "与", "及", "或", "对", "为", "有", "被", "将", "从",
    "到", "中", "上", "下", "以", "并", "而", "但", "也", "就", "都", "要", "会", "能",
    "study", "studies", "analysis", "research", "paper", "article", "review", "method",
    "results", "discussion", "introduction", "conclusion", "abstract",
}


class AbstractAgent(AgentBase):
    """A10.1 摘要提炼 Agent."""

    agent_id = "A10.1"
    name = "摘要提炼 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "sections": {"type": "array", "items": {"type": "string"}},
            "model_results.json": {"type": "string"},
            "llm_config": {"type": "object"},
        },
        "required": ["sections"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {"abstract.md": {"type": "string"}},
        "required": ["abstract.md"],
    }
    required_capabilities: List[str] = ["llm", "summarization"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        sections = inputs.inputs.get("sections", [])
        if not sections:
            return self._error("缺少必填输入: sections")

        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))
        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        manuscript_dir = project_dir / "manuscript"
        manuscript_dir.mkdir(parents=True, exist_ok=True)

        full_text = "\n\n".join(self._read_section(p) for p in sections)

        try:
            abstract = self._generate_abstract(full_text, inputs.inputs.get("model_results.json"), llm_config)
        except Exception as exc:  # pragma: no cover
            return self._error(f"生成摘要失败: {exc}")

        output_path = manuscript_dir / "abstract.md"
        output_path.write_text(abstract, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"abstract.md": str(output_path)},
            logs="已生成结构化摘要",
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(status=AgentStatus.FAILED, outputs={}, logs=message, error=message)

    @staticmethod
    def _read_section(path: str) -> str:
        p = Path(path)
        if p.exists():
            return p.read_text(encoding="utf-8")
        return ""

    def _generate_abstract(
        self, full_text: str, results_path: Optional[str], llm_config: Dict[str, Any]
    ) -> str:
        results_text = ""
        if results_path and Path(results_path).exists():
            results_text = Path(results_path).read_text(encoding="utf-8")[:1500]

        prompt = (
            "你是一位医学/生命科学论文写作专家。请根据以下论文全文和模型结果，"
            "撰写一份结构化摘要（中文），包含：背景、目的、方法、结果、结论。\n\n"
            "要求：\n"
            "1. 字数控制在 250-350 字。\n"
            "2. 结果部分的数字必须与模型结果一致。\n"
            "3. 不要添加额外说明。\n\n"
            "论文内容:\n" + full_text[:3000] + "\n\n"
            "模型结果:\n" + results_text + "\n"
        )

        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            response = client.generate(prompt)
            if response.content.strip():
                return response.content
        except Exception:  # pragma: no cover
            pass

        return self._template_abstract()

    @staticmethod
    def _template_abstract() -> str:
        return (
            "# 摘要\n\n"
            "**背景**: 简述研究领域与现状。\n\n"
            "**目的**: 明确本研究旨在回答的问题。\n\n"
            "**方法**: 描述数据来源、变量与分析模型。\n\n"
            "**结果**: 报告主要效应量、置信区间与 p 值。\n\n"
            "**结论**: 总结核心发现与意义。\n\n"
            "*（配置 LLM 后可生成完整摘要）*\n"
        )


class KeywordsAgent(AgentBase):
    """A10.2 关键词生成 Agent."""

    agent_id = "A10.2"
    name = "关键词生成 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "sections": {"type": "array", "items": {"type": "string"}},
            "top_k": {"type": "integer", "default": 7},
        },
        "required": ["sections"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {"keywords.md": {"type": "string"}},
        "required": ["keywords.md"],
    }
    required_capabilities: List[str] = ["nlp", "term_extraction"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        sections = inputs.inputs.get("sections", [])
        if not sections:
            return self._error("缺少必填输入: sections")

        top_k = int(inputs.inputs.get("top_k", 7))
        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        manuscript_dir = project_dir / "manuscript"
        manuscript_dir.mkdir(parents=True, exist_ok=True)

        full_text = "\n\n".join(self._read_section(p) for p in sections)
        keywords = self._extract_keywords(full_text, top_k)

        output_path = manuscript_dir / "keywords.md"
        output_path.write_text(
            "# 候选关键词\n\n" + "\n".join(f"- {kw}" for kw in keywords) + "\n",
            encoding="utf-8",
        )

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"keywords.md": str(output_path)},
            logs=f"已生成 {len(keywords)} 个候选关键词",
            metadata={"keywords": keywords},
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(status=AgentStatus.FAILED, outputs={}, logs=message, error=message)

    @staticmethod
    def _read_section(path: str) -> str:
        p = Path(path)
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @classmethod
    def _extract_keywords(cls, text: str, top_k: int) -> List[str]:
        # 简单 TF-IDF 风格：统计词频并过滤停用词
        tokens = re.findall(r"[a-zA-Z]{3,}", text.lower())
        tokens += re.findall(r"[\u4e00-\u9fff]{2,}", text)
        filtered = [t for t in tokens if t not in STOPWORDS and len(t) > 2]
        counter = Counter(filtered)
        return [kw for kw, _ in counter.most_common(top_k)]


class TitleAgent(AgentBase):
    """A10.3 题名建议 Agent."""

    agent_id = "A10.3"
    name = "题名建议 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "sections": {"type": "array", "items": {"type": "string"}},
            "llm_config": {"type": "object"},
        },
        "required": ["sections"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {"title.md": {"type": "string"}},
        "required": ["title.md"],
    }
    required_capabilities: List[str] = ["llm", "creative_writing"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        sections = inputs.inputs.get("sections", [])
        if not sections:
            return self._error("缺少必填输入: sections")

        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))
        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        manuscript_dir = project_dir / "manuscript"
        manuscript_dir.mkdir(parents=True, exist_ok=True)

        full_text = "\n\n".join(self._read_section(p) for p in sections)

        try:
            titles = self._generate_titles(full_text, llm_config)
        except Exception as exc:  # pragma: no cover
            return self._error(f"生成题名失败: {exc}")

        output_path = manuscript_dir / "title.md"
        output_path.write_text(titles, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"title.md": str(output_path)},
            logs="已生成题名建议",
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(status=AgentStatus.FAILED, outputs={}, logs=message, error=message)

    @staticmethod
    def _read_section(path: str) -> str:
        p = Path(path)
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def _generate_titles(self, full_text: str, llm_config: Dict[str, Any]) -> str:
        prompt = (
            "你是一位医学/生命科学论文写作专家。请根据以下论文内容，"
            "生成 3 种风格的英文题名建议，并分别说明风格：\n"
            "1. 陈述型（Declarative）：直接陈述主要发现\n"
            "2. 描述型（Descriptive）：客观描述研究设计\n"
            "3. 问句型（Interrogative）：以问题引发思考\n\n"
            "要求：题名应包含主要自变量、因变量和研究对象。\n\n"
            "论文内容:\n" + full_text[:2000] + "\n\n"
            "请直接输出 Markdown 列表。"
        )

        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            response = client.generate(prompt)
            if response.content.strip():
                return response.content
        except Exception:  # pragma: no cover
            pass

        return self._template_titles()

    @staticmethod
    def _template_titles() -> str:
        return (
            "# 题名建议\n\n"
            "1. **陈述型**: X is associated with Y in Z population\n"
            "2. **描述型**: A cross-sectional study of X and Y in Z\n"
            "3. **问句型**: Does X influence Y? A study in Z\n\n"
            "*（配置 LLM 后可生成更贴合内容的题名）*\n"
        )
