"""Agent A2.1: 文献获取 Agent.

支持 WOS API 检索与本地 Plain Text / CSV 文件导入，
统一输出为 ``literature_corpus.jsonl``。
"""

from __future__ import annotations

import csv
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase


WOS_PLAINTEXT_FIELDS = {
    "PT": "publication_type",
    "AU": "authors",
    "AF": "authors_full",
    "TI": "title",
    "SO": "journal",
    "SE": "book_series_title",
    "BS": "book_series_subtitle",
    "LA": "language",
    "DT": "document_type",
    "DE": "keywords",
    "ID": "keywords_plus",
    "AB": "abstract",
    "C1": "addresses",
    "RP": "reprint_address",
    "EM": "email",
    "FU": "funding",
    "FX": "funding_text",
    "CR": "cited_references",
    "NR": "cited_references_count",
    "TC": "times_cited",
    "Z9": "total_times_cited",
    "U1": "usage_180_days",
    "U2": "usage_since_2013",
    "PU": "publisher",
    "PI": "publisher_city",
    "PA": "publisher_address",
    "SN": "issn",
    "EI": "eissn",
    "BN": "isbn",
    "J9": "journal_abbrev",
    "JI": "iso_abbreviation",
    "PD": "publication_date",
    "PY": "year",
    "VL": "volume",
    "IS": "issue",
    "PN": "part_number",
    "SU": "supplement",
    "SI": "special_issue",
    "MA": "meeting_abstract",
    "BP": "begin_page",
    "EP": "end_page",
    "AR": "article_number",
    "DI": "doi",
    "D2": "book_doi",
    "PG": "page_count",
    "P2": "chapter_count",
    "WC": "wos_categories",
    "SC": "research_areas",
    "GA": "document_delivery",
    "UT": "uid",
}


@dataclass
class WOSRecord:
    """解析后的 WOS 记录中间结构。"""

    uid: str = ""
    title: str = ""
    abstract: str = ""
    authors: List[str] = None  # type: ignore[assignment]
    year: Optional[int] = None
    keywords: List[str] = None  # type: ignore[assignment]
    cited_references_count: Optional[int] = None
    doi: str = ""
    journal: str = ""
    wos_categories: List[str] = None  # type: ignore[assignment]
    source_file: str = ""
    publication_type: str = ""

    def __post_init__(self) -> None:
        if self.authors is None:
            self.authors = []
        if self.keywords is None:
            self.keywords = []
        if self.wos_categories is None:
            self.wos_categories = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uid": self.uid or f"LOCAL:{abs(hash(self.title))}",
            "title": self.title,
            "abstract": self.abstract,
            "authors": self.authors,
            "year": self.year,
            "keywords": self.keywords,
            "cited_references_count": self.cited_references_count,
            "doi": self.doi,
            "journal": self.journal,
            "wos_categories": self.wos_categories,
            "source_file": self.source_file,
            "publication_type": self.publication_type,
        }


