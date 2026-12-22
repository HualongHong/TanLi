"""Agent A2.3: RAG 知识库构建 Agent.

基于 ``literature_corpus.jsonl`` 构建可检索的向量知识库。
优先使用 Chroma + sentence-transformers；若依赖缺失，
回退到基于 TF-IDF 的轻量索引。
"""

from __future__ import annotations

import json
import pickle
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase


@dataclass
class DocumentChunk:
    """RAG 文档块。"""

    chunk_id: str
    text: str
    source_uid: str
    title: str
    abstract: str
    keywords: List[str]
    year: Optional[int]
    journal: str
    wos_categories: List[str]
    source_file: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class DocumentChunker:
    """将文献切分为文档块。"""

    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def chunk_record(self, record: Dict[str, Any]) -> List[DocumentChunk]:
        """对单条文献记录进行切分。"""
        uid = record.get("uid", "")
        title = record.get("title", "")
        abstract = record.get("abstract", "")
        keywords = record.get("keywords", [])
        year = record.get("year")
        journal = record.get("journal", "")
        wos_categories = record.get("wos_categories", [])
        source_file = record.get("source_file", "")

        base_text = self._compose_text(title, "", keywords)
        base_len = len(base_text)
        remaining = max(self.chunk_size - base_len, 200)

        if not abstract or len(abstract) <= remaining:
            # 摘要可直接放入一个块
            text = self._compose_text(title, abstract, keywords)
            return [
                DocumentChunk(
                    chunk_id=f"{uid}:0",
                    text=text,
                    source_uid=uid,
                    title=title,
                    abstract=abstract,
                    keywords=keywords,
                    year=year,
                    journal=journal,
                    wos_categories=wos_categories,
                    source_file=source_file,
                )
            ]

        # 超长摘要分段
        chunks: List[DocumentChunk] = []
        abstract_parts = self._split_text(abstract, remaining)
        for i, part in enumerate(abstract_parts):
            text = self._compose_text(title, part, keywords)
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{uid}:{i}",
                    text=text,
                    source_uid=uid,
                    title=title,
                    abstract=part,
                    keywords=keywords,
                    year=year,
                    journal=journal,
                    wos_categories=wos_categories,
                    source_file=source_file,
                )
            )
        return chunks

    @staticmethod
    def _compose_text(title: str, abstract: str, keywords: List[str]) -> str:
        parts = []
        if title:
            parts.append(f"Title: {title}")
        if abstract:
            parts.append(f"Abstract: {abstract}")
        if keywords:
            parts.append(f"Keywords: {'; '.join(keywords)}")
        return "\n".join(parts)

    def _split_text(self, text: str, max_len: int) -> List[str]:
        """按句子切分并控制每段长度。"""
        sentences = re.split(r"(?<=[.!?])\s+", text)
        parts: List[str] = []
        current = ""
        for sentence in sentences:
            if len(current) + len(sentence) + 1 <= max_len:
                current = (current + " " + sentence).strip()
            else:
                if current:
                    parts.append(current)
                current = sentence
        if current:
            parts.append(current)
        return parts if parts else [text]


