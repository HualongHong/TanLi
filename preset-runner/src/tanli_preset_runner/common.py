from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import os
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

PLAN_HASH_FIELDS = (
    "schema_version", "preset_id", "preset_version", "parameters", "resolved_params",
    "input_hashes", "environment_locks", "dag", "human_gates_required", "decisions",
    "provenance_policy",
)


def _nfc(v: Any) -> Any:
    if isinstance(v, str):
        return unicodedata.normalize("NFC", v)
    if isinstance(v, dict):
        return {(_nfc(k) if isinstance(k, str) else k): _nfc(val) for k, val in v.items()}
    if isinstance(v, (list, tuple)):
        return [_nfc(x) for x in v]
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        fv = float(v)
        return fv if math.isfinite(fv) else None
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, (pd.Series,)):
        return [_nfc(x) for x in v.tolist()]
    if v is pd.NA or v is None:
        return None
    if isinstance(v, (int, bool)) or v is None:
        return v
    if isinstance(v, Path):
        return str(v)
    try:
        if pd.isna(v):
            return None
    except Exception:
        pass
    return str(v)


def to_jsonable(v: Any) -> Any:
    return _nfc(v)


def canonical_dumps(v: Any) -> str:
    return json.dumps(_nfc(v), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canonical_sha256(v: Any) -> str:
    return hashlib.sha256(canonical_dumps(v).encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def with_self_hash(d: Dict[str, Any], field: str) -> Dict[str, Any]:
    out = dict(d)
    out.pop(field, None)
    out[field] = canonical_sha256(out)
    return out


def compute_plan_hash(plan: Dict[str, Any]) -> str:
    body = {k: plan[k] for k in PLAN_HASH_FIELDS if k in plan}
    return canonical_sha256(body)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def is_secret_name(name: str) -> bool:
    low = name.lower()
    if low in (".env.example", ".env.sample"):
        return False
    return low in (".env", ".envrc") or low.startswith(".env.") or low.endswith(".env")


def _guess_role(name: str) -> str:
    low = name.lower()
    if low.endswith((".fastq.gz", ".fq.gz", ".fastq", ".fq", ".mzml", ".mzxml", ".raw", ".bam", ".sam", ".pod5")):
        return "raw"
    if low.endswith((".csv", ".tsv", ".xlsx", ".xls", ".parquet")):
        return "metadata"
    if low.endswith((".qza", ".qzv")):
        return "reference"
    if low.endswith((".json", ".yaml", ".yml", ".txt")):
        return "manifest"
    return "other"


def hash_input_path(path: str | Path) -> str:
    """Must match skill fingerprint.hash_input_path byte-for-byte for directories and files.

    目录哈希并行计算（大文件哈希在 C 层释放 GIL），输出与顺序计算逐字节一致。
    """
    p = Path(path)
    if p.is_file():
        return sha256_file(p)
    if p.is_dir():
        candidates = []
        for fp in sorted(p.rglob("*")):
            if fp.is_symlink() or not fp.is_file():
                continue
            if is_secret_name(fp.name):
                continue
            candidates.append((fp.relative_to(p).as_posix(), fp))
        files = []
        if candidates:
            import concurrent.futures
            workers = max(1, min(8, len(candidates), (os.cpu_count() or 1) + 2))
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                hashes = list(ex.map(lambda t: sha256_file(t[1]), candidates))
            files = [{"path": rel, "sha256": h, "size_bytes": fp.stat().st_size, "role": _guess_role(fp.name)}
                     for (rel, fp), h in zip(candidates, hashes)]
        files.sort(key=lambda f: f["path"])
        return canonical_sha256(files)
    raise FileNotFoundError(str(path))


def is_categorical_series_dtype(s: pd.Series) -> bool:
    """True for object/str/StringDtype/categorical/bool columns; False for numeric int/float columns (pandas 3 safe)."""
    if isinstance(s.dtype, pd.CategoricalDtype) or pd.api.types.is_bool_dtype(s):
        return True
    return not pd.api.types.is_numeric_dtype(s)


def read_table(path: str | Path, **kwargs) -> pd.DataFrame:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".parquet":
        return pd.read_parquet(p, **kwargs)
    if suffix in (".xlsx", ".xls"):
        return pd.read_excel(p, **kwargs)
    if suffix == ".tsv":
        return pd.read_csv(p, sep="\t", **kwargs)
    if suffix == ".json":
        obj = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(obj, list):
            return pd.DataFrame(obj, **kwargs)
        if isinstance(obj, dict) and "rows" in obj:
            return pd.DataFrame(obj["rows"], **kwargs)
    with p.open("r", encoding="utf-8-sig") as f:
        first = f.readline()
        sep = "\t" if first.count("\t") > first.count(",") else ","
    return pd.read_csv(p, sep=sep, **kwargs)


def write_csv_df(df: pd.DataFrame, path: str | Path, index: bool = False) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(p, index=index, lineterminator="\n")
    return p


def write_parquet_df(df: pd.DataFrame, path: str | Path, index: bool = False) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=index)
    return p


def write_json(obj: Any, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(to_jsonable(obj), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return p


def bh_adjust(pvals: List[Optional[float]]) -> List[Optional[float]]:
    n = len(pvals)
    indexed = [(i, p) for i, p in enumerate(pvals) if p is not None and isinstance(p, (int, float)) and math.isfinite(p)]
    m = len(indexed)
    out: List[Optional[float]] = [None] * n
    if m == 0:
        return out
    indexed.sort(key=lambda t: t[1])
    adjusted = [0.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        idx, pv = indexed[rank - 1]
        val = min(prev, (pv * m) / rank)
        adjusted[rank - 1] = min(1.0, max(0.0, val))
        prev = val
    for k in range(m):
        orig_i = indexed[k][0]
        out[orig_i] = adjusted[k]
    return out
