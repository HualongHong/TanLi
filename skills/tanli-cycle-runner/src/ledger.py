"""ledger：append-only 事件台账。

事实源唯一写路径：事件带单调 event_id、prev_hash/event_hash 哈希链，批次写入
走事务（锁 + 临时文件 + fsync + 原子替换），崩溃后可恢复（recover 截断到最后一
条完整事件）。更正只能通过新事件的 supersedes / correction_of，不提供修改 API。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from common import canonical_json, now_iso, sha256_text

GENESIS_HASH = "0" * 64
STALE_LOCK_SECONDS = 300


def now_epoch() -> float:
    return time.time()


class LedgerError(Exception):
    pass


class LedgerLocked(LedgerError):
    pass


def _event_hash(event: dict, prev_hash: str) -> str:
    body = {k: v for k, v in event.items() if k not in ("prev_hash", "event_hash")}
    return sha256_text(prev_hash + "\n" + canonical_json(body))


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = self.path.with_suffix(self.path.suffix + ".lock")

    # ---- 读取 ----
    def read_all(self) -> list:
        if not self.path.exists():
            return []
        events = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
        return events

    def next_event_id(self) -> str:
        events = self.read_all()
        return "E-%06d" % (len(events) + 1)

    def state_hash(self) -> str:
        """台账状态指纹：全部事件哈希拼接再哈希（快照纪律的 source_state_hash）。"""
        events = self.read_all()
        return sha256_text("\n".join(e["event_hash"] for e in events)) if events else GENESIS_HASH

    def verify_chain(self) -> list:
        """哈希链完整性校验，返回问题列表（空 = 通过）。"""
        problems = []
        prev_hash = GENESIS_HASH
        seen_ids = set()
        for lineno, event in enumerate(self.read_all(), start=1):
            for field in ("event_id", "type", "event_hash", "prev_hash"):
                if field not in event:
                    problems.append("line %d: missing %s" % (lineno, field))
                    continue
            if event["event_id"] in seen_ids:
                problems.append("line %d: duplicate event_id %s" % (lineno, event["event_id"]))
            seen_ids.add(event["event_id"])
            if event["prev_hash"] != prev_hash:
                problems.append("line %d: broken chain at %s" % (lineno, event["event_id"]))
            if _event_hash(event, prev_hash) != event["event_hash"]:
                problems.append("line %d: bad event_hash at %s" % (lineno, event["event_id"]))
            prev_hash = event.get("event_hash", prev_hash)
        return problems

    def recover(self) -> list:
        """崩溃恢复：截断到最后一条哈希链完整的事件。返回恢复说明。"""
        raw_lines = []
        if self.path.exists():
            raw_lines = self.path.read_text(encoding="utf-8").splitlines()
        kept, problems, truncated = [], [], 0
        prev_hash = GENESIS_HASH
        for line in raw_lines:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                truncated += 1
                break  # 半行：截断点
            if event.get("prev_hash") != prev_hash or \
                    _event_hash(event, prev_hash) != event.get("event_hash"):
                truncated += 1
                break
            kept.append(event)
            prev_hash = event["event_hash"]
        if truncated:
            self.path.write_text(
                "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in kept), encoding="utf-8")
            problems.append("truncated %d partial/invalid line(s) after %s"
                            % (truncated, kept[-1]["event_id"] if kept else "genesis"))
        return problems

    # ---- 写入（唯一写路径）----
    def _prepare(self, type: str, payload: dict, *, round_id=None, actor: str = "agent",
                 created_at: str = None, supersedes: str = None, correction_of: str = None,
                 prev_hash: str = None, event_id: str = None) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("payload 必须是 dict")
        event = {
            "event_id": event_id,
            "type": type,
            "round_id": round_id,
            "payload": payload,
            "created_at": created_at or now_iso(),
            "actor": actor,
            "supersedes": supersedes,
            "correction_of": correction_of,
        }
        event["prev_hash"] = prev_hash if prev_hash is not None else GENESIS_HASH
        event["event_hash"] = _event_hash(event, event["prev_hash"])
        return event

    def append(self, type: str, payload: dict, **kwargs) -> dict:
        """单事件事务写入（含锁）。"""
        return self.extend_transaction([(type, payload, kwargs)])[0]

    def extend_transaction(self, items: list) -> list:
        """原子批次写入：全成或全不成；持锁期间独占。

        items: [(type, payload, kwargs), ...]。锁文件存在且残留超过 STALE_LOCK_SECONDS
        秒（持锁者崩溃）时自动清理后重试。
        """
        if not items:
            return []
        fd = None
        for attempt in range(2):
            try:
                fd = os.open(str(self._lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                age = now_epoch() - os.stat(str(self._lock)).st_mtime
                if attempt == 0 and age > STALE_LOCK_SECONDS:
                    os.unlink(self._lock)
                    continue
                raise LedgerLocked("ledger 已被占用（单一写者）: %s" % self._lock)
        try:
            events = self.read_all()
            problems = self.verify_chain()
            if problems:
                raise LedgerError("台账哈希链不完整，拒绝写入: %s" % "; ".join(problems))
            prev_hash = events[-1]["event_hash"] if events else GENESIS_HASH
            next_seq = len(events) + 1
            prepared = []
            for i, (type, payload, kwargs) in enumerate(items):
                kwargs = dict(kwargs)
                kwargs.setdefault("event_id", "E-%06d" % (next_seq + i))
                prepared.append(self._prepare(type, payload, prev_hash=prev_hash, **kwargs))
                prev_hash = prepared[-1]["event_hash"]
            tmp = tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=str(self.path.parent), delete=False)
            try:
                for event in prepared:
                    tmp.write(json.dumps(event, ensure_ascii=False) + "\n")
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                if events:
                    _append_file(tmp.name, self.path)
                else:
                    os.replace(tmp.name, str(self.path))
            except BaseException:
                os.unlink(tmp.name)
                raise
            return prepared
        finally:
            if fd is not None:
                os.close(fd)
            try:
                os.unlink(self._lock)
            except FileNotFoundError:
                pass


def _append_file(src: str, dst) -> None:
    with open(src, "rb") as s, open(str(dst), "ab") as d:
        d.write(s.read())
        d.flush()
        os.fsync(d.fileno())
    os.unlink(src)
