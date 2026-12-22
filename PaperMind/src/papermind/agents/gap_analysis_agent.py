"""Agent A3.1: 知识缺口发现 Agent.

基于数据画像和文献计量结果，结合 RAG 检索，发现潜在研究缺口，
生成 ``gap_analysis.md`` 与 ``comparison_matrix.csv``。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory


class GapAnalysisAgent(AgentBase):
    """A3.1 知识缺口发现 Agent.

    输入:
        - data_profile.json: str 数据画像路径
        - bibliometric_report.md: str 文献计量报告路径（可选）
        - literature_corpus.jsonl: str 文献语料路径（可选，用于检索）
        - rag_knowledge_base: str RAG 知识库目录路径（可选）
        - llm_config: dict LLM 配置（可选，默认 mock）
    输出:
        - gap_analysis.md: 知识缺口分析报告
        - comparison_matrix.csv: 对比矩阵
    """

    agent_id = "A3.1"
    name = "知识缺口发现 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "data_profile.json": {"type": "string"},
            "bibliometric_report.md": {"type": "string"},
            "literature_corpus.jsonl": {"type": "string"},
            "rag_knowledge_base": {"type": "string"},
            "llm_config": {"type": "object"},
        },
        "required": ["data_profile.json"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "gap_analysis.md": {"type": "string"},
            "comparison_matrix.csv": {"type": "string"},
        },
        "required": ["gap_analysis.md", "comparison_matrix.csv"],
    }
    required_capabilities: List[str] = ["llm", "retrieval", "reasoning"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        profile_path = inputs.inputs.get("data_profile.json")
        if not profile_path:
            return self._error("缺少必填输入: data_profile.json")

        profile_path_obj = Path(profile_path)
        if not profile_path_obj.exists():
            return self._error(f"数据画像文件不存在: {profile_path}")

        biblio_path = inputs.inputs.get("bibliometric_report.md")
        corpus_path = inputs.inputs.get("literature_corpus.jsonl")
        rag_base = inputs.inputs.get("rag_knowledge_base")
        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "protocol"
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            profile = json.loads(profile_path_obj.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover
            return self._error(f"读取数据画像失败: {exc}")

        # 构建候选研究问题
        candidates = self._generate_candidates(profile)

        # 检索相关文献
        literature: List[Dict[str, Any]] = []
        if corpus_path and Path(corpus_path).exists():
            literature = self._read_corpus(Path(corpus_path))

        # 构建对比矩阵
        matrix = self._build_comparison_matrix(candidates, literature, rag_base)
        matrix_path = output_dir / "comparison_matrix.csv"
        matrix.to_csv(matrix_path, index=False, encoding="utf-8")

        # 生成缺口分析
        biblio_text = ""
        if biblio_path and Path(biblio_path).exists():
            biblio_text = Path(biblio_path).read_text(encoding="utf-8")

        gap_report = self._generate_gap_report(
            candidates, matrix, profile, biblio_text, llm_config
        )
        gap_path = output_dir / "gap_analysis.md"
        gap_path.write_text(gap_report, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={
                "gap_analysis.md": str(gap_path),
                "comparison_matrix.csv": str(matrix_path),
            },
            logs=f"已识别 {len(candidates)} 个候选研究问题",
            metadata={
                "candidate_count": len(candidates),
                "matrix_rows": len(matrix),
            },
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @staticmethod
    def _read_corpus(path: Path) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                records.append(json.loads(line))
        return records

    def _generate_candidates(self, profile: Dict[str, Any]) -> List[Dict[str, Any]]:
        """基于数据变量生成候选研究问题。"""
        variables = profile.get("variables", [])
        continuous = [v["name"] for v in variables if v.get("type_inferred") in ("continuous", "discrete")]
        categorical = [v["name"] for v in variables if v.get("type_inferred") in ("categorical", "binary")]

        candidates: List[Dict[str, Any]] = []

        # 简单规则：连续变量作为结局，其他作为暴露/协变量
        if len(continuous) >= 1:
            outcome = continuous[0]
            for exposure in continuous[1:3] + categorical[:2]:
                candidates.append({
                    "question_id": f"Q{len(candidates) + 1}",
                    "question": f"What is the association between {exposure} and {outcome}?",
                    "question_cn": f"{exposure} 与 {outcome} 之间是否存在关联？",
                    "outcome": outcome,
                    "exposure": exposure,
                    "covariates": [v for v in continuous + categorical if v not in (outcome, exposure)][:3],
                    "type": "association",
                })

        # 二分类结局的预测问题
        binary_vars = [v["name"] for v in variables if v.get("type_inferred") == "binary"]
        if binary_vars and continuous:
            outcome = binary_vars[0]
            for predictor in continuous[:2]:
                candidates.append({
                    "question_id": f"Q{len(candidates) + 1}",
                    "question": f"Can {predictor} predict {outcome}?",
                    "question_cn": f"能否用 {predictor} 预测 {outcome}？",
                    "outcome": outcome,
                    "exposure": predictor,
                    "covariates": [v for v in continuous + categorical if v not in (outcome, predictor)][:3],
                    "type": "prediction",
                })

        return candidates[:6]

    def _build_comparison_matrix(
        self,
        candidates: List[Dict[str, Any]],
        literature: List[Dict[str, Any]],
        rag_base: Optional[str],
    ) -> pd.DataFrame:
        """对每个候选问题，检索已有研究并构建对比矩阵。"""
        rows: List[Dict[str, Any]] = []

        for candidate in candidates:
            query = candidate["question"]
            related = self._retrieve_literature(query, literature, rag_base, top_k=5)

            if related:
                for rank, paper in enumerate(related, 1):
                    rows.append({
                        "question_id": candidate["question_id"],
                        "question_cn": candidate["question_cn"],
                        "outcome": candidate["outcome"],
                        "exposure": candidate["exposure"],
                        "covariates": "; ".join(candidate.get("covariates", [])),
                        "paper_rank": rank,
                        "paper_title": paper.get("title", "")[:200],
                        "paper_year": paper.get("year"),
                        "paper_journal": paper.get("journal", ""),
                        "paper_keywords": "; ".join(paper.get("keywords", [])[:5]),
                        "relevance_score": paper.get("_score", 0),
                        "gap_note": "待评估",
                    })
            else:
                rows.append({
                    "question_id": candidate["question_id"],
                    "question_cn": candidate["question_cn"],
                    "outcome": candidate["outcome"],
                    "exposure": candidate["exposure"],
                    "covariates": "; ".join(candidate.get("covariates", [])),
                    "paper_rank": 0,
                    "paper_title": "未检索到相关文献",
                    "paper_year": None,
                    "paper_journal": "",
                    "paper_keywords": "",
                    "relevance_score": 0,
                    "gap_note": "文献支撑不足，可能为新缺口",
                })

        return pd.DataFrame(rows)

    def _retrieve_literature(
        self,
        query: str,
        literature: List[Dict[str, Any]],
        rag_base: Optional[str],
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """检索与查询最相关的文献。"""
        # 优先使用 RAG 向量库
        if rag_base and Path(rag_base).exists():
            try:
                from ..agents.rag_builder_agent import SimpleVectorStore

                store = SimpleVectorStore.load(Path(rag_base))
                results = store.search(query, top_k=top_k)
                uids = {r["metadata"]["source_uid"] for r in results}
                papers = [p for p in literature if p.get("uid") in uids]
                for paper, result in zip(papers, results):
                    paper["_score"] = result["score"]
                return papers
            except Exception:  # pragma: no cover
                pass

        # 回退到关键词匹配
        query_terms = set(re.findall(r"\w+", query.lower()))
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for paper in literature:
            text = " ".join([
                paper.get("title", ""),
                paper.get("abstract", ""),
                " ".join(paper.get("keywords", [])),
            ]).lower()
            score = sum(1 for term in query_terms if term in text)
            if score > 0:
                paper_copy = dict(paper)
                paper_copy["_score"] = score
                scored.append((score, paper_copy))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [paper for _, paper in scored[:top_k]]

    def _generate_gap_report(
        self,
        candidates: List[Dict[str, Any]],
        matrix: pd.DataFrame,
        profile: Dict[str, Any],
        biblio_text: str,
        llm_config: Dict[str, Any],
    ) -> str:
        """生成知识缺口分析报告。"""
        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            prompt = self._build_gap_prompt(candidates, matrix, profile, biblio_text)
            response = client.generate(prompt)
            return response.content
        except Exception:  # pragma: no cover
            return self._template_gap_report(candidates, matrix, profile)

    @staticmethod
    def _build_gap_prompt(
        candidates: List[Dict[str, Any]],
        matrix: pd.DataFrame,
        profile: Dict[str, Any],
        biblio_text: str,
    ) -> str:
        matrix_text = matrix.to_csv(index=False)
        return (
            "你是一位科研方法论专家。请根据以下数据画像、候选研究问题和文献对比矩阵，"
            "撰写一份中文知识缺口分析报告（Markdown 格式）。\n\n"
            "数据画像摘要:\n"
            f"- 行数: {profile.get('dataset_info', {}).get('n_rows', 'N/A')}\n"
            f"- 列数: {profile.get('dataset_info', {}).get('n_cols', 'N/A')}\n"
            f"- 变量: {[v.get('name') for v in profile.get('variables', [])]}\n\n"
            "候选研究问题:\n" + json.dumps(candidates, ensure_ascii=False, indent=2) + "\n\n"
            "文献计量摘要:\n" + biblio_text[:1000] + "\n\n"
            "对比矩阵:\n" + matrix_text + "\n\n"
            "报告应包括：1) 数据可回答的研究问题；2) 已有研究覆盖情况；"
            "3) 明显知识缺口；4) 推荐优先探索的 1-3 个问题及理由。"
        )

    @staticmethod
    def _template_gap_report(
        candidates: List[Dict[str, Any]],
        matrix: pd.DataFrame,
        profile: Dict[str, Any],
    ) -> str:
        lines = [
            "# 知识缺口分析报告",
            "",
            "## 数据集概述",
            f"- 样本量: {profile.get('dataset_info', {}).get('n_rows', 'N/A')}",
            f"- 变量数: {profile.get('dataset_info', {}).get('n_cols', 'N/A')}",
            "",
            "## 候选研究问题",
        ]
        for c in candidates:
            lines.append(f"- **{c['question_id']}**: {c['question_cn']}")
            lines.append(f"  - 结局变量: {c['outcome']}")
            lines.append(f"  - 暴露变量: {c['exposure']}")
            lines.append(f"  - 协变量: {', '.join(c.get('covariates', []))}")

        lines.extend(["", "## 文献覆盖情况"])
        for qid, group in matrix.groupby("question_id"):
            n_papers = (group["paper_rank"] > 0).sum()
            lines.append(f"- {qid}: 检索到 {n_papers} 篇相关文献")

        lines.extend(["", "## 推荐优先探索的问题"])
        # 推荐检索文献较少的主题作为潜在缺口
        coverage = matrix.groupby("question_id").apply(lambda g: (g["paper_rank"] > 0).sum())
        sorted_qids = coverage.sort_values().index.tolist()
        for i, qid in enumerate(sorted_qids[:3], 1):
            question = matrix[matrix["question_id"] == qid]["question_cn"].iloc[0]
            lines.append(f"{i}. {qid}: {question}（相关文献较少，可能为新缺口）")

        lines.append("")
        lines.append("*本报告由模板生成；配置 LLM 后可获得更深入的推理分析。*")
        return "\n".join(lines)
