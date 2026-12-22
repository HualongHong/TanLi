from __future__ import annotations

import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from canonical import canonical_dumps, canonical_sha256, new_id, utc_now_iso
from contracts import SKILL_ROOT, assert_valid, load_schema
from http_transport import (
    FakeTransport, HttpFetchError, RetryPolicy, SsrfError, UpstreamPayloadError,
    UrllibTransport, assert_url_allowed, diagnose_metabolomics_workbench_response,
    fetch_with_retry, parse_json_strict, parse_rate_limit_headers, redact_url,
)
from pagination import (
    paginate_cursor, paginate_entrez_history, paginate_offset_cap,
    paginate_page_count_items, paginate_stac_next,
)

REMOTE_CONNECTOR_IDS = (
    "source.stac.search",
    "source.ena.metadata",
    "source.mgnify.v2_catalog",
    "source.ncbi_sra.metadata",
    "source.openalex.works",
    "source.crossref.works",
)
LOCAL_ADAPTER_IDS = ("source.local_dropzone", "source.manual_manifest_import")

STAC_ENDPOINT_PRESETS = {
    "element84_earth_search": "https://earth-search.aws.element84.com/v1/search",
    "planetary_computer": "https://planetarycomputer.microsoft.com/api/stac/v1/search",
    "cdse": "https://stac.dataspace.copernicus.eu/v1/search",
}


class ConnectorError(RuntimeError):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def load_connector_config(connector_id: str) -> Dict[str, Any]:
    p = SKILL_ROOT / "connectors" / ("%s.json" % connector_id)
    if not p.is_file():
        raise ConnectorError("CONNECTOR_NOT_FOUND", "unknown connector/adapter id: %s" % connector_id)
    return json.loads(p.read_text(encoding="utf-8"))


def all_connector_configs() -> List[Dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((SKILL_ROOT / "connectors").glob("*.json"))]


def _build_query_url(base: str, params: Dict[str, Any]) -> str:
    clean = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        clean.append((k, str(v)))
    return base + ("&" if "?" in base else "?") + urllib.parse.urlencode(clean)


