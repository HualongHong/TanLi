#!/usr/bin/env python3
"""Explicit-network live read-only health smoke for the 6 public REST connectors.

Writes preset-runner/outputs/goal_verification/upstream_health.json and always exits 0
after writing the report (upstream outages/HTTP blocks are recorded as degraded, never
used to fail offline test suites).
"""
from __future__ import annotations

import concurrent.futures
import json
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve()
REPO_ROOT = SCRIPT.parents[2]
SKILL_SRC = REPO_ROOT / "skills" / "tanli-preset-analyst" / "src"
if str(SKILL_SRC) not in sys.path:
    sys.path.insert(0, str(SKILL_SRC))

from connectors_impl import ConnectorError, REMOTE_CONNECTOR_IDS, RemoteConnector, load_connector_config  # noqa: E402
from http_transport import HttpFetchError, RetryPolicy, UpstreamPayloadError, UrllibTransport  # noqa: E402

DEFAULT_QUERIES = {
    "source.stac.search": {
        "endpoint": "element84_earth_search",
        "collections": ["sentinel-2-l2a"],
        "datetime": "2024-01-01T00:00:00Z/2024-01-08T00:00:00Z",
        "bbox": [116.0, 39.5, 116.5, 40.0],
        "limit": 2,
    },
    "source.ena.metadata": {
        "result": "read_run",
        "query": "tax_eq(9606)",
        "fields": ["run_accession", "study_accession", "tax_id"],
        "limit": 2,
    },
    "source.mgnify.v2_catalog": {
        "resource": "studies",
        "page_size": 2,
    },
    "source.ncbi_sra.metadata": {
        "term": "human[Organism]",
        "db": "sra",
        "page_size": 2,
        "max_ids": 2,
        "max_pages": 1,
    },
    "source.openalex.works": {
        "search": "metabolomics",
        "per_page": 2,
        "select": "id,doi,title,publication_year",
    },
    "source.crossref.works": {
        "query": "metabolomics",
        "rows": 2,
        "select": "DOI,title,type",
    },
}


def probe_one(cid: str, query_override=None) -> dict:
    t0 = time.monotonic()
    q = dict(query_override if query_override is not None else DEFAULT_QUERIES[cid])
    cfg = load_connector_config(cid)
    transport = UrllibTransport(allowed_hosts=cfg.get("allowed_hosts"), timeout_s=15.0, max_bytes=8 * 1024 * 1024)
    rc = RemoteConnector(cid, transport=transport)
    rc.retry_policy = RetryPolicy(max_attempts=2, base_delay=0.4, max_delay=2.0, deadline_s=22.0, max_total_sleep_s=4.0)

    rec = {
        "connector_id": cid,
        "adapter_ok": False,
        "upstream_status": "error",
        "item_count": 0,
        "partial_truncated": False,
        "latency_s": 0.0,
        "error_summary": "",
    }
    try:
        fetched = rc.fetch_snapshot(q, max_pages=1, max_items=2, online=True)
        items = fetched.get("items") or []
        snap = fetched.get("snapshot") or {}
        rec["item_count"] = len(items)
        rec["partial_truncated"] = bool(snap.get("partial_truncated", False))
        rec["adapter_ok"] = True
        if items:
            rec["upstream_status"] = "ok"
            rec["error_summary"] = ""
        else:
            rec["upstream_status"] = "degraded"
            rec["error_summary"] = "upstream returned 0 metadata items in small smoke query (recorded degraded, not treated as adapter crash)"
    except ConnectorError as exc:
        rec["adapter_ok"] = True
        rec["upstream_status"] = "degraded"
        rec["error_summary"] = f"{exc.code}: {str(exc)[:240]}"
        rec["partial_truncated"] = bool((getattr(exc, "details", None) or {}).get("partial_truncated", False))
    except (HttpFetchError, UpstreamPayloadError) as exc:
        rec["adapter_ok"] = True
        rec["upstream_status"] = "degraded"
        rec["error_summary"] = f"{getattr(exc, 'code', type(exc).__name__)}: {str(exc)[:240]}"
    except Exception as exc:
        import traceback
        rec["adapter_ok"] = False
        rec["upstream_status"] = "error"
        rec["error_summary"] = f"unexpected adapter exception {type(exc).__name__}: {str(exc)[:200]} | tail={traceback.format_exc()[-300:]}"
    rec["latency_s"] = round(time.monotonic() - t0, 3)
    return rec


def main() -> int:
    out_path = REPO_ROOT / "preset-runner" / "outputs" / "goal_verification" / "upstream_health.json"
    if len(sys.argv) > 1:
        out_path = Path(sys.argv[1]).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    connectors_out = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(probe_one, cid): cid for cid in REMOTE_CONNECTOR_IDS}
        for fut in concurrent.futures.as_completed(futs, timeout=90):
            try:
                connectors_out.append(fut.result(timeout=30))
            except Exception as exc:
                connectors_out.append({
                    "connector_id": futs[fut], "adapter_ok": False, "upstream_status": "error",
                    "item_count": 0, "partial_truncated": False, "latency_s": round(time.monotonic() - t0, 3),
                    "error_summary": f"future timeout/exception: {type(exc).__name__}: {str(exc)[:200]}",
                })
    connectors_out.sort(key=lambda r: r["connector_id"])
    doc = {
        "generated_at_unix": round(time.time(), 3),
        "mode": "explicit_online_read_only_small_metadata_queries",
        "elapsed_s": round(time.monotonic() - t0, 3),
        "connectors": connectors_out,
        "n_connectors": len(connectors_out),
        "all_adapters_ok": all(c["adapter_ok"] for c in connectors_out),
        "summary_counts": {
            "ok": sum(1 for c in connectors_out if c["upstream_status"] == "ok"),
            "degraded": sum(1 for c in connectors_out if c["upstream_status"] == "degraded"),
            "error": sum(1 for c in connectors_out if c["upstream_status"] == "error"),
        },
    }
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(doc, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
