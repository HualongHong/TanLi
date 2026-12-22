from __future__ import annotations

import hashlib
import io
import os
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from canonical import canonical_sha256

S_IFMT_MASK = 0o170000
S_IFLNK = 0o120000


class UnsafeArchiveError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def sha256_file(path: str, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk_size)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def md5_file(path: str, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk_size)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def is_secret_filename(name: str) -> bool:
    low = name.lower()
    if low in (".env.example", ".env.sample"):
        return False
    return low == ".env" or low == ".envrc" or low.startswith(".env.") or low.endswith(".env")


def _check_member_name(name: str) -> None:
    if "\\" in name:
        raise UnsafeArchiveError("BACKSLASH_PATH", "archive entry uses backslash: %r" % name)
    if name.startswith("/") or (len(name) >= 2 and name[0].isalpha() and name[1] == ":"):
        raise UnsafeArchiveError("ABSOLUTE_OR_DRIVE_PATH", "absolute/drive path in archive: %r" % name)
    parts = name.split("/")
    if ".." in parts or "" in parts[:-1]:
        raise UnsafeArchiveError("TRAVERSAL_PATH", "unsafe traversal segment in archive entry: %r" % name)


def safe_extract_zip(zip_path: str, dest_dir: str, max_entries: int = 5000,
                     max_total_bytes: int = 1024 * 1024 * 1024,
                     max_per_file_bytes: int = 256 * 1024 * 1024) -> List[str]:
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    extracted: List[str] = []
    total_bytes = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise UnsafeArchiveError("TOO_MANY_ENTRIES", "entry count %d exceeds cap %d" % (len(infos), max_entries))
        for info in infos:
            name = info.filename
            if not name:
                continue
            _check_member_name(name)
            mode = (info.external_attr >> 16) & S_IFMT_MASK
            if mode == S_IFLNK:
                raise UnsafeArchiveError("SYMLINK_ENTRY", "symlink entry refused: %r" % name)
            total_bytes += info.file_size
            if info.file_size > max_per_file_bytes or total_bytes > max_total_bytes:
                raise UnsafeArchiveError("UNPACK_SIZE_CAP", "uncompressed size cap exceeded")
            if info.file_size > 1024 * 1024 and info.compress_size > 0:
                ratio = float(info.file_size) / float(max(1, info.compress_size))
                if ratio > 500:
                    raise UnsafeArchiveError("ZIP_BOMB_RATIO", "suspicious compression ratio %.1f for %r" % (ratio, name))
            target = (dest / Path(*name.split("/"))).resolve()
            try:
                target.relative_to(dest)
            except ValueError:
                raise UnsafeArchiveError("RESOLVE_ESCAPE", "resolved path escapes destination: %r" % name)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as out:
                written = 0
                while True:
                    chunk = src.read(1024 * 256)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > info.file_size or written > max_per_file_bytes:
                        raise UnsafeArchiveError("DECOMPRESSED_OVERRUN", "entry expanded beyond declared size")
                    out.write(chunk)
            extracted.append(name)
    return sorted(extracted)


def build_file_manifest(root_dir: str, role_map: Dict[str, str] = None, recursive: bool = True,
                        max_hash_workers: int = 8) -> Dict[str, Any]:
    """生成目录文件清单（sha256/大小/角色），哈希并行计算但结果与顺序计算逐字节一致。

    大文件哈希在 C 层释放 GIL，线程池可显著加速大体积多文件输入目录；
    清单始终按路径排序，并行度不影响输出。
    """
    root = Path(root_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError("directory not found: %s" % root_dir)
    role_map = role_map or {}
    files: List[Dict[str, Any]] = []
    skipped_symlinks: List[str] = []
    skipped_secret_names: List[str] = []
    pattern_iter = root.rglob("*") if recursive else root.iterdir()
    candidates = []
    for p in sorted(pattern_iter):
        if p.is_symlink():
            skipped_symlinks.append(p.relative_to(root).as_posix())
            continue
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        name = p.name
        if is_secret_filename(name):
            skipped_secret_names.append(name)
            continue
        candidates.append((rel, p))
    if candidates:
        from concurrent.futures import ThreadPoolExecutor
        workers = max(1, min(max_hash_workers, len(candidates), (os.cpu_count() or 1) + 2))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            hashes = list(ex.map(lambda t: sha256_file(str(t[1])), candidates))
        files = [{
            "path": rel,
            "sha256": h,
            "size_bytes": p.stat().st_size,
            "role": role_map.get(rel, role_map.get(p.name, _guess_role(p.name))),
        } for (rel, p), h in zip(candidates, hashes)]
    files.sort(key=lambda f: f["path"])
    manifest_hash = canonical_sha256(files)
    return {
        "files": files,
        "files_manifest_sha256": manifest_hash,
        "skipped_symlinks": sorted(skipped_symlinks),
        "skipped_secret_count": len(skipped_secret_names),
        "n_files": len(files),
    }


def _guess_role(name: str) -> str:
    low = name.lower()
    if low.endswith((".fastq.gz", ".fq.gz", ".fastq", ".fq", ".mzml", ".mzxml", ".raw", ".bam", ".sam", ".pod5", ".bam.bai")):
        return "raw"
    if low.endswith((".csv", ".tsv", ".xlsx", ".xls", ".parquet")):
        return "metadata"
    if low.endswith((".qza", ".qzv")):
        return "reference"
    if low.endswith((".json", ".yaml", ".yml", ".txt", ".tsv")):
        return "manifest"
    return "other"


def hash_input_path(path: str) -> str:
    p = Path(path)
    if p.is_file():
        return sha256_file(str(p))
    if p.is_dir():
        fm = build_file_manifest(str(p), recursive=True)
        return fm["files_manifest_sha256"]
    raise FileNotFoundError("input path not found: %s" % path)


def _parse_qza_metadata_yaml(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if ":" in s and not line.startswith(" "):
            k, v = s.split(":", 1)
            out[k.strip()] = v.strip().strip("'\"")
    return out


def _parse_qza_action_yaml(text: str) -> Dict[str, str]:
    """Parse QIIME provenance action/action.yaml supporting nested QIIME blocks and flat top-level action/plugin keys."""
    import re as _re
    lines = text.splitlines()
    top_kv: Dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and ":" in s and not line.startswith(" "):
            k, v = s.split(":", 1)
            top_kv.setdefault(k.strip(), v.strip().strip("'\""))

    block: List[str] = []
    in_block = False
    base_indent = 0
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if not in_block:
            if indent == 0 and line.split(":", 1)[0].strip() == "action" and not line.split(":", 1)[1].strip():
                in_block = True
                base_indent = indent
            continue
        if indent <= base_indent and ":" in line:
            break
        block.append(line)
    kv: Dict[str, str] = {}
    if block:
        child_indents = [len(l) - len(l.lstrip(" ")) for l in block if l.strip()]
        child_indent = min(child_indents) if child_indents else base_indent + 4
        for l in block:
            if len(l) - len(l.lstrip(" ")) == child_indent and ":" in l:
                k, v = l.strip().split(":", 1)
                kv.setdefault(k.strip(), v.strip())

    act_type = kv.get("type", "").strip("'\"")
    act_name = (kv.get("action", "") or top_kv.get("action", "")).strip().strip("'\"")
    plug_raw = (kv.get("plugin", "") or top_kv.get("plugin", "")).strip()
    m_ref = _re.search(r"environment:plugins:([A-Za-z0-9_\-]+)", plug_raw)
    plugin_name = m_ref.group(1) if m_ref else plug_raw.strip("'\"")
    if not act_name and act_type and act_type not in ("method", "pipeline", "visualizer"):
        act_name = act_type
    return {"plugin": plugin_name, "action": act_name, "type": act_type}


def inspect_qza_zip(path: str) -> Dict[str, Any]:
    """Pure-stdlib, read-only inspection of a .qza archive without executing pickled models.

    Checks single top-level UUID dir, metadata.yaml uuid/type/format, provenance action list,
    and embedded checksums.md5 (if present) for every checksummed payload file.
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError("qza not found: %s" % path)
    with zipfile.ZipFile(str(p), "r") as zf:
        infos = zf.infolist()
        if len(infos) > 200000:
            raise UnsafeArchiveError("TOO_MANY_ENTRIES", "too many entries in qza")
        names = set(zf.namelist())
        top_dirs = set()
        uuid_dirs = {}
        for info in infos:
            name = info.filename
            _check_member_name(name)
            if ((info.external_attr >> 16) & S_IFMT_MASK) == S_IFLNK:
                raise UnsafeArchiveError("SYMLINK_ENTRY", "symlink in qza")
            if "/" in name.rstrip("/"):
                first = name.rstrip("/").split("/")[0]
                top_dirs.add(first)
                if first.endswith(".qza") is False and len(first) == 36 and first.count("-") == 4:
                    uuid_dirs[first] = True
        if len(top_dirs) != 1 or len(uuid_dirs) != 1:
            raise UnsafeArchiveError("INVALID_QZA_LAYOUT", "expected single UUID top-level dir, got %s" % sorted(top_dirs))
        root = sorted(uuid_dirs)[0]
        meta_name = "%s/metadata.yaml" % root
        if meta_name not in names:
            raise UnsafeArchiveError("MISSING_QZA_METADATA", "metadata.yaml missing in qza")
        meta_info = zf.getinfo(meta_name)
        if meta_info.file_size > 1024 * 1024:
            raise UnsafeArchiveError("METADATA_TOO_LARGE", "metadata.yaml unexpectedly large")
        meta_text = zf.read(meta_name).decode("utf-8")
        meta = _parse_qza_metadata_yaml(meta_text)
        if meta.get("uuid") and meta["uuid"] != root:
            raise UnsafeArchiveError("QZA_UUID_MISMATCH", "metadata uuid %s != dir %s" % (meta["uuid"], root))

        actions: List[Dict[str, str]] = []
        prefixes: List[str] = []
        action_yaml_names = sorted(
            i.filename for i in infos
            if "/provenance/" in i.filename and i.filename.endswith("/action/action.yaml")
        )
        for an in action_yaml_names:
            if zf.getinfo(an).file_size > 1024 * 1024:
                continue
            atxt = zf.read(an).decode("utf-8", errors="replace")
            info_a = _parse_qza_action_yaml(atxt)
            entry = {"action_path": an, "plugin": info_a.get("plugin", ""), "action": info_a.get("action", "")}
            actions.append(entry)
            if entry["action"]:
                prefixes.append(entry["action"])
            if entry["plugin"] and entry["action"]:
                prefixes.append("%s.%s" % (entry["plugin"], entry["action"]))

        checksum_name = "%s/checksums.md5" % root
        checksum_count = 0
        checksum_bad: List[str] = []
        checksum_missing: List[str] = []
        if checksum_name in names:
            ctext = zf.read(checksum_name).decode("utf-8", errors="replace")
            for line in ctext.splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) < 2:
                    continue
                md5_exp, rel = parts[0].lower(), parts[1].lstrip("*").strip()
                target_name = "%s/%s" % (root, rel)
                checksum_count += 1
                if target_name not in names:
                    checksum_missing.append(rel)
                    continue
                h = hashlib.md5()
                with zf.open(target_name) as f:
                    while True:
                        b = f.read(1024 * 1024)
                        if not b:
                            break
                        h.update(b)
                if h.hexdigest().lower() != md5_exp:
                    checksum_bad.append(rel)

        return {
            "path": str(p),
            "top_dir_uuid": root,
            "uuid": meta.get("uuid", root),
            "type": meta.get("type", ""),
            "format": meta.get("format", ""),
            "artifact_kind": "visualization" if meta.get("uuid") and p.suffix == ".qzv" or (p.suffix == ".qzv") else "artifact",
            "is_qzv": p.suffix.lower() == ".qzv",
            "n_entries": len(infos),
            "action_count": len(actions),
            "actions": actions,
            "action_tokens": sorted(set(prefixes)),
            "checksums_present": checksum_name in zf.namelist(),
            "checksum_count": checksum_count,
            "checksums_ok": not checksum_bad and not checksum_missing,
            "checksum_bad": checksum_bad[:20],
            "checksum_missing": checksum_missing[:20],
        }
