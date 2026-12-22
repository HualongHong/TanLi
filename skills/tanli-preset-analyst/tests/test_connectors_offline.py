from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

from connectors_impl import ConnectorError, RemoteConnector
from contracts import load_schema, validate
from http_transport import (
    FakeTransport, HttpFetchError, HttpResponse, RetryPolicy, SsrfError,
    UpstreamPayloadError, assert_url_allowed, diagnose_metabolomics_workbench_response,
    fetch_with_retry, parse_json_strict, parse_rate_limit_headers, redact_headers, redact_url,
)
from local_sources import run_local_dropzone, run_manual_manifest_import
from pagination import (
    PaginationConfigError, assert_single_webenv_and_querykey, paginate_offset_cap,
)
from isa_tab import parse_isa_tab_dir

SKILL = Path(__file__).resolve().parents[1]
CLI = SKILL / "src" / "preset_cli.py"


def qsl(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def stac_page(ids, next_body=None, next_method="POST", merge=False):
    links = []
    if next_body is not None:
        links.append({
            "rel": "next", "href": "https://earth-search.aws.element84.com/v1/search",
            "method": next_method, "merge": merge, "body": next_body,
        })
    return {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "id": i, "collection": "landsat-c2-l2", "properties": {}, "assets": {}} for i in ids],
        "links": links,
    }


def test_stac_post_next_merge_false_preserves_body_next_key():
    ft = FakeTransport([
        {"status": 200, "body": stac_page(["id1", "id2"], {"next": "tok-cursor-xyz", "limit": 2}, merge=False)},
        {"status": 200, "body": stac_page(["id3"], None)},
    ])
    c = RemoteConnector("source.stac.search", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"collections": ["landsat-c2-l2"], "limit": 2})
    snap = res["snapshot"]
    assert validate(snap, load_schema("source-snapshot-v1")) == []
    assert snap["item_count"] == 3 and snap["pagination"]["complete"] is True
    assert snap["partial_truncated"] is False
    assert len(ft.calls) == 2
    call2 = ft.calls[1]
    assert call2["method"] == "POST"
    body2 = json.loads(call2["body"].decode("utf-8"))
    assert body2["next"] == "tok-cursor-xyz"
    assert body2["limit"] == 2
    assert "token" not in body2  # must not rewrite key to 'token'
    assert "next" in res["pagination_debug"]["cursor_body_keys_seen"]
    assert snap["upstream_health"] == "offline_fixture"


def test_stac_next_merge_true_and_ssrf_next_href_blocked():
    # merge=True merges original body keys
    ft = FakeTransport([
        {"status": 200, "body": stac_page(["a"], {"limit": 5}, merge=True)},
        {"status": 200, "body": stac_page([], None)},
    ])
    c = RemoteConnector("source.stac.search", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"collections": ["landsat-c2-l2"], "bbox": [100, 20, 110, 30], "limit": 2})
    b2 = json.loads(ft.calls[1]["body"].decode("utf-8"))
    assert b2["limit"] == 5 and b2["collections"] == ["landsat-c2-l2"] and b2["bbox"] == [100, 20, 110, 30]

    # Malicious next.href pointing to cloud metadata IP -> must NOT send page 2 request
    bad_next = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "id": "x", "collection": "c"}],
        "links": [{"rel": "next", "href": "http://169.254.169.254/latest/meta-data", "method": "GET"}],
    }
    ft2 = FakeTransport([{"status": 200, "body": bad_next}])
    c2 = RemoteConnector("source.stac.search", transport=ft2, sleep_fn=lambda s: None)
    res2 = c2.fetch_snapshot({"collections": ["c"], "limit": 1})
    assert len(ft2.calls) == 1  # metadata URL never requested!
    assert res2["snapshot"]["partial_truncated"] is True
    assert res2["snapshot"]["pagination"]["complete"] is False
    err_codes = [e["code"] for e in res2["pagination_debug"]["errors"]]
    assert "SSRF_BLOCKED_NEXT_LINK" in err_codes


def test_stac_planetary_computer_date_guard_and_gee_static_catalog():
    ft = FakeTransport([])
    c = RemoteConnector("source.stac.search", transport=ft)
    with pytest.raises(ConnectorError) as ei:
        c.fetch_snapshot({"endpoint": "planetary_computer", "datetime": "2021-01-01/2021-02-01"})
    assert ei.value.code == "STAC_BARE_DATE_INTERVAL_REJECTED" and len(ft.calls) == 0

    # Explicit expand_dates converts to full RFC3339
    ft2 = FakeTransport([{"status": 200, "body": stac_page([], None)}])
    c2 = RemoteConnector("source.stac.search", transport=ft2)
    c2.fetch_snapshot({"endpoint": "planetary_computer", "datetime": "2021-01-01/2021-02-01", "expand_dates": True})
    assert json.loads(ft2.calls[0]["body"])["datetime"] == "2021-01-01T00:00:00Z/2021-02-01T00:00:00Z"

    ft3 = FakeTransport([])
    c3 = RemoteConnector("source.stac.search", transport=ft3)
    with pytest.raises(ConnectorError) as ei3:
        c3.fetch_snapshot({"endpoint": "https://earthengine-stac.storage.googleapis.com/catalog/catalog.json"})
    assert ei3.value.code in ("STAC_HOST_NOT_ALLOWED", "STAC_STATIC_CATALOG_NO_SEARCH")


def test_openalex_cursor_rate_headers_redaction_and_partial_budget(monkeypatch):
    cursor = "Ils0NjE1NjM0OTIzNzIzNjh8PSIsIjE3MDAwMDAwMDAwMDAwMDAiXQ==*special+chars"
    pages = [
        {
            "status": 200,
            "headers": {
                "X-RateLimit-Limit": "1000", "X-RateLimit-Remaining": "997",
                "X-RateLimit-Limit-USD": "0.1", "X-RateLimit-Remaining-USD": "0.0993",
                "X-RateLimit-Cost-USD": "0.0001", "X-RateLimit-Reset": "47458",
            },
            "body": {"meta": {"count": 3, "next_cursor": cursor}, "results": [{"id": "W1", "doi": "https://doi.org/10.1/a"}, {"id": "W2"}]},
        },
        {
            "status": 200,
            "headers": {"X-RateLimit-Remaining": "996", "X-RateLimit-Remaining-USD": "0.0992"},
            "body": {"meta": {"count": 3, "next_cursor": None}, "results": [{"id": "W3"}]},
        },
    ]
    monkeypatch.setenv("OPENALEX_API_KEY", "TestOpenAlexSecretKey123456789")
    ft = FakeTransport(pages)
    c = RemoteConnector("source.openalex.works", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"search": "PARAFAC lignin", "per_page": 2})
    assert res["snapshot"]["item_count"] == 3 and res["snapshot"]["partial_truncated"] is False
    assert qsl(ft.calls[1]["url"])["cursor"] == cursor
    assert ft.calls[0]["url"].find("TestOpenAlexSecretKey123456789") > -1  # sent to upstream over HTTPS
    assert "TestOpenAlexSecretKey123456789" not in json.dumps(res, ensure_ascii=False)
    assert "TestOpenAlexSecretKey123456789" not in redact_url(ft.calls[0]["url"])
    assert res["snapshot"]["rate_limit_observed"]["budget_dual_track"] is True
    assert res["snapshot"]["rate_limit_observed"]["x_ratelimit"]["x-ratelimit-remaining-usd"] == 0.0992

    # Budget exhaustion -> PARTIAL_TRUNCATED
    ft2 = FakeTransport([pages[0]])
    c2 = RemoteConnector("source.openalex.works", transport=ft2, sleep_fn=lambda s: None)
    res2 = c2.fetch_snapshot({"filter": "publication_year:2024"}, max_pages=1)
    assert res2["snapshot"]["partial_truncated"] is True
    assert res2["snapshot"]["pagination"]["complete"] is False
    assert res2["pagination_debug"]["partial_truncated_marker"] == "PARTIAL_TRUNCATED"


