"""Unit tests for A2.3 RAGBuilderAgent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from papermind.agents.rag_builder_agent import (
    DocumentChunker,
    RAGBuilderAgent,
    SimpleVectorStore,
)
from papermind.core.agent_input import AgentInput, AgentStatus


@pytest.fixture
def sample_corpus(tmp_path: Path) -> Path:
    path = tmp_path / "literature_corpus.jsonl"
    records = [
        {
            "uid": "WOS:0001",
            "title": "Machine learning in healthcare",
            "abstract": "This paper studies machine learning applications in healthcare.",
            "authors": ["Smith, J"],
            "year": 2023,
            "keywords": ["machine learning", "healthcare"],
            "cited_references_count": 45,
            "doi": "10.1/ml",
            "journal": "Journal of AI",
            "wos_categories": ["Computer Science"],
            "source_file": "test",
        },
        {
            "uid": "WOS:0002",
            "title": "Deep learning for medical images",
            "abstract": "Deep learning improves medical image classification.",
            "authors": ["Zhang, Y"],
            "year": 2022,
            "keywords": ["deep learning", "medical images"],
            "cited_references_count": 80,
            "doi": "10.1/dl",
            "journal": "Nature",
            "wos_categories": ["Computer Science"],
            "source_file": "test",
        },
    ]
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


class TestDocumentChunker:
    def test_single_chunk(self) -> None:
        chunker = DocumentChunker(chunk_size=1000, chunk_overlap=200)
        record = {
            "uid": "WOS:0001",
            "title": "Title",
            "abstract": "Short abstract.",
            "keywords": ["kw1", "kw2"],
            "year": 2023,
            "journal": "J",
            "wos_categories": ["CS"],
            "source_file": "test",
        }
        chunks = chunker.chunk_record(record)
        assert len(chunks) == 1
        assert chunks[0].chunk_id == "WOS:0001:0"
        assert "Title" in chunks[0].text
        assert "kw1" in chunks[0].text

    def test_long_abstract_split(self) -> None:
        chunker = DocumentChunker(chunk_size=200, chunk_overlap=50)
        record = {
            "uid": "WOS:0001",
            "title": "T",
            "abstract": "This is sentence one. This is sentence two. This is sentence three.",
            "keywords": ["kw"],
            "year": 2023,
            "journal": "J",
            "wos_categories": ["CS"],
            "source_file": "test",
        }
        chunks = chunker.chunk_record(record)
        assert len(chunks) >= 1


class TestSimpleVectorStore:
    def test_add_and_search(self) -> None:
        store = SimpleVectorStore()
        chunks = [
            DocumentChunker(chunk_size=1000).chunk_record(
                {
                    "uid": "WOS:0001",
                    "title": "Machine learning in healthcare",
                    "abstract": "ML applications in healthcare.",
                    "keywords": ["ml", "healthcare"],
                    "year": 2023,
                    "journal": "J AI",
                    "wos_categories": ["CS"],
                    "source_file": "test",
                }
            )[0],
            DocumentChunker(chunk_size=1000).chunk_record(
                {
                    "uid": "WOS:0002",
                    "title": "Deep learning for images",
                    "abstract": "DL for image analysis.",
                    "keywords": ["dl", "images"],
                    "year": 2022,
                    "journal": "Nature",
                    "wos_categories": ["CS"],
                    "source_file": "test",
                }
            )[0],
        ]
        store.add_documents(chunks)
        results = store.search("healthcare machine learning", top_k=2)
        assert len(results) > 0
        assert results[0]["chunk_id"] == "WOS:0001:0"

    def test_year_filter(self) -> None:
        store = SimpleVectorStore()
        chunks = [
            DocumentChunker(chunk_size=1000).chunk_record(
                {
                    "uid": "WOS:2023",
                    "title": "A",
                    "abstract": "Text one.",
                    "keywords": ["a"],
                    "year": 2023,
                    "journal": "J",
                    "wos_categories": ["CS"],
                    "source_file": "test",
                }
            )[0],
            DocumentChunker(chunk_size=1000).chunk_record(
                {
                    "uid": "WOS:2022",
                    "title": "B",
                    "abstract": "Text two.",
                    "keywords": ["b"],
                    "year": 2022,
                    "journal": "J",
                    "wos_categories": ["CS"],
                    "source_file": "test",
                }
            )[0],
        ]
        store.add_documents(chunks)
        results = store.search("text", top_k=10, filters={"year": ">2022"})
        assert len(results) == 1
        assert results[0]["metadata"]["source_uid"] == "WOS:2023"

    def test_save_and_load(self, tmp_path: Path) -> None:
        store = SimpleVectorStore()
        chunks = [
            DocumentChunker(chunk_size=1000).chunk_record(
                {
                    "uid": "WOS:0001",
                    "title": "A",
                    "abstract": "Text.",
                    "keywords": ["a"],
                    "year": 2023,
                    "journal": "J",
                    "wos_categories": ["CS"],
                    "source_file": "test",
                }
            )[0]
        ]
        store.add_documents(chunks)
        store.save(tmp_path)

        loaded = SimpleVectorStore.load(tmp_path)
        assert len(loaded.chunks) == 1
        results = loaded.search("text", top_k=1)
        assert len(results) == 1


class TestRAGBuilderAgent:
    def test_success(self, sample_corpus: Path, tmp_path: Path) -> None:
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        agent = RAGBuilderAgent()
        inputs = AgentInput(
            task_id="t1",
            agent_id="A2.3",
            inputs={"literature_corpus.jsonl": str(sample_corpus)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "rag_knowledge_base" in result.outputs
        kb_dir = Path(result.outputs["rag_knowledge_base"])
        assert kb_dir.exists()
        assert (kb_dir / "summary.json").exists()
        summary = json.loads((kb_dir / "summary.json").read_text(encoding="utf-8"))
        assert summary["chunk_count"] == 2

    def test_missing_input(self, tmp_path: Path) -> None:
        agent = RAGBuilderAgent()
        inputs = AgentInput(
            task_id="t2",
            agent_id="A2.3",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED

    def test_empty_corpus(self, tmp_path: Path) -> None:
        empty_path = tmp_path / "empty.jsonl"
        empty_path.write_text("", encoding="utf-8")
        agent = RAGBuilderAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A2.3",
            inputs={"literature_corpus.jsonl": str(empty_path)},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED
