from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Tuple

from canonical import canonical_sha256, new_id, utc_now_iso, verify_self_hash, with_self_hash

try:
    import fcntl
except ImportError:  # Windows 等非 POSIX：退化为无锁（O_APPEND 仍保证单行写入原子）
    fcntl = None


PLAN_HASH_FIELDS = (
    "schema_version", "preset_id", "preset_version", "parameters", "resolved_params",
    "input_hashes", "environment_locks", "dag", "human_gates_required", "decisions",
    "provenance_policy",
)

# 进程内互斥：同一进程多线程并发审批时，与跨进程 flock 叠加保证链不重算竞态
_local_append_lock = threading.Lock()


def compute_plan_hash(plan: Dict[str, Any]) -> str:
    body = {k: plan[k] for k in PLAN_HASH_FIELDS if k in plan}
    return canonical_sha256(body)


def _lock_ledger(f) -> None:
    if fcntl is not None:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)


def _unlock_ledger(f) -> None:
    if fcntl is not None:
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def append_decision(ledger_path: str, decision: Dict[str, Any]) -> Dict[str, Any]:
    p = Path(ledger_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with _local_append_lock:
        # 锁内重读-校验-追加：避免并发审批各自基于旧链尾计算 prev_record_sha256 造成链分叉
        with p.open("a+", encoding="utf-8") as f:
            _lock_ledger(f)
            try:
                f.seek(0)
                records, ok, err = _verify_chain_text(f.read())
                if not ok:
                    raise ValueError("ledger chain broken: %s" % err)
                prev_hash = records[-1]["record_sha256"] if records else "GENESIS"
                rec = dict(decision)
                rec.setdefault("schema_version", "human-decision/v1")
                rec.setdefault("decision_id", new_id("dec"))
                rec.setdefault("decided_at", utc_now_iso())
                rec["prev_record_sha256"] = prev_hash
                rec = with_self_hash(rec, "record_sha256")
                line = json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
                f.seek(0, os.SEEK_END)
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
            finally:
                _unlock_ledger(f)
    return rec


def _verify_chain_text(text: str) -> Tuple[List[Dict[str, Any]], bool, str]:
    records: List[Dict[str, Any]] = []
    prev = "GENESIS"
    for i, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            return records, False, "line %d not valid JSON: %s" % (i + 1, exc)
        if not isinstance(rec, dict):
            return records, False, "line %d is not an object" % (i + 1)
        if rec.get("prev_record_sha256") != prev:
            return records, False, "line %d prev_record_sha256 mismatch (tamper detected)" % (i + 1)
        if not verify_self_hash(rec, "record_sha256"):
            return records, False, "line %d record_sha256 mismatch (tamper detected)" % (i + 1)
        prev = rec["record_sha256"]
        records.append(rec)
    return records, True, ""


def load_and_verify_chain(ledger_path: str) -> Tuple[List[Dict[str, Any]], bool, str]:
    p = Path(ledger_path)
    if not p.exists():
        return [], True, ""
    return _verify_chain_text(p.read_text(encoding="utf-8"))


def evaluate_gate_approvals(records: List[Dict[str, Any]], plan_sha256: str, gates: List[str],
                           run_id: str = None) -> Dict[str, Any]:
    per_gate: Dict[str, Any] = {}
    missing: List[str] = []
    unapproved: List[str] = []
    for gate in gates:
        rel = [r for r in records if r.get("gate") == gate and r.get("plan_sha256") == plan_sha256
               and (run_id is None or r.get("run_id") in (None, run_id))]
        if not rel:
            missing.append(gate)
            per_gate[gate] = {"approved": False, "reason": "missing"}
            continue
        last = rel[-1]
        ok = (last.get("choice") == "approve" and bool(last.get("selected_option_id")))
        per_gate[gate] = {
            "approved": ok,
            "decision_id": last.get("decision_id"),
            "selected_option_id": last.get("selected_option_id"),
            "choice": last.get("choice"),
        }
        if not ok:
            unapproved.append(gate)
    return {
        "ok": not missing and not unapproved,
        "missing_gates": missing,
        "unapproved_gates": unapproved,
        "per_gate": per_gate,
    }
