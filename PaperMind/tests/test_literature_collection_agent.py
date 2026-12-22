"""Unit tests for A2.1 LiteratureCollectionAgent."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from papermind.agents.literature_collection_agent import (
    LiteratureCollectionAgent,
    WOSAPIClient,
    WOSPlaintextParser,
)
from papermind.core.agent_input import AgentInput, AgentStatus


SAMPLE_PLAINTEXT = """PT J
AU Smith, J
   Doe, A
TI Example Paper Title
SO Journal of AI
PY 2023
AB This study examines machine learning in healthcare.
DE machine learning; healthcare
UT WOS:000123456789012
ER
PT J
AU Zhang, Y
TI Another Study
SO Nature
PY 2022
AB Deep learning for image analysis.
DE deep learning; image analysis
UT WOS:000987654321098
ER
EF
"""


class TestWOSPlaintextParser:
    def test_parse_two_records(self) -> None:
        records = WOSPlaintextParser.parse_text(SAMPLE_PLAINTEXT, source_file="test.txt")
        assert len(records) == 2
        assert records[0].uid == "WOS:000123456789012"
        assert records[0].title == "Example Paper Title"
        assert records[0].authors == ["Smith, J", "Doe, A"]
        assert records[0].year == 2023
        assert records[0].keywords == ["machine learning", "healthcare"]
        assert records[0].journal == "Journal of AI"

    def test_parse_file(self, tmp_path: Path) -> None:
        path = tmp_path / "wos.txt"
        path.write_text(SAMPLE_PLAINTEXT, encoding="utf-8")
        records = WOSPlaintextParser.parse_file(path)
        assert len(records) == 2
        assert records[0].source_file == "wos.txt"


class TestCSVImport:
    def test_csv_default_columns(self, tmp_path: Path) -> None:
        path = tmp_path / "refs.csv"
        path.write_text(
            "title,authors,year,journal,keywords\n"
            '"Hello World","Smith, J; Doe, A",2023,"J AI","ai; ml"\n'
            '"Foo Bar","Zhang, Y",2022,"Nature","biology"\n',
            encoding="utf-8",
        )
        agent = LiteratureCollectionAgent()
        records = agent._collect_from_csv(
            AgentInput(
                task_id="t1",
                agent_id="A2.1",
                inputs={"source_type": "csv", "input_file": str(path)},
            )
        )
        assert len(records) == 2
        assert records[0]["title"] == "Hello World"
        assert records[0]["authors"] == ["Smith, J", "Doe, A"]
        assert records[0]["year"] == 2023
        assert records[0]["keywords"] == ["ai", "ml"]

    def test_csv_column_mapping(self, tmp_path: Path) -> None:
        path = tmp_path / "refs.csv"
        path.write_text(
            "Article Title,Author List,PubYear,Source,Tags\n"
            '"Hello World","Smith, J",2023,"J AI","ai"\n',
            encoding="utf-8",
        )
        agent = LiteratureCollectionAgent()
        records = agent._collect_from_csv(
            AgentInput(
                task_id="t2",
                agent_id="A2.1",
                inputs={
                    "source_type": "csv",
                    "input_file": str(path),
                    "column_mapping": {
                        "title": "Article Title",
                        "authors": "Author List",
                        "year": "PubYear",
                        "journal": "Source",
                        "keywords": "Tags",
                    },
                },
            )
        )
        assert len(records) == 1
        assert records[0]["title"] == "Hello World"
        assert records[0]["year"] == 2023


class TestAgentExecute:
    def test_plaintext_success(self, tmp_path: Path) -> None:
        plaintext_path = tmp_path / "wos.txt"
        plaintext_path.write_text(SAMPLE_PLAINTEXT, encoding="utf-8")
        project_dir = tmp_path / "proj"
        project_dir.mkdir()

        agent = LiteratureCollectionAgent()
        inputs = AgentInput(
            task_id="t3",
            agent_id="A2.1",
            inputs={"source_type": "plaintext", "input_file": str(plaintext_path)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert "literature_corpus.jsonl" in result.outputs
        assert Path(result.outputs["literature_corpus.jsonl"]).exists()

        records = [
            json.loads(line)
            for line in Path(result.outputs["literature_corpus.jsonl"])
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        assert len(records) == 2
        assert records[0]["uid"] == "WOS:000123456789012"

    def test_csv_success(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "refs.csv"
        csv_path.write_text(
            "title,authors,year,journal,keywords\n"
            '"Hello World","Smith, J",2023,"J AI","ai"\n',
            encoding="utf-8",
        )
        project_dir = tmp_path / "proj"
        project_dir.mkdir()

        agent = LiteratureCollectionAgent()
        inputs = AgentInput(
            task_id="t4",
            agent_id="A2.1",
            inputs={"source_type": "csv", "input_file": str(csv_path)},
            context={"project_dir": str(project_dir)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.SUCCESS
        assert result.metadata["record_count"] == 1

    def test_missing_source_type(self, tmp_path: Path) -> None:
        agent = LiteratureCollectionAgent()
        inputs = AgentInput(
            task_id="t5",
            agent_id="A2.1",
            inputs={},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED

    def test_file_not_found(self, tmp_path: Path) -> None:
        agent = LiteratureCollectionAgent()
        inputs = AgentInput(
            task_id="t6",
            agent_id="A2.1",
            inputs={"source_type": "plaintext", "input_file": str(tmp_path / "none.txt")},
            context={"project_dir": str(tmp_path)},
        )
        result = agent.execute(inputs)
        assert result.status == AgentStatus.FAILED


class TestWOSAPIClient:
    def test_search_success(self) -> None:
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "Data": {
                "Records": {
                    "records": {
                        "REC": [
                            {
                                "UID": "WOS:0001",
                                "static_data": {
                                    "summary": {
                                        "titles": {
                                            "title": [
                                                {"type": "item", "content": "Test Title"},
                                                {"type": "source", "content": "Journal"},
                                            ]
                                        },
                                        "names": {"name": [{"display_name": "Author, A"}]},
                                        "pub_info": {"pubyear": "2023"},
                                    },
                                    "fullrecord_metadata": {
                                        "keywords": {"keyword": ["ai"]},
                                        "subject": {"subject": ["CS"]},
                                    },
                                },
                                "dynamic_data": {
                                    "cluster_related": {
                                        "identifiers": {"identifier": [{"type": "doi", "value": "10.1/x"}]}
                                    },
                                    "citation_related": {
                                        "tc_list": {"silo_tc": {"local_count": "10"}}
                                    },
                                },
                            }
                        ]
                    }
                }
            }
        }
        mock_response.raise_for_status.return_value = None

        with patch.object(WOSAPIClient, "__init__", lambda self, api_key, base_url=None: None):
            client = WOSAPIClient("dummy")
            client.session = MagicMock()
            client.session.get.return_value = mock_response
            client.base_url = "https://api.example.com"

            result = client.search("TS=machine learning")
            assert result["Data"]["Records"]["records"]["REC"][0]["UID"] == "WOS:0001"

    def test_fetch_all_and_convert(self) -> None:
        record = {
            "UID": "WOS:0001",
            "static_data": {
                "summary": {
                    "titles": {
                        "title": [
                            {"type": "item", "content": "Test Title"},
                            {"type": "source", "content": "Journal"},
                        ]
                    },
                    "names": {"name": [{"display_name": "Author, A"}]},
                    "pub_info": {"pubyear": "2023"},
                },
                "fullrecord_metadata": {
                    "keywords": {"keyword": ["ai"]},
                    "subject": {"subject": ["CS"]},
                },
            },
            "dynamic_data": {
                "cluster_related": {
                    "identifiers": {"identifier": [{"type": "doi", "value": "10.1/x"}]}
                },
                "citation_related": {
                    "tc_list": {"silo_tc": {"local_count": "10"}}
                },
            },
        }
        with patch.object(WOSAPIClient, "__init__", lambda self, api_key, base_url=None: None):
            client = WOSAPIClient("dummy")
            client.search = MagicMock(return_value={
                "Data": {"Records": {"records": {"REC": [record]}}}
            })
            client.base_url = "https://api.example.com"

            records = client.fetch_all("TS=test", max_records=10)
            assert len(records) == 1
            converted = WOSAPIClient._record_to_dict(records[0])
            assert converted["uid"] == "WOS:0001"
            assert converted["title"] == "Test Title"
            assert converted["year"] == 2023
            assert converted["doi"] == "10.1/x"