class WOSPlaintextParser:
    """解析 WOS Plain Text 导出格式。"""

    FIELD_RE = re.compile(r"^([A-Z][A-Z0-9])\s+(.*)$")

    @classmethod
    def parse_file(cls, path: Path) -> List[WOSRecord]:
        text = path.read_text(encoding="utf-8", errors="replace")
        return cls.parse_text(text, source_file=str(path.name))

    @classmethod
    def parse_text(cls, text: str, source_file: str = "") -> List[WOSRecord]:
        """将 WOS Plain Text 文本解析为记录列表。"""
        records: List[WOSRecord] = []
        current: Optional[WOSRecord] = None
        current_field: Optional[str] = None

        for raw_line in text.splitlines():
            line = raw_line.rstrip()
            if not line:
                continue

            # 新记录开始
            if line.startswith("PT "):
                if current is not None:
                    records.append(current)
                current = WOSRecord(publication_type=line[3:].strip(), source_file=source_file)
                current_field = None
                continue

            if current is None:
                # 在第一个 PT 之前的元数据行，忽略
                continue

            # 记录结束
            if line.startswith("ER"):
                records.append(current)
                current = None
                current_field = None
                continue

            # 文件结束标记
            if line.startswith("EF"):
                break

            match = cls.FIELD_RE.match(line)
            if match:
                code, value = match.groups()
                current_field = code
                cls._append_field(current, code, value)
            elif current_field and line.startswith("   "):
                # 多行字段的续行（通常以 3 个空格缩进）
                # AU/AF 每行是一个独立作者；其余字段为当前值延续
                if current_field in ("AU", "AF"):
                    cls._append_field(current, current_field, line.strip())
                else:
                    cls._append_field(current, current_field, line.strip(), continuation=True)
            else:
                # 其他未识别的续行，尝试追加到当前字段
                if current_field:
                    if current_field in ("AU", "AF"):
                        cls._append_field(current, current_field, line.strip())
                    else:
                        cls._append_field(current, current_field, line.strip(), continuation=True)

        if current is not None:
            records.append(current)

        return records

    @classmethod
    def _append_field(
        cls, record: WOSRecord, code: str, value: str, continuation: bool = False
    ) -> None:
        if code == "UT":
            record.uid = value.strip()
        elif code == "TI":
            record.title = cls._concat(record.title, value, continuation)
        elif code == "AB":
            record.abstract = cls._concat(record.abstract, value, continuation)
        elif code == "SO":
            record.journal = cls._concat(record.journal, value, continuation)
        elif code == "PY":
            try:
                record.year = int(value.strip())
            except ValueError:
                record.year = None
        elif code == "DI":
            record.doi = value.strip()
        elif code == "PT":
            record.publication_type = value.strip()
        elif code == "AU" or code == "AF":
            if continuation and record.authors:
                record.authors[-1] = cls._concat(record.authors[-1], value, continuation=True)
            else:
                record.authors.append(value.strip())
        elif code == "DE" or code == "ID":
            parts = [p.strip() for p in value.split(";") if p.strip()]
            if code == "DE":
                record.keywords.extend(parts)
            # ID (Keywords Plus) 也可作为补充关键词，避免重复
            else:
                for p in parts:
                    if p not in record.keywords:
                        record.keywords.append(p)
        elif code == "NR":
            try:
                record.cited_references_count = int(value.strip())
            except ValueError:
                pass
        elif code == "WC":
            parts = [p.strip() for p in value.split(";") if p.strip()]
            record.wos_categories.extend(parts)

    @staticmethod
    def _concat(existing: str, value: str, continuation: bool) -> str:
        if not existing:
            return value
        sep = " " if continuation else " "
        return existing + sep + value


