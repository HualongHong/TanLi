"""artifacts：产物与脚本的一等登记。

对策反模式（DESIGN §2.5）：脚本零登记、多版本分叉无 canonical、产物无哈希、
无 run manifest 即声称可复现。登记产物前必须能重算 sha256/bytes；脚本与数据
产物平权；同一分析只允许一个 canonical 版本。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from common import sha256_bytes, sha256_text, canonical_json

ARTIFACT_TYPES = ("table", "document", "figure", "script", "dataset", "synthesis",
                  "replan", "correction", "html", "other")

# 证据等级主枚举（受控词表）；导入旧资产时原值保留到 legacy_evidence_level
EVIDENCE_LEVELS = ("measured", "computed", "descriptive", "proxy", "inferred", "imported")


def hash_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def file_bytes(path) -> int:
    return Path(path).stat().st_size


def build_artifact(*, artifact_id: str, round_id: int, path: str, type: str,
                   evidence_level: str, route_id: str = None, run_id: str = None,
                   root=None, notes: str = None, legacy_evidence_level: str = None) -> dict:
    """构造 artifact 登记记录；root 给定且文件存在时重算 sha256/bytes。"""
    if type not in ARTIFACT_TYPES:
        raise ValueError("unknown artifact type: %r" % type)
    if evidence_level not in EVIDENCE_LEVELS:
        raise ValueError("evidence_level 必须是受控词表 %s，得到 %r" % (EVIDENCE_LEVELS, evidence_level))
    record = {
        "artifact_id": artifact_id,
        "round_id": round_id,
        "path": path,
        "type": type,
        "evidence_level": evidence_level,
        "route_id": route_id,
        "run_id": run_id,
        "sha256": None,
        "bytes": None,
        "notes": notes,
        "legacy_evidence_level": legacy_evidence_level,
    }
    if root is not None:
        p = Path(root) / path
        if p.is_file():
            record["sha256"] = hash_file(p)
            record["bytes"] = file_bytes(p)
    return record


def verify_artifact(record: dict, root) -> list:
    """登记与实际文件对账：存在性、哈希、字节数。返回问题列表（空 = 一致）。"""
    problems = []
    p = Path(root) / record["path"]
    if not p.is_file():
        return ["missing-file:%s" % record["path"]]
    if record.get("sha256") and hash_file(p) != record["sha256"]:
        problems.append("sha256-mismatch:%s" % record["path"])
    if record.get("bytes") is not None and file_bytes(p) != record["bytes"]:
        problems.append("bytes-mismatch:%s" % record["path"])
    return problems


def build_run_manifest(*, script_path: str, command: list, cwd: str,
                       env: dict = None, seed=None, inputs: list = None,
                       outputs: list = None, exit_code: int = None,
                       duration_s: float = None, root=None) -> dict:
    """run manifest：可复现的最小证据链（脚本/命令/环境/种子/输入输出哈希）。

    env 只记录白名单键（调用方负责过滤），禁止把密钥写进 manifest。
    """
    if not command:
        raise ValueError("command 必填（不允许无执行记录的复现声明）")
    script = {"path": script_path, "sha256": None}
    if root is not None:
        p = Path(root) / script_path
        if p.is_file():
            script["sha256"] = hash_file(p)
    def _io(items):
        out = []
        for it in (items or []):
            entry = dict(it)
            if root is not None and entry.get("path"):
                p = Path(root) / entry["path"]
                if p.is_file():
                    entry["sha256"] = hash_file(p)
                    entry["bytes"] = file_bytes(p)
            out.append(entry)
        return out
    return {
        "run_id": "run-%s" % sha256_text(canonical_json({
            "script": script_path, "command": command, "cwd": cwd,
            "seed": seed, "created_marker": id(object())}))[:12],
        "script": script,
        "command": list(command),
        "cwd": cwd,
        "env": dict(env or {}),
        "seed": seed,
        "inputs": _io(inputs),
        "outputs": _io(outputs),
        "exit_code": exit_code,
        "duration_s": duration_s,
    }


# ---- 脚本 canonical 治理 ----

def version_family(script_name: str) -> str:
    """归并版本分叉：did164.py / did164b.py → did；method148/148b/149/150 → method。

    族名 = 去掉尾部数字版本号与 b/c 修订字母后的前缀；无数字版本号则整体为族。
    """
    import re
    stem = script_name[:-3] if script_name.endswith(".py") else script_name
    m = re.match(r"^(.*?)(\d+)([abc])?$", stem)
    if m and m.group(1):
        return m.group(1)
    return stem


def check_canonical(registered: list) -> list:
    """同一 version_family 必须有且仅有一个 is_canonical=True。返回违规列表。"""
    problems = []
    families = {}
    for rec in registered:
        fam = version_family(Path(rec["path"]).name)
        families.setdefault(fam, []).append(rec)
    for fam, recs in families.items():
        flags = [bool(r.get("is_canonical")) for r in recs]
        if len(recs) > 1 and sum(flags) != 1:
            problems.append({
                "rule": "canonical-flag",
                "family": fam,
                "detail": "%d 个版本并存但 canonical 标记数=%d（须恰好 1 个）" % (len(recs), sum(flags)),
            })
        if len(recs) == 1 and not flags[0]:
            problems.append({
                "rule": "canonical-flag",
                "family": fam,
                "detail": "唯一版本未标 canonical",
            })
    return problems


def scan_unregistered_scripts(scripts_dir, registered_paths) -> list:
    """目录内脚本必须在登记集合中；返回未登记列表（60/60 事故对策）。

    registered_paths 用相对 scripts_dir 的相对路径比较。
    """
    scripts_dir = Path(scripts_dir)
    registered = set(registered_paths)
    unregistered = []
    for p in sorted(scripts_dir.rglob("*.py")):
        rel = p.relative_to(scripts_dir).as_posix()
        if rel not in registered:
            unregistered.append(rel)
    return unregistered