def test_crossref_cursor_and_same_cursor_empty_final_page():
    pages = [
        {"status": 200, "headers": {"x-rate-limit-limit": "1", "x-rate-limit-interval": "1s"},
         "body": {"message": {"items": [{"DOI": "10.1/AAA"}, {"DOI": "10.2/bbb"}], "next-cursor": "CUR+1=="}, "status": "ok"}},
        {"status": 200, "headers": {"x-rate-limit-limit": "1", "x-rate-limit-interval": "1s"},
         "body": {"message": {"items": [], "next-cursor": "CUR+1=="}, "status": "ok"}},
    ]
    ft = FakeTransport(pages)
    c = RemoteConnector("source.crossref.works", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"query.bibliographic": "soil organic carbon", "rows": 2})
    assert res["snapshot"]["item_count"] == 2 and res["snapshot"]["partial_truncated"] is False
    assert res["snapshot"]["pagination"]["stop_reason"] == "SAME_CURSOR_EMPTY_FINAL_PAGE"
    assert "crossref_limit_per_interval" in res["snapshot"]["rate_limit_observed"]
    # Case-insensitive DOI primary key dedup detection tested via duplicate_primary_keys on distinct pages
    ft2 = FakeTransport([
        {"status": 200, "body": {"message": {"items": [{"DOI": "10.1/AAA"}], "next-cursor": "c2"}}},
        {"status": 200, "body": {"message": {"items": [{"DOI": "10.1/aaa"}], "next-cursor": None}}},
    ])
    c2 = RemoteConnector("source.crossref.works", transport=ft2, sleep_fn=lambda s: None)
    r2 = c2.fetch_snapshot({"query": "x"})
    assert r2["snapshot"]["duplicate_primary_keys"] == 1


def test_retry_backoff_429_retry_after_and_no_retry_403_422():
    sleeps = []
    fake_now = [1000.0]

    def fake_clock():
        return fake_now[0]

    def fake_sleep(s):
        sleeps.append(s)
        fake_now[0] += s

    # 429 with Retry-After then 200
    ft = FakeTransport([
        {"status": 429, "headers": {"Retry-After": "2", "X-RateLimit-Remaining": "0"}, "body": "{}"},
        {"status": 200, "body": {"ok": True}},
    ])
    resp = fetch_with_retry(ft, "GET", "https://api.crossref.org/works?rows=1", policy=RetryPolicy(max_attempts=3),
                           sleep_fn=fake_sleep, clock=fake_clock, seed=1)
    assert resp.status == 200 and sleeps == [2.0] and len(ft.calls) == 2

    # 403 classification no retry (3 sub-cases)
    for body, exp_code in [
        ("Invalid API key provided", "AUTH_REQUIRED"),
        ("You must accept the license terms before access", "UPSTREAM_LICENSE_NOT_ACCEPTED"),
        ("Daily quota / credit limit exceeded", "UPSTREAM_QUOTA_EXHAUSTED"),
    ]:
        ft2 = FakeTransport([{"status": 403, "body": body}] * 5)
        with pytest.raises(HttpFetchError) as ei:
            fetch_with_retry(ft2, "GET", "https://api.openalex.org/works", sleep_fn=fake_sleep)
        assert ei.value.code == exp_code and len(ft2.calls) == 1

    # 403 with X-RateLimit-Remaining-USD 0 and opaque body -> UPSTREAM_QUOTA_EXHAUSTED
    ft3 = FakeTransport([{"status": 403, "headers": {"X-RateLimit-Remaining-USD": "0"}, "body": "Forbidden"}])
    with pytest.raises(HttpFetchError) as ei3:
        fetch_with_retry(ft3, "GET", "https://api.openalex.org/works", sleep_fn=fake_sleep)
    assert ei3.value.code == "UPSTREAM_QUOTA_EXHAUSTED" and len(ft3.calls) == 1

    # 422 no retry
    ft4 = FakeTransport([{"status": 422, "body": "unprocessable"}] * 3)
    with pytest.raises(HttpFetchError) as ei4:
        fetch_with_retry(ft4, "GET", "https://api.crossref.org/works", sleep_fn=fake_sleep)
    assert ei4.value.code == "HTTP_422_NO_RETRY" and len(ft4.calls) == 1

    # 429 persistent bounded attempts with injected sleep and clock
    ft5 = FakeTransport([{"status": 429, "body": "{}"}] * 10)
    with pytest.raises(HttpFetchError) as ei5:
        fetch_with_retry(ft5, "GET", "https://api.crossref.org/works", policy=RetryPolicy(max_attempts=3, base_delay=1.0),
                         sleep_fn=fake_sleep, clock=fake_clock)
    assert ei5.value.code == "HTTP_429_EXHAUSTED" and len(ft5.calls) == 3


