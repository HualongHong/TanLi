from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from canonical import canonical_dumps, canonical_sha256, utc_now_iso, verify_self_hash, with_self_hash
from contracts import assert_valid, load_schema
from decisions import compute_plan_hash
from fingerprint import sha256_file


class ImportRejection(RuntimeError):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _safe_relpath(rel: str) -> Path:
    if not isinstance(rel, str) or not rel or "\\" in rel or rel.startswith("/"):
        raise ImportRejection("UNSAFE_RESULT_RELATIVE_PATH", "unsafe relative output path: %r" % (rel,))
    p = Path(rel)
    if ".." in p.parts:
        raise ImportRejection("UNSAFE_RESULT_RELATIVE_PATH", "parent traversal in result path: %r" % rel)
    return p


def _locate_output_file(result_dir: Path, entry_path: str) -> Path:
    p = Path(entry_path)
    cand = p if p.is_absolute() else (result_dir / p)
    cand = cand.resolve()
    try:
        cand.relative_to(result_dir.resolve())
    except ValueError:
        raise ImportRejection("RESULT_PATH_OUTSIDE_RESULT_DIR", "result output path points outside result dir: %s" % entry_path)
    return cand


def import_results(plan_path: str, result_dir: str, store_dir: Optional[str] = None,
                   destination_dir: Optional[str] = None) -> Dict[str, Any]:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    if compute_plan_hash(plan) != plan.get("plan_sha256"):
        raise ImportRejection("PLAN_SELF_HASH_INVALID", "plan on disk fails plan_sha256 recomputation (plan tampered)")
    rdir = Path(result_dir).resolve()
    rr_p = rdir / "run-result.json"
    rm_p = rdir / "run-manifest.json"
    if not rr_p.is_file() or not rm_p.is_file():
        raise ImportRejection("RESULT_FILES_MISSING", "result_dir must contain run-result.json and run-manifest.json")

    rr = json.loads(rr_p.read_text(encoding="utf-8"))
    rm = json.loads(rm_p.read_text(encoding="utf-8"))

    assert_valid(rr, load_schema("run-result-v1"), "run-result-v1")

    if rr.get("plan_sha256") != plan["plan_sha256"] or rm.get("plan_sha256") != plan["plan_sha256"]:
        raise ImportRejection("PLAN_HASH_MISMATCH", "result/manifest plan_sha256 differs from approved plan plan_sha256",
                              {"expected": plan["plan_sha256"], "run_result": rr.get("plan_sha256"), "manifest": rm.get("plan_sha256")})
    if rr.get("run_id") != plan["run_id"] or rm.get("run_id") != plan["run_id"]:
        raise ImportRejection("RUN_ID_MISMATCH", "run_id in result or manifest does not match plan run_id (cross-plan mixture)")
    if "result_sha256" in rr and not verify_self_hash(rr, "result_sha256"):
        raise ImportRejection("RESULT_SELF_HASH_INVALID", "run-result.json result_sha256 self-hash mismatch")
    if "manifest_sha256" in rm and not verify_self_hash(rm, "manifest_sha256"):
        raise ImportRejection("MANIFEST_SELF_HASH_INVALID", "run-manifest.json manifest_sha256 self-hash mismatch")

    expected_in = plan.get("input_hashes") or {}
    actual_in = rm.get("input_hashes") or {}
    if actual_in != expected_in:
        raise ImportRejection("INPUT_HASH_SET_MISMATCH", "manifest input_hashes do not match plan input_hashes (foreign input mixture)",
                              {"expected": expected_in, "actual": actual_in})

    manifest_files = rm.get("files")
    if not isinstance(manifest_files, list):
        raise ImportRejection("MANIFEST_FILES_INVALID", "run-manifest.json files must be a list")

    verified_count = 0
    rel_by_sha: Dict[str, str] = {}
    for f in manifest_files:
        if not isinstance(f, dict) or "rel_path" not in f or "sha256" not in f:
            raise ImportRejection("MANIFEST_FILES_INVALID", "each manifest file entry needs rel_path and sha256")
        rel_p = _safe_relpath(f["rel_path"])
        abs_p = (rdir / rel_p).resolve()
        try:
            abs_p.relative_to(rdir)
        except ValueError:
            raise ImportRejection("RESULT_PATH_OUTSIDE_RESULT_DIR", "manifest entry escapes result dir: %s" % f["rel_path"])
        if not abs_p.is_file():
            raise ImportRejection("OUTPUT_FILE_MISSING", "manifest-listed output file missing: %s" % f["rel_path"])
        got_sha = sha256_file(str(abs_p))
        got_size = abs_p.stat().st_size
        if got_sha != f["sha256"] or ("size_bytes" in f and got_size != f["size_bytes"]):
            raise ImportRejection("OUTPUT_HASH_MISMATCH", "output file bytes do not match manifest sha256/size: %s" % f["rel_path"])
        rel_by_sha[got_sha] = f["rel_path"]
        verified_count += 1

    for out_entry in rr.get("outputs", []):
        osha = out_entry.get("sha256")
        if osha not in rel_by_sha:
            raise ImportRejection("RESULT_OUTPUT_NOT_IN_MANIFEST",
                                  "run-result outputs entry not backed by verified manifest file hash (possible cross-plan mixture)",
                                  {"name": out_entry.get("name"), "sha256": osha})

    target_dir: Optional[Path] = None
    if destination_dir:
        target_dir = Path(destination_dir).resolve() / ("imported_" + plan["run_id"])
        if target_dir.exists():
            raise ImportRejection("IMPORT_DESTINATION_EXISTS", "import destination already exists (refuse overwrite): %s" % target_dir)
        shutil.copytree(str(rdir), str(target_dir))
    elif store_dir:
        store_imp = Path(store_dir).resolve() / "imports"
        store_imp.mkdir(parents=True, exist_ok=True)
        target_dir = store_imp / plan["run_id"]
        if target_dir.exists():
            raise ImportRejection("IMPORT_DESTINATION_EXISTS", "run_id already imported into store (immutable imports)", {"path": str(target_dir)})
        shutil.copytree(str(rdir), str(target_dir))

    receipt = with_self_hash({
        "schema_version": "import-receipt/v1",
        "run_id": plan["run_id"],
        "plan_id": plan["plan_id"],
        "plan_sha256": plan["plan_sha256"],
        "files_verified": verified_count,
        "imported_to": str(target_dir) if target_dir else None,
        "imported_at": utc_now_iso(),
        "status": rr.get("status"),
    }, "receipt_sha256")

    if target_dir:
        (target_dir / "import-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "run_id": plan["run_id"],
        "plan_sha256": plan["plan_sha256"],
        "files_verified": verified_count,
        "imported_to": str(target_dir) if target_dir else None,
        "receipt": receipt,
    }
