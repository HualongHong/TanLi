"""export：交接包导出——manifest 可独立重算，单一 state hash 贯穿。

交接包 = 台账 + 索引 + 锁定配置 + 快照的只读副本 + 带 sha256 的文件清单。
接收方用 audit.audit_manifest 独立重算即可验证（#13）；manifest 记录导出时的
source_state_hash，与 Gate 报告/验收必须一致（#11）。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import audit
from common import canonical_json, sha256_text


def build_export(events, index, cfg, root, *, out_dir, state_hash: str,
                 files_extra=None, created_at: str = None) -> dict:
    """导出交接包并生成 manifest；manifest 数字全部由现场重算。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ledger.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events),
        encoding="utf-8")
    index.save(out / "round_index.json")
    (out / "cycle_config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    files = [
        {"path": "ledger.jsonl", "sha256": _hash(out / "ledger.jsonl")},
        {"path": "round_index.json", "sha256": _hash(out / "round_index.json")},
        {"path": "cycle_config.json", "sha256": _hash(out / "cycle_config.json")},
    ]
    for rel in files_extra or []:
        src = Path(root) / rel
        if src.is_file():
            dst = out / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dst))
            files.append({"path": rel, "sha256": _hash(dst)})
    manifest = {
        "cycle_id": cfg["cycle_id"],
        "config_sha256": cfg.get("config_sha256"),
        "source_state_hash": state_hash,
        "files": files,
        "manifest_sha256": None,
        "created_at": created_at,
    }
    manifest["manifest_sha256"] = sha256_text(canonical_json(
        {k: v for k, v in manifest.items() if k != "manifest_sha256"}))
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _hash(path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_export(manifest: dict, out_dir) -> list:
    """接收方独立重算：文件清单 + 单一 state hash。"""
    problems = []
    for f in audit.audit_manifest(manifest, out_dir):
        if f["status"] != "pass":
            problems.append("%s:%s" % (f["id"], f["computed"]))
    if not manifest.get("source_state_hash"):
        problems.append("missing-source-state-hash")
    return problems
