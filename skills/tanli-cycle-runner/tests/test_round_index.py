"""round index 单元测试：含 DESIGN §5 反模式回归（缺口/重号/类型不符/双计数器混用）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cycle_config as cc  # noqa: E402
from round_index import (RoundIndex, validate_index,  # noqa: E402
                         SOURCE_GOAL_ROUND, SOURCE_TRANSITION)


def base_cfg():
    return cc.freeze_config({
        "cycle_id": "cycle2",
        "project_round_start": 107,
        "project_round_end": 116,
        "microcycle_pattern": "SSSSL",
        "replan_offsets": [10],
        "acceptance_criteria": ["10 条轮次记录"],
    })


def entry(rid, cycle_round, rtype, **over):
    e = {"round_id": rid, "cycle_id": "cycle2", "cycle_round": cycle_round,
         "round_type": rtype, "record_path": "rounds/ROUND_%03d.md" % rid,
         "status": "closed", "source_kind": "new"}
    e.update(over)
    return e


def full_index(cfg, **over):
    idx = RoundIndex("cycle2")
    for offset, rid in enumerate(range(107, 117)):
        rtype = cc.expected_round_types(cfg)[offset]
        idx.add(entry(rid, offset + 1, rtype))
    return idx


def rules(violations):
    return {v["rule"] for v in violations}


def test_full_index_passes():
    cfg = base_cfg()
    assert validate_index(full_index(cfg), cfg) == []


def test_regression_round_gap_fails():
    """反模式 #4：配置范围内缺轮次记录（101–106 事故）。"""
    cfg = base_cfg()
    idx = full_index(cfg)
    del idx.entries[110]
    assert "round-gap" in rules(validate_index(idx, cfg))


def test_transition_round_must_be_declared():
    """过渡轮显式声明则通过；伪造 record_path 则违规；不声明则按缺口处理。"""
    cfg = base_cfg()
    idx = full_index(cfg)
    del idx.entries[110]  # 该轮无轮次记录（如 101–106 过渡段）
    idx.add({"round_id": 110, "cycle_id": "cycle2", "cycle_round": None,
             "round_type": None, "record_path": None, "status": "skipped",
             "source_kind": SOURCE_TRANSITION})
    assert validate_index(idx, cfg) == []
    idx2 = full_index(cfg)
    del idx2.entries[110]
    idx2.add({"round_id": 110, "cycle_id": "cycle2", "cycle_round": None,
              "round_type": "S", "record_path": "rounds/ROUND_110.md", "status": "skipped",
              "source_kind": SOURCE_TRANSITION})
    assert "transition-with-record" in rules(validate_index(idx2, cfg))


def test_regression_type_mismatch_fails():
    """反模式 #4：轮次类型与 pattern+replan 推导不符。"""
    cfg = base_cfg()
    idx = full_index(cfg)
    idx.entries[108]["round_type"] = "L"
    assert "round-type-mismatch" in rules(validate_index(idx, cfg))


def test_duplicate_canonical_record_rejected():
    cfg = base_cfg()
    idx = full_index(cfg)
    with __import__("pytest").raises(ValueError):
        idx.add(entry(107, 1, "S"))
    idx.entries[108]["cycle_round"] = 1
    assert "duplicate-cycle-round" in rules(validate_index(idx, cfg))


def test_regression_goal_round_mixing_fails():
    """反模式 #8：goal 计数充当项目轮次（99/100 vs 100/100 事故）。"""
    cfg = base_cfg()
    idx = full_index(cfg)
    idx.add({"round_id": 999, "cycle_id": "cycle2", "cycle_round": 11,
             "round_type": "S", "record_path": "goal/G999.md", "status": "closed",
             "source_kind": SOURCE_GOAL_ROUND})
    v = validate_index(idx, cfg)
    assert "goal-round-mixed-with-project-rounds" in rules(v)
    # goal_round 字段与项目轮次不一致也要报
    idx2 = full_index(cfg)
    idx2.entries[107]["goal_round"] = 99
    assert "goal-round-mismatch" in rules(validate_index(idx2, cfg))


def test_missing_record_path_and_bad_status_fail():
    cfg = base_cfg()
    idx = full_index(cfg)
    idx.entries[109]["record_path"] = None
    idx.entries[110]["status"] = "done-ish"
    v = rules(validate_index(idx, cfg))
    assert "missing-record-path" in v and "bad-status" in v


def test_save_and_load_roundtrip_and_dup_detection(tmp_path):
    cfg = base_cfg()
    idx = full_index(cfg)
    p = tmp_path / "index.json"
    idx.save(p)
    loaded = RoundIndex.load(p)
    assert len(loaded) == 10
    text = p.read_text(encoding="utf-8").replace('"round_id": 108', '"round_id": 107', 1)
    p.write_text(text, encoding="utf-8")
    try:
        RoundIndex.load(p)
        raise AssertionError("应检出重复 round_id")
    except ValueError:
        pass
