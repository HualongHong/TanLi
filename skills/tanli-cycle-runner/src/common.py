"""共享工具：JSON 规范化、哈希、时间戳。

所有哈希口径统一走 canonical_json，保证跨平台字节一致。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone


def canonical_json(obj) -> str:
    """确定性 JSON：排序键、紧凑分隔符、保留非 ASCII。"""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now_iso() -> str:
    """UTC ISO 8601，秒精度，带 Z 后缀。测试可注入 fake clock 覆盖。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