def _redacted_params(params: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in params.items():
        if any(t in k.lower() for t in ("api_key", "token", "secret", "password")):
            out[k] = "REDACTED" if v is not None else None
        else:
            out[k] = v
    return out


def _strip_hop_headers(hdrs: Dict[str, str]) -> Dict[str, str]:
    banned = {"host", "content-length", "connection", "transfer-encoding", "upgrade"}
    return {k: v for k, v in (hdrs or {}).items() if k.lower() not in banned}


class RemoteConnector:
    def __init__(self, connector_id: str, transport: Any = None, sleep_fn: Optional[Callable[[float], None]] = None,
                 clock: Optional[Callable[[], float]] = None, wall_clock: Optional[Callable[[], float]] = None,
                 resolver: Optional[Callable[[str, int], List[str]]] = None):
        self.connector_id = connector_id
        self.cfg = load_connector_config(connector_id)
        if self.cfg.get("kind") != "remote_rest":
            raise ConnectorError("NOT_REMOTE_CONNECTOR", "%s is not a remote_rest connector" % connector_id)
        self.transport = transport  # None means offline unless online=True passed explicitly
        self.sleep_fn = sleep_fn
        self.clock = clock
        self.wall_clock = wall_clock
        if resolver is not None:
            self.resolver = resolver
        elif transport is not None and hasattr(transport, "resolver"):
            self.resolver = transport.resolver
        else:
            self.resolver = None
        self.retry_policy = RetryPolicy(max_attempts=4, base_delay=0.5, max_delay=30.0, deadline_s=60.0)

    def normalize_query(self, query: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        q = dict(query or {})
        cid = self.connector_id
        allowed_extra = set(self.cfg.get("allowed_query_fields", []))
        unknown = sorted(set(q.keys()) - allowed_extra)
        if unknown:
            raise ConnectorError("UNKNOWN_QUERY_FIELD", "unsupported query fields for %s: %s" % (cid, unknown), {"fields": unknown})

        if cid == "source.stac.search":
            ep_in = q.get("endpoint", "element84_earth_search")
            if ep_in in STAC_ENDPOINT_PRESETS:
                url = STAC_ENDPOINT_PRESETS[ep_in]
            elif isinstance(ep_in, str) and ep_in.startswith("https://"):
                url = ep_in
            else:
                raise ConnectorError("STAC_UNKNOWN_ENDPOINT", "endpoint must be preset name %s or explicit https URL" % sorted(STAC_ENDPOINT_PRESETS))
            u_host = (urllib.parse.urlsplit(url).hostname or "").lower()
            if u_host not in [h.lower() for h in self.cfg["allowed_hosts"]]:
                raise ConnectorError("STAC_HOST_NOT_ALLOWED", "STAC endpoint host %s not in allowed_hosts" % u_host)
            if u_host == "earthengine-stac.storage.googleapis.com":
                raise ConnectorError("STAC_STATIC_CATALOG_NO_SEARCH", "GEE public STAC on storage.googleapis.com is a static catalog without POST /search")
            body: Dict[str, Any] = {}
            if "collections" in q:
                cols = q["collections"]
                if isinstance(cols, str):
                    cols = [cols]
                if not isinstance(cols, list) or not all(isinstance(c, str) for c in cols):
                    raise ConnectorError("STAC_INVALID_COLLECTIONS", "collections must be a list of strings")
                body["collections"] = cols
            dt = q.get("datetime")
            if dt is not None:
                if not isinstance(dt, str):
                    raise ConnectorError("STAC_INVALID_DATETIME", "datetime must be a string")
                if "/" in dt:
                    parts = dt.split("/")
                    if len(parts) != 2:
                        raise ConnectorError("STAC_INVALID_DATETIME", "datetime interval must have start/end")
                    expand = bool(q.get("expand_dates", False))
                    new_parts = []
                    for part in parts:
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", part):
                            if u_host == "planetarycomputer.microsoft.com" and not expand:
                                raise ConnectorError(
                                    "STAC_BARE_DATE_INTERVAL_REJECTED",
                                    "Planetary Computer STAC rejects bare YYYY-MM-DD intervals with HTTP 400; provide full RFC3339 or set expand_dates=true",
                                )
                            new_parts.append(part + "T00:00:00Z")
                        else:
                            if "T" not in part and part.lower() != "now":
                                raise ConnectorError("STAC_INVALID_DATETIME", "interval endpoint %r is neither RFC3339 datetime nor date" % part)
                            new_parts.append(part)
                    body["datetime"] = "/".join(new_parts)
                else:
                    if "T" not in dt and dt.lower() != "now":
                        raise ConnectorError("STAC_INVALID_DATETIME", "single datetime must be full RFC3339 with 'T'")
                    body["datetime"] = dt
            if "bbox" in q:
                bbox = q["bbox"]
                if not isinstance(bbox, list) or len(bbox) not in (4, 6) or not all(isinstance(x, (int, float)) for x in bbox):
                    raise ConnectorError("STAC_INVALID_BBOX", "bbox must be 4 or 6 numbers")
                if bbox[0] > bbox[2] or bbox[1] > bbox[3] or not (-180 <= bbox[0] <= 180 and -180 <= bbox[2] <= 180 and -90 <= bbox[1] <= 90 and -90 <= bbox[3] <= 90):
                    raise ConnectorError("STAC_INVALID_BBOX", "bbox coordinate order or lon/lat bounds invalid")
                body["bbox"] = bbox
            lim = int(q.get("limit", 10))
            if lim < 1 or lim > 1000:
                raise ConnectorError("STAC_INVALID_LIMIT", "limit must be between 1 and 1000")
            body["limit"] = lim
            if "ids" in q:
                ids = q["ids"] if isinstance(q["ids"], list) else [q["ids"]]
                body["ids"] = [str(i) for i in ids]
            return {
                "method": "POST", "url": url, "body": body, "params": {},
                "headers": {"Content-Type": "application/json", "Accept": "application/json"},
            }

        if cid == "source.ena.metadata":
            # ENA Portal search API uses read_run / read_study etc.; legacy "run" is rejected with HTTP 400 listing supported types.
            valid_results = ("analysis", "assembly", "coding", "noncoding", "sequence", "read_experiment", "read_run",
                             "sample", "analysis_study", "read_study", "study", "taxon", "tls_set", "tsa_set", "wgs_set")
            result_kind = q.get("result", "read_run")
            if not isinstance(result_kind, str) or result_kind not in valid_results:
                raise ConnectorError("ENA_INVALID_RESULT_KIND",
                                     f"result must be one of ENA Portal supported result types: {', '.join(valid_results)}", {"got": result_kind})
            query_str = q.get("query")
            if not isinstance(query_str, str) or not query_str.strip():
                raise ConnectorError("ENA_QUERY_REQUIRED", "ENA search requires non-empty 'query' string")
            fields = q.get("fields") or ["run_accession", "sample_accession", "study_accession", "tax_id", "scientific_name"]
            if isinstance(fields, list):
                fields_str = ",".join(fields)
            elif isinstance(fields, str):
                fields_str = fields
            else:
                raise ConnectorError("ENA_INVALID_FIELDS", "fields must be list or comma string")
            limit = q.get("limit", 0)
            if not isinstance(limit, int) or limit < 0:
                raise ConnectorError("ENA_INVALID_LIMIT", "limit must be integer >= 0 (0 = no limit in ENA Portal)")
            params = {"result": result_kind, "query": query_str, "fields": fields_str, "format": "json", "limit": limit}
            return {"method": "GET", "url": self.cfg["base_url"], "params": params, "body": None, "headers": {"Accept": "application/json"}}

        if cid == "source.mgnify.v2_catalog":
            resource = q.get("resource", "studies")
            if resource not in ("studies", "analyses", "runs", "samples", "biomes"):
                raise ConnectorError("MGNIFY_UNKNOWN_RESOURCE", "resource %r not in supported v2 resources" % resource)
            ps = int(q.get("page_size", 25))
            if ps < 1 or ps > 100:
                raise ConnectorError("MGNIFY_INVALID_PAGE_SIZE", "page_size must be 1..100")
            params: Dict[str, Any] = {"page_size": ps}
            extra = q.get("params") or {}
            if not isinstance(extra, dict):
                raise ConnectorError("MGNIFY_INVALID_PARAMS", "params must be object")
            for k, v in extra.items():
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", k) or not isinstance(v, (str, int, float, bool)):
                    raise ConnectorError("MGNIFY_INVALID_PARAM_KEY", "invalid extra query param %r" % k)
                params[k] = v
            url = self.cfg["base_url"].rstrip("/") + "/" + resource
            return {"method": "GET", "url": url, "params": params, "page_size": ps, "body": None, "headers": {"Accept": "application/json"}}

        if cid == "source.ncbi_sra.metadata":
            term = q.get("term")
            if not isinstance(term, str) or not term.strip():
                raise ConnectorError("NCBI_TERM_REQUIRED", "NCBI SRA metadata search requires non-empty 'term'")
            db = q.get("db", "sra")
            if db not in ("sra", "bioproject", "biosample"):
                raise ConnectorError("NCBI_UNKNOWN_DB", "db %r not in (sra, bioproject, biosample)" % db)
            ps = int(q.get("page_size", 100))
            if ps < 1 or ps > 500:
                raise ConnectorError("NCBI_INVALID_PAGE_SIZE", "page_size must be 1..500")
            max_ids = int(q.get("max_ids", 1000))
            if max_ids < 1:
                raise ConnectorError("NCBI_INVALID_MAX_IDS", "max_ids must be >= 1")
            email = q.get("email")  # Never fabricate email; only pass user-supplied value.
            if email is not None and (not isinstance(email, str) or "@" not in email or "example." in email.lower()):
                raise ConnectorError("NCBI_EMAIL_INVALID_OR_PLACEHOLDER", "provide real contact email explicitly or omit (never placeholder)")
            return {
                "db": db, "term": term, "page_size": ps, "max_ids": max_ids, "email": email,
                "max_pages": int(q.get("max_pages", 25)),
            }

        if cid == "source.openalex.works":
            if not any(k in q for k in ("search", "filter")):
                raise ConnectorError("OPENALEX_FILTER_OR_SEARCH_REQUIRED", "refuse unbounded OpenAlex pull: provide search or filter")
            pp = int(q.get("per_page", 25))
            if pp < 1 or pp > 200:
                raise ConnectorError("OPENALEX_INVALID_PER_PAGE", "per_page must be 1..200")
            params: Dict[str, Any] = {"per-page": pp}
            for k_src, k_dst in (("search", "search"), ("filter", "filter")):
                if k_src in q:
                    if not isinstance(q[k_src], str) or not q[k_src].strip():
                        raise ConnectorError("OPENALEX_INVALID_PARAM", "%s must be non-empty string" % k_src)
                    params[k_dst] = q[k_src]
            if "select" in q:
                sel = q["select"]
                params["select"] = ",".join(sel) if isinstance(sel, list) else str(sel)
            if "OPENALEX_API_KEY" in os.environ and os.environ.get("OPENALEX_API_KEY"):
                params["api_key"] = os.environ["OPENALEX_API_KEY"]
            return {"method": "GET", "url": self.cfg["base_url"], "params": params, "page_size": pp, "body": None,
                    "headers": {"Accept": "application/json"}}

        if cid == "source.crossref.works":
            if not any(k in q for k in ("query", "query.bibliographic", "filter")):
                raise ConnectorError("CROSSREF_QUERY_OR_FILTER_REQUIRED", "refuse unbounded Crossref pull: provide query, query.bibliographic or filter")
            rows = int(q.get("rows", 20))
            if rows < 1 or rows > 100:
                raise ConnectorError("CROSSREF_INVALID_ROWS", "rows must be 1..100")
            params = {"rows": rows}
            for k_src in ("query", "query.bibliographic", "filter", "select"):
                if k_src in q and q[k_src] is not None:
                    params[k_src] = q[k_src] if isinstance(q[k_src], str) else ",".join(q[k_src]) if k_src == "select" and isinstance(q[k_src], list) else q[k_src]
            return {"method": "GET", "url": self.cfg["base_url"], "params": params, "page_size": rows, "body": None,
                    "headers": {"Accept": "application/json"}}

        raise ConnectorError("CONNECTOR_NOT_IMPLEMENTED_IN_ENGINE", cid)

    def _http_json(self, method: str, url: str, headers: Dict[str, str], body_bytes: Optional[bytes]) -> Tuple[Any, Dict[str, Any], str]:
        try:
            assert_url_allowed(url, allowed_hosts=self.cfg["allowed_hosts"], resolver=self.resolver)
            resp = fetch_with_retry(
                self.transport, method, url, headers=headers, body=body_bytes,
                policy=self.retry_policy, sleep_fn=self.sleep_fn, clock=self.clock, wall_clock=self.wall_clock,
            )
            data = parse_json_strict(resp)
            return data, parse_rate_limit_headers(resp.headers), "ok"
        except SsrfError as exc:
            raise ConnectorError("SSRF_BLOCKED", "request blocked by SSRF guard: %s" % str(exc), {"ssrf_code": exc.code})
        except HttpFetchError as exc:
            raise ConnectorError(exc.code, str(exc), {"status": exc.status, "details": exc.details})
        except UpstreamPayloadError as exc:
            raise ConnectorError(exc.code, str(exc), exc.details)

    def fetch_snapshot(self, query: Optional[Dict[str, Any]] = None, max_pages: int = 10,
                       max_items: Optional[int] = None, online: bool = False) -> Dict[str, Any]:
        """Fetch metadata pages and return a schema-valid SourceSnapshot plus items.

        Offline safety: if self.transport is None, refuses unless online=True is explicitly passed.
        Never returns fabricated items on upstream error; page-1 hard errors raise ConnectorError,
        mid-pagination errors return partial results flagged partial_truncated=True.
        """
        is_fake = isinstance(self.transport, FakeTransport)
        if self.transport is None:
            if not online:
                raise ConnectorError("OFFLINE_MODE_TRANSPORT_NOT_PROVIDED",
                                     "connector refused network access: pass a transport for offline contract tests or explicitly set online=True")
            self.transport = UrllibTransport(allowed_hosts=self.cfg["allowed_hosts"], timeout_s=30.0)

        qnorm = self.normalize_query(query)
        qhash = canonical_sha256(query or {})
        rate_acc: Dict[str, Any] = {}
        errors: List[str] = []
        anomaly_flags: List[str] = []
        cursor_keys_seen: List[str] = []
        env: Dict[str, Any]
        cid = self.connector_id

        def track_rate(rinfo: Dict[str, Any]) -> None:
            for k, v in rinfo.items():
                rate_acc[k] = v

        try:
            if cid == "source.stac.search":
                url0 = qnorm["url"]
                allowed_hosts = list(self.cfg["allowed_hosts"])
                for extra_h in [urllib.parse.urlsplit(url0).hostname or ""]:
                    if extra_h and extra_h not in allowed_hosts:
                        allowed_hosts.append(extra_h)

                def request_stac(method: str, url: str, body: Optional[Dict[str, Any]], hdrs: Dict[str, str], page_idx: int) -> Any:
                    try:
                        assert_url_allowed(url, allowed_hosts=allowed_hosts, resolver=self.resolver)
                    except SsrfError as exc:
                        raise ConnectorError("SSRF_BLOCKED_NEXT_LINK", "STAC pagination URL blocked by SSRF guard: %s" % exc, {"ssrf_code": exc.code})
                    if isinstance(body, dict):
                        for bk in body.keys():
                            if str(bk) not in cursor_keys_seen:
                                cursor_keys_seen.append(str(bk))
                    payload, rl, _ = self._http_json(method, url, _strip_hop_headers(hdrs), json.dumps(body).encode("utf-8") if body is not None else None)
                    track_rate(rl)
                    return payload

                def validate_stac(payload: Any) -> None:
                    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "STAC response must be FeatureCollection object with 'features' list")

                env = paginate_stac_next(
                    qnorm["method"], url0, request_stac, initial_body=qnorm["body"],
                    initial_headers=qnorm["headers"], max_pages=max_pages, max_items=max_items,
                    validate_page=validate_stac,
                )
                strategy = "stac_next"
                key_items = env["items"]

            elif cid == "source.openalex.works":
                def req_oa(cursor: str, idx: int) -> Any:
                    p = dict(qnorm["params"])
                    p["cursor"] = cursor
                    u = _build_query_url(qnorm["url"], p)
                    payload, rl, _ = self._http_json("GET", u, qnorm["headers"], None)
                    track_rate(rl)
                    return payload

                def val_oa(p: Any) -> None:
                    if not isinstance(p, dict) or not isinstance(p.get("results"), list) or not isinstance(p.get("meta"), dict) or "next_cursor" not in p["meta"]:
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "OpenAlex response must contain results list and meta.next_cursor")

                env = paginate_cursor(
                    req_oa, lambda p: p["results"], lambda p: p["meta"]["next_cursor"],
                    key_fn=lambda it: it.get("id"), first_cursor="*", max_pages=max_pages,
                    max_items=max_items, validate_page=val_oa,
                )
                strategy = "cursor"
                key_items = env["items"]

            elif cid == "source.crossref.works":
                def req_cr(cursor: str, idx: int) -> Any:
                    p = dict(qnorm["params"])
                    p["cursor"] = cursor
                    u = _build_query_url(qnorm["url"], p)
                    payload, rl, _ = self._http_json("GET", u, qnorm["headers"], None)
                    track_rate(rl)
                    return payload

                def val_cr(p: Any) -> None:
                    if not isinstance(p, dict) or not isinstance(p.get("message"), dict) or not isinstance(p["message"].get("items"), list):
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "Crossref response must contain message.items list")

                env = paginate_cursor(
                    req_cr, lambda p: p["message"]["items"], lambda p: p["message"].get("next-cursor"),
                    key_fn=lambda it: (it.get("DOI") or "").lower() if isinstance(it, dict) else str(it),
                    first_cursor="*", max_pages=max_pages, max_items=max_items, validate_page=val_cr,
                )
                strategy = "cursor"
                key_items = env["items"]

            elif cid == "source.mgnify.v2_catalog":
                def req_mg(page_num: int, ps: int, idx: int) -> Any:
                    p = dict(qnorm["params"])
                    p["page"] = page_num
                    p["page_size"] = ps
                    u = _build_query_url(qnorm["url"], p)
                    payload, rl, _ = self._http_json("GET", u, qnorm["headers"], None)
                    track_rate(rl)
                    return payload

                def val_mg(p: Any) -> None:
                    if not isinstance(p, dict) or type(p.get("count")) is not int or not isinstance(p.get("items"), list):
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "MGnify v2 response must be {count: int, items: list}")

                env = paginate_page_count_items(
                    req_mg, lambda p: p["items"], lambda p: p["count"],
                    page_size=qnorm["page_size"], start_page=1, max_pages=max_pages,
                    max_items=max_items, key_fn=lambda it: str(it.get("accession") or it.get("id") or canonical_sha256(it)[:12]),
                    validate_page=val_mg,
                )
                strategy = "page_count_items"
                key_items = env["items"]
                for it in key_items:
                    feats = (it.get("features") or {}) if isinstance(it, dict) else {}
                    if isinstance(feats, dict) and feats.get("pipeline_versions") == []:
                        anomaly_flags.append("STUDY_WITH_EMPTY_PIPELINE_VERSIONS_PRESENT")

            elif cid == "source.ena.metadata":
                u = _build_query_url(qnorm["url"], qnorm["params"])
                payload, rl, _ = self._http_json("GET", u, qnorm["headers"], None)
                track_rate(rl)
                if not isinstance(payload, list) or any(not isinstance(x, dict) for x in payload):
                    raise ConnectorError("UPSTREAM_SCHEMA_MISMATCH", "ENA Portal JSON search must return array of objects")
                items = payload
                lim = int(qnorm["params"].get("limit", 0))
                tr = lim > 0 and len(items) >= lim
                env = {
                    "items": items, "pages_fetched": 1, "complete": not tr, "partial_truncated": tr,
                    "partial_truncated_marker": "PARTIAL_TRUNCATED" if tr else None,
                    "stop_reason": "LIMIT_BOUNDARY_HIT" if tr else "LIMIT_FULL_SINGLE_CALL",
                    "duplicate_primary_keys": 0, "errors": [], "upstream_health": "ok",
                    "cursor_or_page_debug": {"ena_limit_param": lim, "ena_limit_semantics": "0 means no limit in ENA Portal API"},
                }
                strategy = "limit_full"
                key_items = items
                qstr = str(qnorm["params"].get("query", ""))
                if re.search(r'accession\s*=\s*"[A-Z0-9]+"', qstr) and len(items) == 0:
                    anomaly_flags.append("EXACT_ACCESSION_QUERY_EMPTY_RESULT")

            elif cid == "source.ncbi_sra.metadata":
                base_eutils = self.cfg["base_url"].rstrip("/")
                ps = qnorm["page_size"]
                api_key = os.environ.get("NCBI_API_KEY") if os.environ.get("NCBI_API_KEY") else None

                def setup_hist() -> Dict[str, Any]:
                    ep = {
                        "db": qnorm["db"], "term": qnorm["term"], "usehistory": "y",
                        "retmode": "json", "retstart": 0, "retmax": min(ps, qnorm["max_ids"]),
                        "tool": "tanli_preset_analyst",
                    }
                    if qnorm.get("email"):
                        ep["email"] = qnorm["email"]
                    if api_key:
                        ep["api_key"] = api_key
                    u = _build_query_url(base_eutils + "/esearch.fcgi", ep)
                    payload, rl, _ = self._http_json("GET", u, {"Accept": "application/json"}, None)
                    track_rate(rl)
                    if not isinstance(payload, dict) or not isinstance(payload.get("esearchresult"), dict):
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "NCBI esearch missing esearchresult object")
                    es = payload["esearchresult"]
                    if "error" in es or "count" not in es:
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "NCBI esearch error or missing count", {"keys": sorted(es.keys())[:10]})
                    try:
                        cnt = int(es["count"])
                    except (TypeError, ValueError):
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "NCBI esearch count not integer")
                    we = es.get("webenv") or es.get("WebEnv")
                    qk = es.get("querykey") if es.get("querykey") is not None else es.get("QueryKey")
                    return {"count": cnt, "webenv": we, "query_key": qk}

                def fetch_sum(webenv: str, query_key: Any, retstart: int, retmax: int, idx: int) -> Any:
                    sp = {
                        "db": qnorm["db"], "retmode": "json", "WebEnv": webenv,
                        "query_key": str(query_key), "retstart": retstart, "retmax": retmax,
                        "tool": "tanli_preset_analyst",
                    }
                    if api_key:
                        sp["api_key"] = api_key
                    u = _build_query_url(base_eutils + "/esummary.fcgi", sp)
                    payload, rl, _ = self._http_json("GET", u, {"Accept": "application/json"}, None)
                    track_rate(rl)
                    return payload

                def val_sum(p: Any) -> None:
                    if not isinstance(p, dict) or not isinstance(p.get("result"), dict) or not isinstance(p["result"].get("uids"), list):
                        raise UpstreamPayloadError("UPSTREAM_SCHEMA_MISMATCH", "NCBI esummary result.uids missing")

                def items_sum(p: Any) -> List[Dict[str, Any]]:
                    res = p["result"]
                    out = []
                    for u in res["uids"]:
                        rec = res.get(u) or res.get(str(u)) or {}
                        if isinstance(rec, dict):
                            d = dict(rec)
                            d.setdefault("uid", str(u))
                            out.append(d)
                    return out

                env = paginate_entrez_history(
                    setup_hist, fetch_sum, items_sum, page_size=ps,
                    max_pages=min(max_pages, qnorm["max_pages"]), max_ids=qnorm["max_ids"],
                    key_fn=lambda it: str(it.get("uid") or it.get("accessionversion") or ""), validate_summary_page=val_sum,
                )
                strategy = "entrez_history"
                key_items = env["items"]
            else:
                raise ConnectorError("CONNECTOR_UNSUPPORTED_IN_ENGINE", cid)
        except ConnectorError as exc:
            raise ConnectorError(exc.code, str(exc), exc.details)
        except UpstreamPayloadError as exc:
            raise ConnectorError(exc.code, str(exc), exc.details)

        health = "offline_fixture" if is_fake else env.get("upstream_health", "ok")
        if env.get("partial_truncated"):
            health = "offline_fixture" if is_fake else "degraded"

        source_id = "qsrc:%s:%s" % (cid.split(".")[1], qhash[:16])
        snapshot = {
            "schema_version": "source-snapshot/v1",
            "snapshot_id": new_id("snap"),
            "source_id": source_id,
            "connector_id": cid,
            "retrieved_at": utc_now_iso(),
            "query_canonical_sha256": qhash,
            "request": {
                "query_normalized_keys": sorted((query or {}).keys()),
                "api_version": self.cfg.get("api_version", ""),
                "redistribution_policy_note": self.cfg.get("redistribution_policy", ""),
                "credentials_sent": sorted(k for k in qnorm.get("params", {}) if "api_key" in k.lower()),
            },
            "pagination": {
                "strategy": strategy,
                "pages_fetched": env["pages_fetched"],
                "complete": env["complete"],
                "stop_reason": env["stop_reason"],
            },
            "item_count": len(key_items),
            "duplicate_primary_keys": int(env.get("duplicate_primary_keys", 0)),
            "items_sha256": canonical_sha256(key_items),
            "payload_path": "items.json",
            "upstream_health": health,
            "partial_truncated": bool(env.get("partial_truncated", False)),
            "rate_limit_observed": rate_acc,
            "redistribution_policy": "respect_upstream_license_and_cite_source_doi_or_accession",
            "citation_or_doi": self.cfg.get("citation", ""),
        }
        assert_valid(snapshot, load_schema("source-snapshot-v1"), "source-snapshot-v1")
        return {
            "snapshot": snapshot,
            "items": key_items,
            "pagination_debug": {
                "partial_truncated_marker": env.get("partial_truncated_marker"),
                "cursor_body_keys_seen": cursor_keys_seen,
                "errors": env.get("errors", []),
                "anomaly_flags": sorted(set(anomaly_flags)),
                "cursor_or_page_debug": env.get("cursor_or_page_debug", {}),
            },
        }


def write_source_snapshot_bundle(out_dir: str, fetched: Dict[str, Any]) -> Dict[str, str]:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    items = fetched["items"]
    items_bytes = canonical_dumps(items).encode("utf-8")
    import hashlib
    assert hashlib.sha256(items_bytes).hexdigest() == fetched["snapshot"]["items_sha256"]
    (d / "items.json").write_bytes(items_bytes)
    snap_path = d / "source-snapshot.json"
    snap_path.write_text(json.dumps(fetched["snapshot"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta_path = d / "snapshot-diagnostics.json"
    meta_path.write_text(json.dumps(fetched.get("pagination_debug", {}), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"snapshot_json": str(snap_path), "items_json": str(d / "items.json"), "diagnostics_json": str(meta_path)}