class BaseVectorStore:
    """向量存储抽象基类。"""

    def add_documents(self, chunks: List[DocumentChunk]) -> None:
        raise NotImplementedError

    def search(
        self, query: str, top_k: int = 10, filters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def save(self, directory: Path) -> None:
        raise NotImplementedError

    @staticmethod
    def load(directory: Path) -> "BaseVectorStore":
        raise NotImplementedError


class SimpleVectorStore(BaseVectorStore):
    """基于 sklearn TF-IDF 的轻量向量索引。"""

    METADATA_FILE = "metadata.json"
    VECTORS_FILE = "vectors.npz"
    MODEL_FILE = "tfidf_model.pkl"

    def __init__(self) -> None:
        self.chunks: List[DocumentChunk] = []
        self.vectors: Optional[np.ndarray] = None
        self.model: Any = None

    def add_documents(self, chunks: List[DocumentChunk]) -> None:
        from sklearn.feature_extraction.text import TfidfVectorizer

        self.chunks = chunks
        texts = [chunk.text for chunk in chunks]
        self.model = TfidfVectorizer(stop_words="english", max_features=5000)
        self.vectors = self.model.fit_transform(texts).astype(np.float32)

    def search(
        self, query: str, top_k: int = 10, filters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        if self.vectors is None or self.model is None or not self.chunks:
            return []

        candidates = self.chunks
        if filters:
            candidates = self._apply_filters(candidates, filters)

        if not candidates:
            return []

        query_vec = self.model.transform([query]).astype(np.float32)
        candidate_indices = [i for i, chunk in enumerate(self.chunks) if chunk in candidates]
        candidate_vectors = self.vectors[candidate_indices]

        scores = (candidate_vectors @ query_vec.T).toarray().flatten()
        ranked = sorted(zip(candidate_indices, scores), key=lambda x: x[1], reverse=True)

        results: List[Dict[str, Any]] = []
        for idx, score in ranked[:top_k]:
            if score <= 0:
                continue
            chunk = self.chunks[idx]
            results.append({
                "chunk_id": chunk.chunk_id,
                "score": float(score),
                "text": chunk.text,
                "metadata": {
                    "source_uid": chunk.source_uid,
                    "title": chunk.title,
                    "year": chunk.year,
                    "journal": chunk.journal,
                    "keywords": chunk.keywords,
                },
            })
        return results

    @staticmethod
    def _apply_filters(
        chunks: List[DocumentChunk], filters: Dict[str, Any]
    ) -> List[DocumentChunk]:
        result = chunks
        if "year" in filters:
            op_value = filters["year"]
            if isinstance(op_value, str):
                # 支持 ">2020" 形式
                match = re.match(r"^(>=|<=|>|<|=)?(\d{4})$", op_value.strip())
                if match:
                    op, val = match.groups()
                    val = int(val)
                    op_map = {
                        ">=": lambda y: y is not None and y >= val,
                        "<=": lambda y: y is not None and y <= val,
                        ">": lambda y: y is not None and y > val,
                        "<": lambda y: y is not None and y < val,
                        "=": lambda y: y is not None and y == val,
                        None: lambda y: y is not None and y == val,
                    }
                    result = [c for c in result if op_map.get(op, op_map[None])(c.year)]
            elif isinstance(op_value, int):
                result = [c for c in result if c.year == op_value]
        if "journal" in filters:
            result = [c for c in result if filters["journal"].lower() in c.journal.lower()]
        if "keyword" in filters:
            kw = filters["keyword"].lower()
            result = [c for c in result if any(kw in k.lower() for k in c.keywords)]
        return result

    def save(self, directory: Path) -> None:
        from scipy import sparse

        directory.mkdir(parents=True, exist_ok=True)
        metadata = {
            "chunks": [chunk.to_dict() for chunk in self.chunks],
            "model_type": "tfidf",
            "created_at": int(time.time()),
        }
        (directory / self.METADATA_FILE).write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if self.vectors is not None:
            sparse.save_npz(directory / self.VECTORS_FILE, self.vectors)
        if self.model is not None:
            with (directory / self.MODEL_FILE).open("wb") as f:
                pickle.dump(self.model, f)

    @staticmethod
    def load(directory: Path) -> "SimpleVectorStore":
        from scipy import sparse

        store = SimpleVectorStore()
        metadata_path = directory / SimpleVectorStore.METADATA_FILE
        if metadata_path.exists():
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            store.chunks = [DocumentChunk(**chunk) for chunk in metadata["chunks"]]
        vectors_path = directory / SimpleVectorStore.VECTORS_FILE
        if vectors_path.exists():
            store.vectors = sparse.load_npz(vectors_path)
        model_path = directory / SimpleVectorStore.MODEL_FILE
        if model_path.exists():
            with model_path.open("rb") as f:
                store.model = pickle.load(f)
        return store


class ChromaVectorStore(BaseVectorStore):
    """基于 Chroma + sentence-transformers 的向量存储。"""

    def __init__(self, persist_directory: Path, model_name: str = "BAAI/bge-m3") -> None:
        self.persist_directory = persist_directory
        self.model_name = model_name
        self.collection: Any = None
        self._embedding_function: Any = None

    def _get_embedding_function(self) -> Any:
        if self._embedding_function is None:
            from sentence_transformers import SentenceTransformer

            self._embedding_function = SentenceTransformer(self.model_name)
        return self._embedding_function

    def add_documents(self, chunks: List[DocumentChunk]) -> None:
        import chromadb

        client = chromadb.PersistentClient(path=str(self.persist_directory))
        self.collection = client.get_or_create_collection("literature")

        texts = [chunk.text for chunk in chunks]
        embeddings = self._get_embedding_function().encode(texts, show_progress_bar=False)

        ids = [chunk.chunk_id for chunk in chunks]
        metadatas = [
            {
                "source_uid": chunk.source_uid,
                "title": chunk.title,
                "year": chunk.year,
                "journal": chunk.journal,
                "keywords": ";".join(chunk.keywords),
                "wos_categories": ";".join(chunk.wos_categories),
                "source_file": chunk.source_file,
            }
            for chunk in chunks
        ]

        # 分批添加，避免超长列表
        batch_size = 100
        for i in range(0, len(chunks), batch_size):
            self.collection.add(
                ids=ids[i : i + batch_size],
                documents=texts[i : i + batch_size],
                embeddings=embeddings[i : i + batch_size].tolist(),
                metadatas=metadatas[i : i + batch_size],
            )

    def search(
        self, query: str, top_k: int = 10, filters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        if self.collection is None:
            import chromadb

            client = chromadb.PersistentClient(path=str(self.persist_directory))
            self.collection = client.get_or_create_collection("literature")

        query_embedding = self._get_embedding_function().encode([query])
        chroma_filters = self._convert_filters(filters)

        results = self.collection.query(
            query_embeddings=query_embedding.tolist(),
            n_results=top_k,
            where=chroma_filters,
        )

        output: List[Dict[str, Any]] = []
        for i in range(len(results["ids"][0])):
            output.append({
                "chunk_id": results["ids"][0][i],
                "score": float(results["distances"][0][i]),
                "text": results["documents"][0][i],
                "metadata": results["metadatas"][0][i],
            })
        return output

    @staticmethod
    def _convert_filters(filters: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not filters:
            return None
        where: Dict[str, Any] = {}
        if "year" in filters:
            op_value = filters["year"]
            if isinstance(op_value, str):
                match = re.match(r"^(>=|<=|>|<|=)?(\d{4})$", op_value.strip())
                if match:
                    op, val = match.groups()
                    op_map = {
                        ">=": "$gte",
                        "<=": "$lte",
                        ">": "$gt",
                        "<": "$lt",
                        "=": "$eq",
                        None: "$eq",
                    }
                    where["year"] = {op_map.get(op, "$eq"): int(val)}
            elif isinstance(op_value, int):
                where["year"] = {"$eq": op_value}
        if "journal" in filters:
            where["journal"] = {"$contains": filters["journal"]}
        if "keyword" in filters:
            where["keywords"] = {"$contains": filters["keyword"]}
        return where if where else None

    def save(self, directory: Path) -> None:
        # Chroma 已经持久化到 persist_directory
        metadata = {
            "model_type": "chroma",
            "model_name": self.model_name,
            "persist_directory": str(self.persist_directory),
            "created_at": int(time.time()),
        }
        (directory / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @staticmethod
    def load(directory: Path) -> "ChromaVectorStore":
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        store = ChromaVectorStore(
            persist_directory=Path(metadata["persist_directory"]),
            model_name=metadata["model_name"],
        )
        return store


class RAGBuilderAgent(AgentBase):
    """A2.3 RAG 知识库构建 Agent.

    输入:
        - literature_corpus.jsonl: str 文献语料路径
        - chunk_size: int (默认 1000)
        - chunk_overlap: int (默认 200)
        - use_chroma: bool (默认自动检测)
        - embedding_model: str (默认 BAAI/bge-m3)
    输出:
        - rag_knowledge_base: 知识库目录路径
    """

    agent_id = "A2.3"
    name = "RAG 知识库构建 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "literature_corpus.jsonl": {"type": "string"},
            "chunk_size": {"type": "integer", "default": 1000},
            "chunk_overlap": {"type": "integer", "default": 200},
            "use_chroma": {"type": "boolean", "default": False},
            "embedding_model": {"type": "string", "default": "BAAI/bge-m3"},
        },
        "required": ["literature_corpus.jsonl"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "rag_knowledge_base": {"type": "string"},
        },
        "required": ["rag_knowledge_base"],
    }
    required_capabilities: List[str] = ["embedding", "vector_store", "indexing"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        corpus_path = inputs.inputs.get("literature_corpus.jsonl")
        if not corpus_path:
            return self._error("缺少必填输入: literature_corpus.jsonl")

        corpus_path_obj = Path(corpus_path)
        if not corpus_path_obj.exists():
            return self._error(f"文献语料文件不存在: {corpus_path}")

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "rag_knowledge_base"
        output_dir.mkdir(parents=True, exist_ok=True)

        chunk_size = int(inputs.inputs.get("chunk_size", 1000))
        chunk_overlap = int(inputs.inputs.get("chunk_overlap", 200))
        use_chroma = bool(inputs.inputs.get("use_chroma", False))
        embedding_model = inputs.inputs.get("embedding_model", "BAAI/bge-m3")

        try:
            records = self._read_corpus(corpus_path_obj)
            if not records:
                return self._error("文献语料为空")

            chunker = DocumentChunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
            chunks: List[DocumentChunk] = []
            for record in records:
                chunks.extend(chunker.chunk_record(record))

            store = self._create_store(output_dir, use_chroma, embedding_model)
            store.add_documents(chunks)
            store.save(output_dir)

            metadata_summary = {
                "record_count": len(records),
                "chunk_count": len(chunks),
                "model_type": "chroma" if isinstance(store, ChromaVectorStore) else "tfidf",
                "embedding_model": embedding_model,
            }
            (output_dir / "summary.json").write_text(
                json.dumps(metadata_summary, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:  # pragma: no cover
            return self._error(f"RAG 知识库构建失败: {exc}")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"rag_knowledge_base": str(output_dir)},
            logs=f"已构建 RAG 知识库，共 {len(chunks)} 个 chunk",
            metadata=metadata_summary,
        )

    def _create_store(
        self, output_dir: Path, use_chroma: bool, embedding_model: str
    ) -> BaseVectorStore:
        if use_chroma:
            try:
                import chromadb  # noqa: F401
                import sentence_transformers  # noqa: F401

                return ChromaVectorStore(
                    persist_directory=output_dir / "chroma_db",
                    model_name=embedding_model,
                )
            except ImportError as exc:
                raise ImportError(
                    "use_chroma=True 需要安装 chromadb 和 sentence-transformers"
                ) from exc
        return SimpleVectorStore()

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

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )
