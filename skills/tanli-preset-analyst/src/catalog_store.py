from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from canonical import canonical_dumps

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS datasets (
    dataset_id TEXT PRIMARY KEY,
    manifest_sha256 TEXT NOT NULL,
    path TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    connector_id TEXT NOT NULL,
    items_sha256 TEXT NOT NULL,
    item_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    tombstoned INTEGER NOT NULL DEFAULT 0,
    cas_path TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    plan_id TEXT,
    plan_sha256 TEXT,
    preset_id TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    evidence_dir TEXT,
    evolution_version TEXT
);
CREATE TABLE IF NOT EXISTS run_inputs (
    run_id TEXT NOT NULL,
    input_ref TEXT NOT NULL,
    ref_type TEXT NOT NULL,
    PRIMARY KEY (run_id, input_ref)
);
CREATE TABLE IF NOT EXISTS tombstones (
    target_id TEXT PRIMARY KEY,
    reason_zh TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class CatalogStoreError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _connect(store_dir: str) -> sqlite3.Connection:
    d = Path(store_dir)
    d.mkdir(parents=True, exist_ok=True)
    db_path = d / "catalog.sqlite3"
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA_SQL)
    conn.commit()
    return conn


def put_cas_bytes(store_dir: str, data: bytes) -> str:
    h = hashlib.sha256(data).hexdigest()
    d = Path(store_dir) / "cas" / h[:2]
    d.mkdir(parents=True, exist_ok=True)
    target = d / h
    if not target.exists():
        tmp = d / (".tmp-%s-%d" % (h, os.getpid()))
        with tmp.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(str(tmp), str(target))
    return str(target)


def register_dataset(store_dir: str, manifest: Dict[str, Any], path: Optional[str] = None) -> str:
    msha = canonical_sha256(manifest)
    conn = _connect(store_dir)
    try:
        row = conn.execute("SELECT manifest_sha256 FROM datasets WHERE dataset_id=?", (manifest["dataset_id"],)).fetchone()
        if row and row[0] != msha:
            raise CatalogStoreError("IMMUTABLE_DATASET_CONFLICT", "dataset_id already registered with different content hash")
        conn.execute(
            "INSERT OR REPLACE INTO datasets(dataset_id, manifest_sha256, path, created_at) VALUES(?,?,?,?)",
            (manifest["dataset_id"], msha, path, manifest.get("created_at", "")),
        )
        conn.commit()
    finally:
        conn.close()
    return msha


def register_snapshot(store_dir: str, snapshot: Dict[str, Any], items: List[Any]) -> str:
    items_sha = hashlib.sha256(canonical_dumps(items).encode("utf-8")).hexdigest()
    if items_sha != snapshot.get("items_sha256"):
        raise CatalogStoreError("SNAPSHOT_ITEMS_HASH_MISMATCH", "items hash differs from snapshot.items_sha256")
    conn = _connect(store_dir)
    try:
        row = conn.execute("SELECT items_sha256 FROM snapshots WHERE snapshot_id=?", (snapshot["snapshot_id"],)).fetchone()
        if row and row[0] != items_sha:
            raise CatalogStoreError("IMMUTABLE_SNAPSHOT_CONFLICT", "snapshot_id already exists with different items hash")
        cas_path = put_cas_bytes(store_dir, canonical_dumps(items).encode("utf-8"))
        conn.execute(
            "INSERT OR REPLACE INTO snapshots(snapshot_id, source_id, connector_id, items_sha256, item_count, created_at, tombstoned, cas_path) VALUES(?,?,?,?,?,?,COALESCE((SELECT tombstoned FROM snapshots WHERE snapshot_id=?),0),?)",
            (snapshot["snapshot_id"], snapshot["source_id"], snapshot["connector_id"], items_sha, snapshot["item_count"],
             snapshot["retrieved_at"], snapshot["snapshot_id"], cas_path),
        )
        conn.commit()
        return cas_path
    finally:
        conn.close()


def get_snapshot(store_dir: str, snapshot_id: str) -> Optional[Dict[str, Any]]:
    conn = _connect(store_dir)
    try:
        row = conn.execute(
            "SELECT snapshot_id, source_id, connector_id, items_sha256, item_count, created_at, tombstoned, cas_path FROM snapshots WHERE snapshot_id=?",
            (snapshot_id,),
        ).fetchone()
        if not row:
            return None
        items = None
        if row[7] and Path(row[7]).is_file():
            items = json.loads(Path(row[7]).read_text(encoding="utf-8"))
        return {
            "snapshot_id": row[0], "source_id": row[1], "connector_id": row[2],
            "items_sha256": row[3], "item_count": row[4], "created_at": row[5],
            "tombstoned": bool(row[6]), "cas_path": row[7], "items": items,
        }
    finally:
        conn.close()


def register_run(store_dir: str, run_id: str, preset_id: str, status: str, created_at: str,
                 input_refs: Optional[List[str]] = None, input_types: Optional[List[str]] = None,
                 plan_id: Optional[str] = None, plan_sha256: Optional[str] = None,
                 evidence_dir: Optional[str] = None, evolution_version: Optional[str] = None) -> None:
    conn = _connect(store_dir)
    try:
        row = conn.execute("SELECT plan_sha256 FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row and row[0] and plan_sha256 and row[0] != plan_sha256:
            raise CatalogStoreError("IMMUTABLE_RUN_CONFLICT", "run_id already exists with different plan_sha256")
        conn.execute(
            "INSERT OR REPLACE INTO runs(run_id, plan_id, plan_sha256, preset_id, status, created_at, evidence_dir, evolution_version) VALUES(?,?,?,?,?,?,?,?)",
            (run_id, plan_id, plan_sha256, preset_id, status, created_at, evidence_dir, evolution_version),
        )
        refs = list(input_refs or [])
        types = list(input_types or (["unknown"] * len(refs)))
        for r, t in zip(refs, types):
            conn.execute("INSERT OR IGNORE INTO run_inputs(run_id, input_ref, ref_type) VALUES(?,?,?)", (run_id, r, t))
        conn.commit()
    finally:
        conn.close()


def query_impacted_runs(store_dir: str, seed_ids: Iterable[str]) -> List[str]:
    """BFS over run lineage: finds direct consumers of seed datasets/snapshots and all transitive downstream runs."""
    conn = _connect(store_dir)
    try:
        frontier = set(seed_ids)
        seen_nodes = set(frontier)
        impacted_runs = set()
        while frontier:
            placeholders = ",".join("?" for _ in frontier)
            rows = conn.execute("SELECT run_id FROM run_inputs WHERE input_ref IN (%s)" % placeholders, tuple(frontier)).fetchall()
            next_frontier = set()
            for (rid,) in rows:
                impacted_runs.add(rid)
                if rid not in seen_nodes:
                    seen_nodes.add(rid)
                    next_frontier.add(rid)
            frontier = next_frontier
        return sorted(impacted_runs)
    finally:
        conn.close()


def query_runs_for_evolution_version(store_dir: str, version_id: str) -> List[str]:
    conn = _connect(store_dir)
    try:
        direct = [r[0] for r in conn.execute("SELECT run_id FROM runs WHERE evolution_version=?", (version_id,)).fetchall()]
    finally:
        conn.close()
    impacted = set(direct).union(query_impacted_runs(store_dir, direct))
    return sorted(impacted)


def add_tombstone(store_dir: str, target_id: str, reason_zh: str, created_at: str) -> Dict[str, Any]:
    conn = _connect(store_dir)
    try:
        conn.execute("INSERT OR REPLACE INTO tombstones(target_id, reason_zh, created_at) VALUES(?,?,?)", (target_id, reason_zh, created_at))
        conn.execute("UPDATE snapshots SET tombstoned=1 WHERE snapshot_id=?", (target_id,))
        conn.commit()
    finally:
        conn.close()
    impacted = query_impacted_runs(store_dir, [target_id])
    return {"tombstone_target": target_id, "reason_zh": reason_zh, "impacted_run_ids": impacted}