class WOSAPIClient:
    """WOS API 客户端，支持指数退避。"""

    DEFAULT_BASE_URL = "https://api.clarivate.com/api/wos"

    def __init__(self, api_key: str, base_url: Optional[str] = None) -> None:
        self.api_key = api_key
        self.base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({
            "X-ApiKey": api_key,
            "Accept": "application/json",
        })

    def search(
        self,
        query: str,
        database_id: str = "WOS",
        count: int = 100,
        first_record: int = 1,
        max_retries: int = 5,
    ) -> Dict[str, Any]:
        """调用 WOS `/query` 搜索接口。"""
        params = {
            "databaseId": database_id,
            "usrQuery": query,
            "count": count,
            "firstRecord": first_record,
        }

        delay = 1.0
        last_exception: Optional[Exception] = None
        for attempt in range(max_retries):
            try:
                response = self.session.get(f"{self.base_url}/query", params=params, timeout=30)
                if response.status_code == 429:
                    time.sleep(delay)
                    delay *= 2
                    continue
                response.raise_for_status()
                return response.json()
            except requests.RequestException as exc:
                last_exception = exc
                if attempt < max_retries - 1:
                    time.sleep(delay)
                    delay *= 2

        raise RuntimeError(f"WOS API 请求失败: {last_exception}")

    def fetch_all(
        self,
        query: str,
        database_id: str = "WOS",
        count: int = 100,
        max_records: int = 1000,
    ) -> List[Dict[str, Any]]:
        """分页获取所有记录。"""
        all_records: List[Dict[str, Any]] = []
        first_record = 1
        while len(all_records) < max_records:
            data = self.search(query, database_id=database_id, count=count, first_record=first_record)
            records = data.get("Data", {}).get("Records", {}).get("records", {}).get("REC", [])
            if not records:
                break
            if isinstance(records, dict):
                records = [records]
            all_records.extend(records)
            if len(records) < count:
                break
            first_record += count
        return all_records[:max_records]

    @staticmethod
    def _record_to_dict(record: Dict[str, Any], source_file: str = "wos_api") -> Dict[str, Any]:
        """将 WOS API 返回的 JSON 记录转换为标准格式。"""
        uid = record.get("UID", "")
        title = ""
        abstract = ""
        authors: List[str] = []
        year: Optional[int] = None
        keywords: List[str] = []
        doi = ""
        journal = ""
        wos_categories: List[str] = []

        for item in record.get("static_data", {}).get("summary", {}).get("titles", {}).get("title", []):
            if item.get("type") == "item":
                title = item.get("content", "")
            elif item.get("type") == "source":
                journal = item.get("content", "")

        for name in record.get("static_data", {}).get("summary", {}).get("names", {}).get("name", []):
            display_name = name.get("display_name", "")
            if display_name:
                authors.append(display_name)

        pub_info = record.get("static_data", {}).get("summary", {}).get("pub_info", {})
        year = pub_info.get("pubyear")
        try:
            year = int(year) if year is not None else None
        except (ValueError, TypeError):
            year = None

        for keyword in record.get("static_data", {}).get("fullrecord_metadata", {}).get("keywords", {}).get("keyword", []):
            if isinstance(keyword, str):
                keywords.append(keyword)
            elif isinstance(keyword, dict):
                keywords.append(keyword.get("content", ""))

        for identifier in record.get("dynamic_data", {}).get("cluster_related", {}).get("identifiers", {}).get("identifier", []):
            if identifier.get("type") == "doi":
                doi = identifier.get("value", "")

        for category in record.get("static_data", {}).get("fullrecord_metadata", {}).get("subject", {}).get("subject", []):
            if isinstance(category, str):
                wos_categories.append(category)
            elif isinstance(category, dict):
                wos_categories.append(category.get("content", ""))

        cited_refs = record.get("dynamic_data", {}).get("citation_related", {}).get("tc_list", {}).get("silo_tc", {}).get("local_count")
        try:
            cited_references_count = int(cited_refs) if cited_refs is not None else None
        except (ValueError, TypeError):
            cited_references_count = None

        return {
            "uid": uid,
            "title": title,
            "abstract": abstract,
            "authors": authors,
            "year": year,
            "keywords": keywords,
            "cited_references_count": cited_references_count,
            "doi": doi,
            "journal": journal,
            "wos_categories": wos_categories,
            "source_file": source_file,
            "publication_type": record.get("static_data", {}).get("summary", {}).get("pubtype", ""),
        }


