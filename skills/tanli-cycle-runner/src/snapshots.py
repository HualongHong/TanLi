"""snapshots：不可变快照纪律（DESIGN §2.4-8 / §5 #12）。

快照只增不改：同 snapshot_id 已存在即拒绝；content_sha256 覆盖 payload 与
source_state_hash，原地修改必然导致 verify 失败。验收/报告只准引用同一 state hash。
"""
from __future__ import annotations

import json
from pathlib import Path

from common import canonical_json, now_iso, sha256_text


class SnapshotError(Exception):
    pass


def snapshot_content_hash(payload: dict, source_state_hash: str) -> str:
    return sha256_text(canonical_json({
        "payload": payload, "source_state_hash": source_state_hash}))


class SnapshotStore:
    def __init__(self, dir_path):
        self.dir = Path(dir_path)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, snapshot_id: str) -> Path:
        if not snapshot_id or "/" in snapshot_id or ".." in snapshot_id:
            raise SnapshotError("非法 snapshot_id: %r" % snapshot_id)
        return self.dir / ("%s.json" % snapshot_id)

    def create(self, snapshot_id: str, payload: dict, *, source_state_hash: str,
               timepoint, created_at: str = None) -> dict:
        """创建快照；已存在则拒绝（不可覆盖 = 不可悄悄改写历史）。"""
        p = self._path(snapshot_id)
        if p.exists():
            raise SnapshotError("snapshot %s 已存在，快照只增不改" % snapshot_id)
        record = {
            "snapshot_id": snapshot_id,
            "timepoint": timepoint,
            "source_state_hash": source_state_hash,
            "payload": payload,
            "content_sha256": snapshot_content_hash(payload, source_state_hash),
            "created_at": created_at or now_iso(),
        }
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
        return record

    def get(self, snapshot_id: str) -> dict:
        p = self._path(snapshot_id)
        if not p.exists():
            raise SnapshotError("snapshot %s 不存在" % snapshot_id)
        return json.loads(p.read_text(encoding="utf-8"))

    def verify(self, snapshot_id: str) -> list:
        """重算内容哈希；被原地修改或 state hash 被替换都会失败。"""
        record = self.get(snapshot_id)
        want = snapshot_content_hash(record["payload"], record["source_state_hash"])
        if want != record["content_sha256"]:
            return ["snapshot-tampered:%s（content_sha256 与内容不符）" % snapshot_id]
        return []

    def list_ids(self) -> list:
        return sorted(p.stem for p in self.dir.glob("*.json"))
