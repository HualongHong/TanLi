"""cycle config：周期配置的加载、校验、锁定（hash）与修订。

原则（DESIGN §2.2/§3.3）：节奏与判据在 init 时预注册并锁定；变更必须走 amendment，
留下理由与批准人；任何审计都能用 config_sha256 复算"当时生效的判据"。
"""
from __future__ import annotations

import json
from pathlib import Path

from common import canonical_json, now_iso, sha256_text

REQUIRED_FIELDS = (
    "cycle_id",
    "project_round_start",
    "project_round_end",
    "microcycle_pattern",
    "replan_offsets",
    "acceptance_criteria",
)

# 参与锁定的字段；修订通过 amendments 追加记录，不回写历史版本
LOCKED_FIELDS = (
    "cycle_id",
    "project_round_start",
    "project_round_end",
    "microcycle_pattern",
    "replan_offsets",
    "acceptance_criteria",
    "goal_prompt",
)

VALID_ROUND_TYPES = ("S", "L", "R")


def load_config(path) -> dict:
    """从 JSON 文件加载 cycle config。

    注：套件运行时为纯标准库，config 采用 JSON（YAML 为超集语法的子集时可先经
    外部工具转换）；见 DESIGN §6 开放问题。
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("cycle config 必须是 JSON object")
    return data


def validate_config(cfg: dict) -> list:
    """结构性校验，返回问题列表（空列表 = 通过）。"""
    problems = []
    for field in REQUIRED_FIELDS:
        if field not in cfg:
            problems.append("missing-field:%s" % field)
    if problems:
        return problems
    if not isinstance(cfg["cycle_id"], str) or not cfg["cycle_id"]:
        problems.append("bad-cycle_id")
    start, end = cfg["project_round_start"], cfg["project_round_end"]
    if not (isinstance(start, int) and isinstance(end, int) and end >= start):
        problems.append("bad-round-range")
    pattern = cfg["microcycle_pattern"]
    if not (isinstance(pattern, str) and pattern and set(pattern) <= {"S", "L"}):
        problems.append("bad-microcycle_pattern")
    offsets = cfg["replan_offsets"]
    n_rounds = end - start + 1
    if not (isinstance(offsets, list) and all(isinstance(o, int) and 1 <= o <= n_rounds for o in offsets)):
        problems.append("bad-replan_offsets")
    if len(set(offsets)) != len(offsets):
        problems.append("duplicate-replan_offsets")
    if not cfg["acceptance_criteria"]:
        problems.append("empty-acceptance_criteria")
    return problems


def locked_view(cfg: dict) -> dict:
    return {k: cfg[k] for k in LOCKED_FIELDS if k in cfg}


def config_hash(cfg: dict) -> str:
    return sha256_text(canonical_json(locked_view(cfg)))


def freeze_config(cfg: dict, *, frozen_at: str = None) -> dict:
    """锁定配置：写入 config_sha256 / frozen_at / 初始修订记录。返回新 dict。"""
    problems = validate_config(cfg)
    if problems:
        raise ValueError("config 未通过校验: %s" % ", ".join(problems))
    frozen = dict(cfg)
    frozen["config_sha256"] = config_hash(cfg)
    frozen["frozen_at"] = frozen_at or now_iso()
    frozen.setdefault("version", 1)
    frozen.setdefault("amendments", [])
    return frozen


def verify_config_hash(cfg: dict) -> bool:
    """锁定字段被篡改时返回 False（防"锁定后改判据"反模式）。"""
    return cfg.get("config_sha256") == config_hash(cfg)


def amend_config(frozen_cfg: dict, changes: dict, *, reason: str, approved_by: str,
                 amended_at: str = None) -> dict:
    """产生修订版配置：版本 +1，amendments 追加，重算 hash。原 dict 不被修改。"""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes 必须是非空 dict")
    if not reason or not approved_by:
        raise ValueError("amendment 必须带 reason 与 approved_by（人类批准回执）")
    new = dict(frozen_cfg)
    new.update(changes)
    new["amendments"] = list(frozen_cfg.get("amendments", [])) + [{
        "version": frozen_cfg.get("version", 1) + 1,
        "previous_config_sha256": frozen_cfg.get("config_sha256"),
        "changes": changes,
        "reason": reason,
        "approved_by": approved_by,
        "amended_at": amended_at or now_iso(),
    }]
    new["version"] = frozen_cfg.get("version", 1) + 1
    return freeze_config(new, frozen_at=amended_at)


def expected_round_types(cfg: dict) -> list:
    """按 microcycle_pattern + replan_offsets 推导周期内期望轮次类型序列。"""
    start, end = cfg["project_round_start"], cfg["project_round_end"]
    pattern = cfg["microcycle_pattern"]
    offsets = set(cfg["replan_offsets"])
    seq = []
    for cycle_round in range(1, end - start + 2):
        if cycle_round in offsets:
            seq.append("R")
        else:
            seq.append(pattern[(cycle_round - 1) % len(pattern)])
    return seq