class LiteratureCollectionAgent(AgentBase):
    """A2.1 文献获取 Agent.

    输入:
        - source_type: "wos_api" | "plaintext" | "csv"
        - query: str (wos_api 时使用)
        - input_file: str (plaintext / csv 时使用)
        - api_key: str (可选，默认读取 PAPERMIND_WOS_API_KEY 环境变量)
        - max_records: int (wos_api 时使用，默认 1000)
    输出:
        - literature_corpus.jsonl
    """

    agent_id = "A2.1"
    name = "文献获取 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "source_type": {"type": "string", "enum": ["wos_api", "plaintext", "csv"]},
            "query": {"type": "string"},
            "input_file": {"type": "string"},
            "api_key": {"type": "string"},
            "max_records": {"type": "integer", "default": 1000},
        },
        "required": ["source_type"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "literature_corpus.jsonl": {"type": "string"},
        },
        "required": ["literature_corpus.jsonl"],
    }
    required_capabilities: List[str] = ["api_call", "file_io", "data_cleaning"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        source_type = inputs.inputs.get("source_type")
        if not source_type:
            return self._error("缺少必填输入: source_type")

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "literature"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "literature_corpus.jsonl"

        try:
            if source_type == "wos_api":
                records = self._collect_from_wos_api(inputs)
            elif source_type == "plaintext":
                records = self._collect_from_plaintext(inputs)
            elif source_type == "csv":
                records = self._collect_from_csv(inputs)
            else:
                return self._error(f"不支持的 source_type: {source_type}")
        except Exception as exc:  # pragma: no cover
            return self._error(f"文献获取失败: {exc}")

        if not records:
            return self._error("未获取到任何文献记录")

        self._write_jsonl(records, output_path)

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"literature_corpus.jsonl": str(output_path)},
            logs=f"已获取 {len(records)} 条文献记录",
            metadata={"record_count": len(records), "source_type": source_type},
        )

    def _collect_from_wos_api(self, inputs: AgentInput) -> List[Dict[str, Any]]:
        query = inputs.inputs.get("query")
        if not query:
            raise ValueError("wos_api 模式需要 query 参数")
        api_key = inputs.inputs.get("api_key") or inputs.config.get("wos_api_key")
        if not api_key:
            import os
            api_key = os.getenv("PAPERMIND_WOS_API_KEY")
        if not api_key:
            raise ValueError("wos_api 模式需要 api_key 或 PAPERMIND_WOS_API_KEY 环境变量")
        max_records = int(inputs.inputs.get("max_records", 1000))
        client = WOSAPIClient(api_key)
        raw_records = client.fetch_all(query, max_records=max_records)
        return [WOSAPIClient._record_to_dict(r, source_file="wos_api") for r in raw_records]

    def _collect_from_plaintext(self, inputs: AgentInput) -> List[Dict[str, Any]]:
        input_file = inputs.inputs.get("input_file")
        if not input_file:
            raise ValueError("plaintext 模式需要 input_file 参数")
        path = Path(input_file)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {path}")
        records = WOSPlaintextParser.parse_file(path)
        return [r.to_dict() for r in records]

    def _collect_from_csv(self, inputs: AgentInput) -> List[Dict[str, Any]]:
        input_file = inputs.inputs.get("input_file")
        if not input_file:
            raise ValueError("csv 模式需要 input_file 参数")
        path = Path(input_file)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {path}")

        mapping = inputs.inputs.get("column_mapping", {})
        records: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                record = self._csv_row_to_record(row, mapping)
                if record.get("title") or record.get("abstract"):
                    records.append(record)
        return records

    @staticmethod
    def _csv_row_to_record(row: Dict[str, str], mapping: Dict[str, str]) -> Dict[str, Any]:
        """将 CSV 行转换为标准记录，支持列名映射。"""
        def get(*keys: str) -> str:
            for key in keys:
                mapped = mapping.get(key, key)
                value = row.get(mapped, "")
                if value:
                    return value
                # 尝试常见的列名变体
                for col in row:
                    if col.lower().replace(" ", "_") == key.lower() or col.lower() == key.lower():
                        return row[col]
            return ""

        def split_values(value: str) -> List[str]:
            return [v.strip() for v in re.split(r"[;|]", value) if v.strip()]

        year_raw = get("year", "py", "publication_year")
        try:
            year = int(year_raw) if year_raw else None
        except ValueError:
            year = None

        uid = get("uid", "ut", "wos_id", "id")
        title = get("title", "ti", "article_title")

        return {
            "uid": uid or f"LOCAL:{abs(hash(title))}",
            "title": title,
            "abstract": get("abstract", "ab"),
            "authors": split_values(get("authors", "au", "author")),
            "year": year,
            "keywords": split_values(get("keywords", "de", "author_keywords")),
            "cited_references_count": None,
            "doi": get("doi", "di"),
            "journal": get("journal", "so", "source"),
            "wos_categories": split_values(get("wos_categories", "wc", "categories")),
            "source_file": "csv_import",
            "publication_type": get("publication_type", "pt", "document_type"),
        }

    @staticmethod
    def _write_jsonl(records: List[Dict[str, Any]], path: Path) -> None:
        with path.open("w", encoding="utf-8", newline="") as f:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )
