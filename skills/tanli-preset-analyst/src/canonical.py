from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import unicodedata
import uuid
from typing import Any, Dict


class CanonicalError(ValueError):
    pass


def normalize_nfc(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, dict):
        out: Dict[Any, Any] = {}
        for k, v in value.items():
            nk = normalize_nfc(k) if isinstance(k, str) else k
            if nk in out:
                raise CanonicalError("duplicate key after NFC normalization: %r" % (nk,))
            out[nk] = normalize_nfc(v)
        return out
    if isinstance(value, list):
        return [normalize_nfc(v) for v in value]
    if isinstance(value, tuple):
        return [normalize_nfc(v) for v in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalError("non-finite float is forbidden in canonical JSON")
        return value
    if isinstance(value, (int, bool)) or value is None:
        return value
    raise CanonicalError("unsupported type in canonical JSON: %s" % type(value).__name__)


def canonical_dumps(value: Any) -> str:
    norm = normalize_nfc(value)
    return json.dumps(
        norm,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_bytes(value: Any) -> bytes:
    return canonical_dumps(value).encode("utf-8")


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def sha256_hex_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str = "id") -> str:
    return "%s-%s" % (prefix, uuid.uuid4().hex[:16])


def with_self_hash(obj: Dict[str, Any], field: str = "record_sha256") -> Dict[str, Any]:
    out = dict(obj)
    out.pop(field, None)
    out[field] = canonical_sha256(out)
    return out


def verify_self_hash(obj: Dict[str, Any], field: str = "record_sha256") -> bool:
    if not isinstance(obj, dict) or field not in obj:
        return False
    expected = obj[field]
    rest = dict(obj)
    rest.pop(field, None)
    try:
        return canonical_sha256(rest) == expected
    except CanonicalError:
        return False
