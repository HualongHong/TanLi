from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from canonical import canonical_sha256, new_id, utc_now_iso
from contracts import assert_valid, load_schema
from fingerprint import build_file_manifest, is_secret_filename, sha256_file
from http_transport import redact_url


def run_local_dropzone(query: Dict[str, Any]) -> Dict[str, Any]:
    q = dict(query or {})
    directory = q.get("directory")
    if not directory:
        raise ValueError("local_dropzone requires 'directory'")
    role_map = q.get("role_map") or {}
    recursive = bool(q.get("recursive", False))
    fm = build_file_manifest(directory, role_map=role_map, recursive=recursive)
    if not fm["files"]:
        raise ValueError("no regular non-secret files found in dropzone directory: %s" % directory)
    modality = q.get("modality", "tabular_stats")
    classification = q.get("classification", "internal")
    manifest = {
        "schema_version": "dataset-manifest/v1",
        "dataset_id": new_id("ds"),
        "created_at": utc_now_iso(),
        "modality": modality,
        "classification": classification,
        "files": fm["files"],
        "files_manifest_sha256": fm["files_manifest_sha256"],
        "redistribution_policy": q.get("redistribution_policy", "unknown"),
        "license_spdx": q.get("license_spdx", "NOASSERTION"),
        "metadata": {
            "source_kind": "local_dropzone",
            "recursive": recursive,
            "skipped_secret_count": fm["skipped_secret_count"],
            "skipped_symlinks": fm["skipped_symlinks"],
        },
    }
    assert_valid(manifest, load_schema("dataset-manifest-v1"), "dataset-manifest-v1")
    return {"adapter_id": "source.local_dropzone", "manifest": manifest, "skipped_secret_count": fm["skipped_secret_count"]}


def _load_records(query: Dict[str, Any]) -> List[Dict[str, Any]]:
    if "records" in query:
        recs = query["records"]
        if not isinstance(recs, list) or any(not isinstance(r, dict) for r in recs):
            raise ValueError("records must be list of objects")
        return [dict(r) for r in recs]
    mp = query.get("manifest_path")
    if not mp:
        raise ValueError("manual_manifest_import requires manifest_path or records")
    p = Path(mp)
    if not p.is_file():
        raise FileNotFoundError("manual manifest not found: %s" % mp)
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "records" in data:
            data = data["records"]
        if not isinstance(data, list):
            raise ValueError("JSON manual manifest must be a list or {records: [...]}")
        return [dict(r) for r in data]
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        return [dict(r) for r in csv.DictReader(f)]


def run_manual_manifest_import(query: Dict[str, Any]) -> Dict[str, Any]:
    q = dict(query or {})
    raw_records = _load_records(q)
    base_dir = Path(q.get("base_dir") or (Path(q["manifest_path"]).resolve().parent if q.get("manifest_path") else "."))
    doi_re = re.compile(r"^10\.\d{4,9}/\S+$")
    records_out: List[Dict[str, Any]] = []
    local_files: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for idx, rec in enumerate(raw_records):
        fname = rec.get("filename") or rec.get("file") or (Path(rec["local_path"]).name if rec.get("local_path") else "")
        local_path = rec.get("local_path") or (str(base_dir / fname) if fname else None)
        src_url = rec.get("source_url") or rec.get("url")
        doi = rec.get("doi") or None
        doi_ok = bool(doi and doi_re.match(str(doi)))
        if doi and not doi_ok:
            warnings.append("INVALID_DOI_SYNTAX_AT_RECORD_%d" % (idx + 1))
        local_present = bool(local_path and Path(local_path).is_file())
        local_sha = sha256_file(local_path) if local_present else None
        exp_sha = rec.get("expected_sha256") or rec.get("sha256")
        if exp_sha and local_present and str(exp_sha).lower() != local_sha:
            raise ValueError("CHECKSUM_MISMATCH: user expected_sha256 does not match local file for %s" % fname)
        if not src_url and not doi and not local_present:
            warnings.append("NO_SOURCE_LOCATOR_AT_RECORD_%d" % (idx + 1))
        role = rec.get("role", "raw")
        if role not in ("raw", "metadata", "manifest", "reference", "derived", "model", "other"):
            role = "other"
        if local_present:
            rel_name = Path(fname or local_path).name
            local_files.append({
                "path": "local/%s" % rel_name,
                "sha256": local_sha,
                "size_bytes": Path(local_path).stat().st_size,
                "role": role,
            })
        records_out.append({
            "sample_id": rec.get("sample_id") or ("row_%d" % (idx + 1)),
            "filename": fname,
            "local_path": local_path if local_present else None,
            "local_file_present": local_present,
            "local_sha256": local_sha,
            "provenance_origin": "user_reported_manual_download",
            "api_verified": False,
            "reported_source_url_redacted": redact_url(src_url) if src_url else None,
            "reported_doi": doi,
            "doi_syntax_valid": doi_ok if doi else None,
            "verification_status": "local_hash_verified_source_url_user_reported" if local_present else "user_reported_only_no_local_file",
        })

    manifest = None
    if local_files:
        manifest = {
            "schema_version": "dataset-manifest/v1",
            "dataset_id": new_id("ds"),
            "created_at": utc_now_iso(),
            "modality": q.get("modality", "tabular_stats"),
            "classification": q.get("classification", "internal"),
            "files": local_files,
            "files_manifest_sha256": canonical_sha256(local_files),
            "redistribution_policy": q.get("redistribution_policy", "unknown"),
            "license_spdx": q.get("license_spdx", "NOASSERTION"),
            "metadata": {
                "source_kind": "manual_manifest_import",
                "provenance_origin": "user_reported_manual_download",
                "api_verified": False,
            },
        }
        assert_valid(manifest, load_schema("dataset-manifest-v1"), "dataset-manifest-v1")

    return {
        "adapter_id": "source.manual_manifest_import",
        "manifest": manifest,
        "records": records_out,
        "warnings": warnings,
        "provenance_origin": "user_reported_manual_download",
        "api_verified": False,
    }


def run_isa_metadata_adapter(directory: str) -> Dict[str, Any]:
    from isa_tab import parse_isa_tab_dir
    graph = parse_isa_tab_dir(directory)
    return {"adapter_kind": "isa_tab_graph", "graph": graph}
