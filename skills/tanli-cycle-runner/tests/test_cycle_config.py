"""cycle_config 单元测试。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cycle_config as cc  # noqa: E402


def base_cfg(**over):
    cfg = {
        "cycle_id": "cycle2",
        "project_round_start": 107,
        "project_round_end": 206,
        "microcycle_pattern": "SSSSL",
        "replan_offsets": [20, 40, 60, 80, 100],
        "acceptance_criteria": ["107–206 共 100 条轮次记录"],
        "goal_prompt": "GOAL_PROMPT_CYCLE2_100.md",
    }
    cfg.update(over)
    return cfg


def test_validate_ok_and_required_fields():
    assert cc.validate_config(base_cfg()) == []
    for field in cc.REQUIRED_FIELDS:
        cfg = base_cfg()
        del cfg[field]
        assert any(p.startswith("missing-field:%s" % field) for p in cc.validate_config(cfg))


def test_validate_rejects_bad_values():
    assert "bad-microcycle_pattern" in cc.validate_config(base_cfg(microcycle_pattern="SSX"))
    assert "bad-microcycle_pattern" in cc.validate_config(base_cfg(microcycle_pattern=""))
    assert "bad-round-range" in cc.validate_config(base_cfg(project_round_end=1))
    assert "bad-replan_offsets" in cc.validate_config(base_cfg(replan_offsets=[0, 101]))
    assert "duplicate-replan_offsets" in cc.validate_config(base_cfg(replan_offsets=[20, 20]))


def test_freeze_locks_hash_and_detects_tampering():
    frozen = cc.freeze_config(base_cfg(), frozen_at="2026-12-29T00:00:00Z")
    assert frozen["config_sha256"] and frozen["frozen_at"]
    assert cc.verify_config_hash(frozen)
    tampered = dict(frozen)
    tampered["acceptance_criteria"] = ["放松后的判据"]
    assert not cc.verify_config_hash(tampered)


def test_freeze_rejects_invalid():
    with pytest.raises(ValueError):
        cc.freeze_config(base_cfg(microcycle_pattern="X"))


def test_amendment_requires_reason_and_approval():
    frozen = cc.freeze_config(base_cfg())
    with pytest.raises(ValueError):
        cc.amend_config(frozen, {"microcycle_pattern": "SSSL"}, reason="", approved_by="user")
    with pytest.raises(ValueError):
        cc.amend_config(frozen, {"microcycle_pattern": "SSSL"}, reason="方向调整", approved_by="")
    amended = cc.amend_config(frozen, {"microcycle_pattern": "SSSL"}, reason="换向",
                              approved_by="user@local", amended_at="2026-12-29T01:00:00Z")
    assert amended["version"] == frozen["version"] + 1
    assert amended["microcycle_pattern"] == "SSSL"
    assert cc.verify_config_hash(amended)
    # 历史不被回写：冻结版仍指向旧 hash，修订链可追溯
    assert frozen["config_sha256"] != amended["config_sha256"]
    rec = amended["amendments"][-1]
    assert rec["previous_config_sha256"] == frozen["config_sha256"]
    assert rec["reason"] == "换向" and rec["approved_by"] == "user@local"
    assert cc.verify_config_hash(frozen)  # 原 dict 未被修改


def test_expected_round_types_matches_cycle2_shape():
    seq = cc.expected_round_types(base_cfg())
    assert len(seq) == 100
    assert [i + 1 for i, t in enumerate(seq) if t == "R"] == [20, 40, 60, 80, 100]
    assert seq.count("S") == 80 and seq.count("L") == 15
    # replan 替代该位的 L：偏移位前后节奏不乱
    assert seq[18] == "S" and seq[19] == "R" and seq[20] == "S"
