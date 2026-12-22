"""Agent A2.2: 文献计量分析 Agent.

基于 ``literature_corpus.jsonl`` 生成关键词共现矩阵、主题聚类、
时序趋势与核心作者/期刊识别，输出 ``bibliometric_report.md`` 等。
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx
import numpy as np
import pandas as pd

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase


DEFAULT_STOPWORDS: set[str] = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "as", "is", "was", "are", "were", "be", "been", "being", "have", "has",
    "had", "do", "does", "did", "will", "would", "could", "should", "may", "might", "can",
    "this", "that", "these", "those", "it", "its", "they", "them", "their", "we", "our",
    "us", "i", "me", "my", "he", "she", "his", "her", "him", "you", "your",
    "study", "studies", "analysis", "analyses", "research", "paper", "article", "review",
}


def clean_keyword(kw: str) -> str:
    """清洗单个关键词。"""
    kw = kw.strip().lower()
    kw = re.sub(r"\s+", " ", kw)
    kw = kw.strip(";:.?!")
    if len(kw) < 2 or kw in DEFAULT_STOPWORDS:
        return ""
    return kw


def clean_keywords(keywords: List[str]) -> List[str]:
    """清洗关键词列表，去重并保留顺序。"""
    seen: set[str] = set()
    result: List[str] = []
    for kw in keywords:
        cleaned = clean_keyword(kw)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


class BibliometricAgent(AgentBase):
    """A2.2 文献计量分析 Agent.

    输入:
        - literature_corpus.jsonl: str 文献语料路径
    输出:
        - bibliometric_report.md: 计量分析报告
        - topic_clusters.csv: 主题聚类结果
        - cooccurrence_matrix.csv: 关键词共现矩阵
    """

    agent_id = "A2.2"
    name = "文献计量分析 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "literature_corpus.jsonl": {
                "type": "string",
                "description": "文献语料 JSONL 文件路径",
            },
        },
        "required": ["literature_corpus.jsonl"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "bibliometric_report.md": {"type": "string"},
            "topic_clusters.csv": {"type": "string"},
            "cooccurrence_matrix.csv": {"type": "string"},
        },
        "required": ["bibliometric_report.md", "topic_clusters.csv", "cooccurrence_matrix.csv"],
    }
    required_capabilities: List[str] = ["network_analysis", "clustering", "visualization"]

    # 配置参数
    TOP_N: int = 10
    MIN_CLUSTER_SIZE: int = 2
    MIN_EDGE_WEIGHT: int = 1

    def execute(self, inputs: AgentInput) -> AgentResult:
        corpus_path = inputs.inputs.get("literature_corpus.jsonl")
        if not corpus_path:
            return self._error("缺少必填输入: literature_corpus.jsonl")

        corpus_path_obj = Path(corpus_path)
        if not corpus_path_obj.exists():
            return self._error(f"文献语料文件不存在: {corpus_path}")

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "literature"
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            records = self._read_corpus(corpus_path_obj)
        except Exception as exc:  # pragma: no cover
            return self._error(f"读取文献语料失败: {exc}")

        if not records:
            return self._error("文献语料为空")

        cooc_df = self._build_cooccurrence(records)
        topic_df = self._build_topics(cooc_df, records)
        report = self._build_report(records, cooc_df, topic_df)

        cooc_path = output_dir / "cooccurrence_matrix.csv"
        topic_path = output_dir / "topic_clusters.csv"
        report_path = output_dir / "bibliometric_report.md"

        cooc_df.to_csv(cooc_path, index=False, encoding="utf-8")
        topic_df.to_csv(topic_path, index=False, encoding="utf-8")
        report_path.write_text(report, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={
                "bibliometric_report.md": str(report_path),
                "topic_clusters.csv": str(topic_path),
                "cooccurrence_matrix.csv": str(cooc_path),
            },
            logs=f"已分析 {len(records)} 条文献，识别 {topic_df['cluster_id'].nunique()} 个主题簇",
            metadata={
                "record_count": len(records),
                "cluster_count": int(topic_df["cluster_id"].nunique()),
                "keyword_count": len(cooc_df) if not cooc_df.empty else 0,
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

    def _build_cooccurrence(self, records: List[Dict[str, Any]]) -> pd.DataFrame:
        """构建关键词共现矩阵。"""
        counter: Counter[Tuple[str, str]] = Counter()
        keyword_doc_freq: Counter[str] = Counter()

        for record in records:
            kws = clean_keywords(record.get("keywords", []))
            if not kws:
                continue
            for kw in kws:
                keyword_doc_freq[kw] += 1
            for i, kw1 in enumerate(kws):
                for kw2 in kws[i + 1 :]:
                    pair = tuple(sorted((kw1, kw2)))
                    counter[pair] += 1

        rows: List[Dict[str, Any]] = []
        for (kw1, kw2), weight in counter.items():
            if weight >= self.MIN_EDGE_WEIGHT:
                rows.append({
                    "keyword_1": kw1,
                    "keyword_2": kw2,
                    "cooccurrence": weight,
                    "keyword_1_freq": keyword_doc_freq[kw1],
                    "keyword_2_freq": keyword_doc_freq[kw2],
                })

        df = pd.DataFrame(rows)
        if df.empty:
            return df
        return df.sort_values("cooccurrence", ascending=False).reset_index(drop=True)

    def _build_topics(self, cooc_df: pd.DataFrame, records: List[Dict[str, Any]]) -> pd.DataFrame:
        """基于共现网络进行 Louvain 社区检测，生成主题簇。"""
        if cooc_df.empty:
            return pd.DataFrame(columns=["cluster_id", "topic_label", "keyword", "degree", "doc_count"])

        G = nx.Graph()
        for _, row in cooc_df.iterrows():
            G.add_edge(row["keyword_1"], row["keyword_2"], weight=row["cooccurrence"])

        # 移除孤立点
        G.remove_nodes_from(list(nx.isolates(G)))
        if G.number_of_nodes() == 0:
            return pd.DataFrame(columns=["cluster_id", "topic_label", "keyword", "degree", "doc_count"])

        communities = nx.community.louvain_communities(G, seed=42, weight="weight")
        # 按社区大小排序
        communities = sorted(communities, key=len, reverse=True)

        # 统计每个关键词出现在多少篇文献中
        keyword_doc_count: Counter[str] = Counter()
        for record in records:
            for kw in clean_keywords(record.get("keywords", [])):
                keyword_doc_count[kw] += 1

        rows: List[Dict[str, Any]] = []
        for cluster_id, community in enumerate(communities):
            if len(community) < self.MIN_CLUSTER_SIZE:
                continue
            label = self._label_cluster(community, G)
            for kw in sorted(community):
                rows.append({
                    "cluster_id": cluster_id,
                    "topic_label": label,
                    "keyword": kw,
                    "degree": int(G.degree(kw, weight="weight")),
                    "doc_count": keyword_doc_count.get(kw, 0),
                })

        return pd.DataFrame(rows)

    @staticmethod
    def _label_cluster(community: set[str], G: nx.Graph) -> str:
        """用簇内度中心性最高的前 3 个关键词作为主题标签。"""
        ranked = sorted(
            community,
            key=lambda n: G.degree(n, weight="weight"),
            reverse=True,
        )
        return "; ".join(ranked[:3])

    def _build_report(
        self,
        records: List[Dict[str, Any]],
        cooc_df: pd.DataFrame,
        topic_df: pd.DataFrame,
    ) -> str:
        """生成 Markdown 计量报告。"""
        years = [r.get("year") for r in records if r.get("year")]
        year_range = f"{min(years)}-{max(years)}" if years else "N/A"
        total_cited = sum(
            r.get("cited_references_count") or 0
            for r in records
            if r.get("cited_references_count") is not None
        )

        # 时序分析
        year_counter = Counter(years)
        year_trend = sorted(year_counter.items())

        # 核心作者
        author_counter: Counter[str] = Counter()
        for record in records:
            for author in record.get("authors", []):
                author_counter[author.strip()] += 1
        top_authors = author_counter.most_common(self.TOP_N)

        # 核心期刊
        journal_counter: Counter[str] = Counter()
        for record in records:
            journal = record.get("journal", "").strip()
            if journal:
                journal_counter[journal] += 1
        top_journals = journal_counter.most_common(self.TOP_N)

        # 高被引文献
        cited_records = [
            (r.get("title", "Untitled"), r.get("cited_references_count") or 0)
            for r in records
            if r.get("cited_references_count") is not None
        ]
        top_cited = sorted(cited_records, key=lambda x: x[1], reverse=True)[: self.TOP_N]

        lines: List[str] = [
            "# 文献计量分析报告",
            "",
            "## 概览",
            "",
            f"- 文献总数: {len(records)}",
            f"- 年份范围: {year_range}",
            f"- 总被引次数: {total_cited}",
            f"- 主题簇数量: {topic_df['cluster_id'].nunique() if not topic_df.empty else 0}",
            "",
            "## 时序趋势",
            "",
            "| 年份 | 发文量 |",
            "|------|--------|",
        ]
        for year, count in year_trend:
            lines.append(f"| {year} | {count} |")

        lines.extend([
            "",
            "## 主题聚类",
            "",
            "| 簇ID | 主题标签 | 关键词数 |",
            "|------|----------|----------|",
        ])
        if not topic_df.empty:
            for cluster_id, group in topic_df.groupby("cluster_id"):
                label = group["topic_label"].iloc[0]
                lines.append(f"| {cluster_id} | {label} | {len(group)} |")
        else:
            lines.append("| - | - | - |")

        lines.extend([
            "",
            "## 核心作者（发文量 TOP）",
            "",
            "| 排名 | 作者 | 发文量 |",
            "|------|------|--------|",
        ])
        for i, (author, count) in enumerate(top_authors, 1):
            lines.append(f"| {i} | {author} | {count} |")

        lines.extend([
            "",
            "## 核心期刊（发文量 TOP）",
            "",
            "| 排名 | 期刊 | 发文量 |",
            "|------|------|--------|",
        ])
        for i, (journal, count) in enumerate(top_journals, 1):
            lines.append(f"| {i} | {journal} | {count} |")

        lines.extend([
            "",
            "## 高被引文献",
            "",
            "| 排名 | 题名 | 被引次数 |",
            "|------|------|----------|",
        ])
        for i, (title, count) in enumerate(top_cited, 1):
            display_title = title if len(title) <= 80 else title[:77] + "..."
            lines.append(f"| {i} | {display_title} | {count} |")

        lines.extend([
            "",
            "## 关键词共现（TOP）",
            "",
            "| 关键词1 | 关键词2 | 共现次数 |",
            "|---------|---------|----------|",
        ])
        if not cooc_df.empty:
            for _, row in cooc_df.head(self.TOP_N).iterrows():
                lines.append(
                    f"| {row['keyword_1']} | {row['keyword_2']} | {row['cooccurrence']} |"
                )
        else:
            lines.append("| - | - | - |")

        lines.extend([
            "",
            "## 方法说明",
            "",
            "- 关键词清洗：小写、去除停用词、合并空白。",
            "- 共现矩阵：同一篇文献内关键词两两组合的频次。",
            "- 主题聚类：基于关键词共现网络，使用 Louvain 社区检测算法。",
            "- 核心识别：按发文量/被引频次排序取 TOP N。",
            "",
        ])

        return "\n".join(lines)