def test_mid_pagination_429_salvages_partial_with_explicit_flag():
    # Page 1 OK, page 2 always 429 -> partial results returned with partial_truncated=True
    pages = [
        {"status": 200, "body": {"meta": {"next_cursor": "c2"}, "results": [{"id": "W1"}, {"id": "W2"}]}},
        {"status": 429, "body": "{}"}, {"status": 429, "body": "{}"}, {"status": 429, "body": "{}"}, {"status": 429, "body": "{}"},
    ]
    ft = FakeTransport(pages)
    c = RemoteConnector("source.openalex.works", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"search": "test", "per_page": 2})
    assert res["snapshot"]["item_count"] == 2
    assert res["snapshot"]["partial_truncated"] is True
    assert res["snapshot"]["pagination"]["complete"] is False
    assert res["snapshot"]["pagination"]["stop_reason"].startswith("MID_PAGINATION_ERROR:HTTP_429")


def test_mgnify_v2_shape_and_pipeline_versions_empty():
    pages = [
        {"status": 200, "body": {"count": 3, "items": [
            {"accession": "MGYS1", "features": {"has_v6_analyses": True, "pipeline_versions": [6]}},
            {"accession": "MGYS2", "features": {"has_v6_analyses": False, "pipeline_versions": []}},
        ]}},
        {"status": 200, "body": {"count": 3, "items": [
            {"accession": "MGYS3", "features": {"has_v6_analyses": True, "pipeline_versions": [6]}},
        ]}},
    ]
    ft = FakeTransport(pages)
    c = RemoteConnector("source.mgnify.v2_catalog", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"resource": "studies", "page_size": 2})
    assert res["snapshot"]["item_count"] == 3 and res["snapshot"]["partial_truncated"] is False
    assert qsl(ft.calls[0]["url"])["page"] == "1" and qsl(ft.calls[1]["url"])["page"] == "2"
    assert "STUDY_WITH_EMPTY_PIPELINE_VERSIONS_PRESENT" in res["pagination_debug"]["anomaly_flags"]

    # v1-like shape rejected strictly
    ft2 = FakeTransport([{"status": 200, "body": {"links": {}, "data": []}}])
    c2 = RemoteConnector("source.mgnify.v2_catalog", transport=ft2, sleep_fn=lambda s: None)
    with pytest.raises(ConnectorError) as ei:
        c2.fetch_snapshot({"resource": "studies"})
    assert ei.value.code == "UPSTREAM_SCHEMA_MISMATCH"


def test_http_200_empty_truncated_html_bodies_never_fake_success():
    # Direct strict parser checks
    with pytest.raises(UpstreamPayloadError) as e1:
        parse_json_strict(HttpResponse(200, {}, b""))
    assert e1.value.code == "UPSTREAM_EMPTY_BODY"
    with pytest.raises(UpstreamPayloadError) as e2:
        parse_json_strict(HttpResponse(200, {}, b"[\n"))
    assert e2.value.code == "UPSTREAM_INVALID_JSON" and e2.value.details["truncated_suspected"] is True
    with pytest.raises(UpstreamPayloadError) as e3:
        parse_json_strict(HttpResponse(200, {"Content-Type": "text/html"}, b"<html><body>param error</body></html>"))
    assert e3.value.code == "UPSTREAM_HTML_BODY"

    # Feed into ENA connector -> ConnectorError, never valid snapshot
    for body, ctype, code in [
        (b"", "application/json", "UPSTREAM_EMPTY_BODY"),
        (b"[\n", "application/json", "UPSTREAM_INVALID_JSON"),
        (b"<html><body>bad input</body></html>", "text/html", "UPSTREAM_HTML_BODY"),
    ]:
        ft = FakeTransport([{"status": 200, "headers": {"Content-Type": ctype}, "body": body}])
        c = RemoteConnector("source.ena.metadata", transport=ft, sleep_fn=lambda s: None)
        with pytest.raises(ConnectorError) as ei:
            c.fetch_snapshot({"query": 'run_accession="SRR000001"', "limit": 1})
        assert ei.value.code == code

    # MW real observed four bodies classifier
    mw_cases = [
        (HttpResponse(200, {}, b"[]"), "MW_EMPTY_ARRAY_FOR_KNOWN_STUDY_SUSPECT"),
        (HttpResponse(200, {}, b""), "UPSTREAM_EMPTY_BODY"),
        (HttpResponse(200, {}, b"[\n"), "MW_UNCLOSED_SHORT_JSON_200"),
        (HttpResponse(200, {"Content-Type": "text/html"}, b"<html>invalid input_item; allowed: study_id, analysis_id, project_id</html>"), "UPSTREAM_HTML_BODY"),
    ]
    for r, expected_code in mw_cases:
        d = diagnose_metabolomics_workbench_response(r)
        assert d["anomaly_code"] == expected_code and d["valid_mw_payload"] is False


def test_ena_srr_crosswalk_and_limit_boundary():
    body = [{"run_accession": "SRR000001", "sample_accession": "SAMN00001583", "study_accession": "PRJNA33627"}]
    ft = FakeTransport([{"status": 200, "body": body}])
    c = RemoteConnector("source.ena.metadata", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"query": 'run_accession="SRR000001"'})
    assert res["items"][0]["sample_accession"] == "SAMN00001583"
    assert res["snapshot"]["partial_truncated"] is False

    ft2 = FakeTransport([{"status": 200, "body": body}])
    c2 = RemoteConnector("source.ena.metadata", transport=ft2, sleep_fn=lambda s: None)
    res2 = c2.fetch_snapshot({"query": 'run_accession="SRR000001"', "limit": 1})
    assert res2["snapshot"]["partial_truncated"] is True and res2["snapshot"]["pagination"]["complete"] is False


def test_ncbi_entrez_history_webenv_query_key_sharing_and_max_ids():
    def script(method, url, headers, body, timeout):
        if "esearch.fcgi" in url:
            return {"status": 200, "body": {"esearchresult": {"count": "5", "webenv": "NCID_WEBENV_77", "querykey": "3", "idlist": ["101", "102"]}}}
        q = qsl(url)
        assert q["WebEnv"] == "NCID_WEBENV_77"
        assert q["query_key"] == "3"
        rs = int(q["retstart"])
        rm = int(q["retmax"])
        uids = [str(100 + i) for i in range(1, 6)][rs:rs + rm]
        return {"status": 200, "body": {"result": {"uids": uids, **{u: {"uid": u, "accessionversion": "SRR" + u} for u in uids}}}}

    ft = FakeTransport(script)
    c = RemoteConnector("source.ncbi_sra.metadata", transport=ft, sleep_fn=lambda s: None)
    res = c.fetch_snapshot({"term": "soil metagenome[Title]", "page_size": 2, "max_ids": 100})
    assert res["snapshot"]["item_count"] == 5 and res["snapshot"]["partial_truncated"] is False
    assert assert_single_webenv_and_querykey(ft.calls, "NCID_WEBENV_77", "3")
    assert all("email=" not in call["url"] for call in ft.calls)

    # max_ids cap -> PARTIAL_TRUNCATED
    ft2 = FakeTransport(script)
    c2 = RemoteConnector("source.ncbi_sra.metadata", transport=ft2, sleep_fn=lambda s: None)
    r2 = c2.fetch_snapshot({"term": "soil", "page_size": 2, "max_ids": 2})
    assert r2["snapshot"]["partial_truncated"] is True and r2["snapshot"]["item_count"] == 2


def test_gbif_offset_cap_protection_never_hits_100001():
    calls = []

    def req(offset, limit, page_idx):
        calls.append((offset, limit))
        assert offset + limit <= 100001, "server 400 boundary violated"
        return {"results": [{"key": offset + i} for i in range(limit)], "endOfRecords": False}

    env = paginate_offset_cap(req, lambda p: p["results"], lambda p: p["endOfRecords"],
                              page_size=1000, start_offset=0, max_offset_cap=99000, max_pages=200)
    assert env["partial_truncated"] is True and env["complete"] is False
    assert env["partial_truncated_marker"] == "PARTIAL_TRUNCATED"
    assert env["stop_reason"] == "OFFSET_CAP_REACHED_USE_DOWNLOAD_API"
    assert env["errors"] == []  # never triggered server 400
    assert max(o + l for o, l in calls) <= 99000

    with pytest.raises(PaginationConfigError):
        paginate_offset_cap(req, lambda p: [], lambda p: True, max_offset_cap=100001)


def test_ssrf_matrix_blocks_private_metadata_loopback_ipv6_and_bad_schemes():
    bad_ips = ["127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "::1", "fc00::1", "fe80::1"]
    for ip in bad_ips:
        with pytest.raises(SsrfError):
            assert_url_allowed("https://evil-public-name.example.com/x", resolver=lambda h, p, ip=ip: [ip])
    # IPv4-mapped IPv6 bypass attempt
    with pytest.raises(SsrfError):
        assert_url_allowed("https://evil2.example.com/x", resolver=lambda h, p: ["::ffff:169.254.169.254"])
    with pytest.raises(SsrfError):
        assert_url_allowed("file:///etc/passwd")
    with pytest.raises(SsrfError):
        assert_url_allowed("https://user:password@example.com/")
    with pytest.raises(SsrfError):
        assert_url_allowed("https://metadata.google.internal/computeMetadata/v1/")
    with pytest.raises(SsrfError):
        assert_url_allowed("http://example.com/x")  # plain HTTP
    with pytest.raises(SsrfError):
        assert_url_allowed("https://not-in-list.org/x", allowed_hosts=["api.openalex.org"])
    # Legitimate public IP via resolver passes
    assert assert_url_allowed("https://api.openalex.org/works", allowed_hosts=["api.openalex.org"], resolver=lambda h, p: ["93.184.216.34"]) == "api.openalex.org"


def test_sas_url_header_redaction_and_pubchem_throttling():
    sas = "https://myacct.blob.core.windows.net/container/blob.csv?sv=2020-04-08&sp=r&sig=DummyPlaceholderSig12345678&api_key=DummyPlaceholderKey87654321"
    red = redact_url(sas)
    assert "DummyPlaceholderSig" not in red and "DummyPlaceholderKey" not in red
    assert "REDACTED" in red and "blob.csv" in red
    rh = redact_headers({"Authorization": "Bearer TopSecretToken999", "X-Custom": "keep"})
    assert rh["Authorization"] == "REDACTED" and rh["X-Custom"] == "keep"

    rl = parse_rate_limit_headers({"X-Throttling-Control": "Request Count (0%) | Service status: Green (30%)"})
    assert rl["pubchem_throttling"]["max_percent"] == 30


def test_local_dropzone_skips_env_and_manual_import_flags(tmp_path):
    d = tmp_path / "drop"
    d.mkdir()
    (d / "a.csv").write_text("id,x\n1,2\n", encoding="utf-8")
    (d / ".env").write_text("DUMMY_SECRET=not-read-123", encoding="utf-8")
    out = run_local_dropzone({"directory": str(d)})
    m = out["manifest"]
    assert validate(m, load_schema("dataset-manifest-v1")) == []
    assert [f["path"] for f in m["files"]] == ["a.csv"]
    assert m["metadata"]["skipped_secret_count"] == 1

    (d / "b.txt").write_text("hello", encoding="utf-8")
    man = run_manual_manifest_import({"records": [
        {"filename": "b.txt", "local_path": str(d / "b.txt"), "source_url": "https://example.org/data/b.txt?token=SecretToken99999", "doi": "10.1234/abcd.1"},
        {"filename": "remote_only.fastq.gz", "doi": "not-a-doi"},
    ]})
    for r in man["records"]:
        assert r["provenance_origin"] == "user_reported_manual_download" and r["api_verified"] is False
    assert "SecretToken99999" not in json.dumps(man, ensure_ascii=False)
    assert "INVALID_DOI_SYNTAX_AT_RECORD_2" in man["warnings"]

    # Checksum mismatch blocked
    with pytest.raises(ValueError) as ecm:
        run_manual_manifest_import({"records": [{"filename": "b.txt", "local_path": str(d / "b.txt"), "expected_sha256": "0" * 64}]})
    assert "CHECKSUM_MISMATCH" in str(ecm.value)


def _write_tsv(path: Path, header, rows):
    lines = ["\t".join(header)] + ["\t".join(r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_isa_s_a_node_graph_join_not_row_merge(tmp_path):
    s_dir = tmp_path / "isa"
    s_dir.mkdir()
    # Sample S1 has extracts E1, E2; sample S2 has extract E3
    s_rows = [
        ["Source:P1", "Sample:S1", "E1"],
        ["Source:P1", "Sample:S1", "E2"],
        ["Source:P2", "Sample:S2", "E3"],
    ]
    # Convert to proper columns without ':' in values
    _write_tsv(s_dir / "s_metabolomics.txt",
               ["Source Name", "Sample Name", "Extract Name", "Characteristics[Organism]"],
               [["P1", "S1", "E1", "Arabidopsis thaliana"], ["P1", "S1", "E2", "Arabidopsis thaliana"], ["P2", "S2", "E3", "Arabidopsis thaliana"]])
    # a_ has shuffled rows and different row count (multiple MS assays per extract + an isolated orphan assay)
    _write_tsv(s_dir / "a_lcms.txt",
               ["Sample Name", "Extract Name", "Assay Name", "Parameter Value[instrument]"],
               [
                   ["S2", "E3", "ASSAY_C", "QTOF"],
                   ["", "", "ASSAY_ORPHAN", "QTOF"],
                   ["S1", "E1", "ASSAY_A1", "QTOF"],
                   ["S1", "E2", "ASSAY_A2", "QTOF"],
                   ["S1", "E1", "ASSAY_A3", "QTOF"],
               ])
    g = parse_isa_tab_dir(str(s_dir))
    assert g["connection_method"] == "isa_node_name_graph_reachability_not_row_merge"
    assert g["assay_to_samples"]["ASSAY_C"] == ["S2"]
    assert g["assay_to_samples"]["ASSAY_A1"] == ["S1"]
    assert g["assay_to_samples"]["ASSAY_A2"] == ["S1"]
    assert g["assay_to_samples"]["ASSAY_A3"] == ["S1"]
    assert g["assay_to_samples"]["ASSAY_ORPHAN"] == []
    assert any(w.startswith("ISOLATED_ASSAY_WITHOUT_REACHABLE_SAMPLE:ASSAY_ORPHAN") for w in g["warnings"])
    assert g["sample_to_assays"]["S1"] == sorted(["ASSAY_A1", "ASSAY_A2", "ASSAY_A3"])


def test_cli_offline_safety_gates_and_json_stdout(tmp_path):
    # Remote fetch without --online refused with clean JSON
    p = subprocess.run([sys.executable, "-B", str(CLI), "connectors", "fetch", "--connector", "source.openalex.works",
                        "--query", '{"search":"soil"}'], cwd="/tmp", capture_output=True, text=True, timeout=30)
    assert p.returncode != 0
    d = json.loads(p.stdout)
    assert d["error"]["code"] == "ONLINE_FLAG_REQUIRED_FOR_NETWORK_FETCH"

    # Offline connectors preflight produces redacted URL and executed=false
    p2 = subprocess.run([sys.executable, "-B", str(CLI), "connectors", "preflight", "--connector", "source.stac.search",
                         "--query", '{"collections":["landsat-c2-l2"],"limit":5}'], cwd="/tmp", capture_output=True, text=True, timeout=30)
    assert p2.returncode == 0 and json.loads(p2.stdout)["executed"] is False

    # Planned presets: all planned IDs return PRESET_NOT_IMPLEMENTED via run
    cat = json.loads((SKILL / "presets" / "catalog.json").read_text(encoding="utf-8"))
    planned_ids = [x["id"] for x in cat["presets"] if x["status"] == "planned"]
    assert len(planned_ids) >= 20
    for pid in planned_ids:
        pr = subprocess.run([sys.executable, "-B", str(CLI), "run", "--preset", pid], cwd="/tmp", capture_output=True, text=True, timeout=20)
        assert pr.returncode != 0, pid
        out = json.loads(pr.stdout)
        assert out["ok"] is False and out["error"]["code"] == "PRESET_NOT_IMPLEMENTED", (pid, out)
