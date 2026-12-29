"""engine 单元测试：计划推导、关闭事务、轮级门禁（#5）、L 轮约束、stall 强制。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cycle_config as cc  # noqa: E402
from data_gates import DataGateBook  # noqa: E402
from engine import CycleEngine, RoundRefused  # noqa: E402
from ledger import Ledger  # noqa: E402
from round_index import RoundIndex  # noqa: E402


def make_engine(tmp_path, *, stall_threshold=3):
    cfg = cc.freeze_config({
        "cycle_id": "demo", "project_round_start": 1, "project_round_end": 10,
        "microcycle_pattern": "SSSSL", "replan_offsets": [10],
        "acceptance_criteria": ["demo"],
    })
    idx = RoundIndex("demo")
    for offset, rid in enumerate(range(1, 11)):
        rtype = cc.expected_round_types(cfg)[offset]
        idx.add({"round_id": rid, "cycle_round": offset + 1, "round_type": rtype,
                 "record_path": "rounds/R%02d.md" % rid, "status": "planned",
                 "source_kind": "new"})
    lg = Ledger(tmp_path / "events.jsonl")
    eng = CycleEngine(tmp_path, cfg, lg, idx, DataGateBook(),
                      stall_threshold=stall_threshold)
    return eng, cfg, idx, lg


def write_record(eng, rel):
    p = eng.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# record\n", encoding="utf-8")


def test_plan_derives_type_from_index_not_filename():
    eng, *_ = make_engine(Path.cwd())
    s = eng.plan_round(1)
    l = eng.plan_round(5)
    r = eng.plan_round(10)
    assert s["round_type"] == "S" and l["round_type"] == "L" and r["round_type"] == "R"
    assert l["short_round_ids"] == [1, 2, 3, 4]
    assert 1 in r["window_round_ids"] and 10 in r["window_round_ids"]
    assert any("只综合" in c for c in l["constraints"])
    assert any("不新拟合" in c for c in r["constraints"])


def test_close_round_registers_artifacts_in_one_transaction(tmp_path):
    eng, *_ = make_engine(tmp_path)
    write_record(eng, "rounds/R01.md")
    (eng.root / "out.csv").write_text("x\n", encoding="utf-8")
    events = eng.close_round(1, record_path="rounds/R01.md", summary="done",
                             artifact_paths=["out.csv"],
                             created_at="2026-12-29T00:00:00Z")
    types = [e["type"] for e in events]
    assert types == ["artifact.registered", "round.closed"]
    assert eng.ledger.verify_chain() == []
    assert eng.index.get(1)["status"] == "closed"


def test_regression_close_without_artifact_refused(tmp_path):
    """反模式 #5：无产物指针的"有发现"不算有效轮。"""
    eng, *_ = make_engine(tmp_path)
    write_record(eng, "rounds/R01.md")
    with pytest.raises(RoundRefused):
        eng.close_round(1, record_path="rounds/R01.md", summary="只有想法",
                        artifact_paths=[])


def test_regression_close_without_record_refused(tmp_path):
    eng, *_ = make_engine(tmp_path)
    (eng.root / "out.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(RoundRefused):
        eng.close_round(1, record_path="rounds/R01.md", summary="x",
                        artifact_paths=["out.csv"])


def test_long_round_refuses_new_experiment(tmp_path):
    """长轮只综合：以综合为名再开大搜索被硬拒。"""
    eng, *_ = make_engine(tmp_path)
    write_record(eng, "rounds/R05.md")
    (eng.root / "o.csv").write_text("x\n", encoding="utf-8")
    with pytest.raises(RoundRefused):
        eng.close_round(5, record_path="rounds/R05.md", summary="综合",
                        artifact_paths=["o.csv"], new_experiment=True)
    eng.close_round(5, record_path="rounds/R05.md", summary="综合",
                    artifact_paths=["o.csv"], new_experiment=False)
    assert eng.index.get(5)["status"] == "closed"


def test_data_gate_blocks_normal_template(tmp_path):
    eng, *_ = make_engine(tmp_path)
    write_record(eng, "rounds/R01.md")
    (eng.root / "o.csv").write_text("x\n", encoding="utf-8")
    eng.gates.update("GlobalDB", status="blocked", round_id=1, explanation="无原始数据")
    with pytest.raises(RoundRefused):
        eng.close_round(1, record_path="rounds/R01.md", summary="主实验",
                        artifact_paths=["o.csv"], dataset_ids=["GlobalDB"],
                        template_kind="main_experiment")
    eng.close_round(1, record_path="rounds/R01.md", summary="审计",
                    artifact_paths=["o.csv"], dataset_ids=["GlobalDB"],
                    template_kind="audit")


def test_stall_forces_counter_or_organize(tmp_path):
    """连续 stall_threshold 轮无新增 → 强制反证/整理 + stall.blocked 事件。"""
    eng, *_ = make_engine(tmp_path, stall_threshold=2)
    for rid in (1, 2):
        write_record(eng, "rounds/R%02d.md" % rid)
        (eng.root / ("o%d.csv" % rid)).write_text("x\n", encoding="utf-8")
        eng.close_round(rid, record_path="rounds/R%02d.md" % rid, summary="空转",
                        artifact_paths=["o%d.csv" % rid], novelty=False,
                        created_at="2026-12-29T00:0%d:00Z" % rid)
    types = [e["type"] for e in eng.ledger.read_all()]
    assert "stall.blocked" in types
    spec = eng.plan_round(3)
    assert spec["forced_kind"] == "counter_or_organize"
    # 有新增后解除强制
    write_record(eng, "rounds/R03.md")
    (eng.root / "o3.csv").write_text("x\n", encoding="utf-8")
    eng.close_round(3, record_path="rounds/R03.md", summary="反证整理",
                    artifact_paths=["o3.csv"], novelty=True,
                    created_at="2026-12-29T00:09:00Z")
    assert eng.plan_round(4)["forced_kind"] is None
