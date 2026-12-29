"""review 单元测试：评审包数字全部重算、mini/anchor 结构、覆盖矩阵。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cycle_config as cc  # noqa: E402
from engine import CycleEngine  # noqa: E402
from ledger import Ledger  # noqa: E402
from review import build_review_pack  # noqa: E402
from round_index import RoundIndex  # noqa: E402
from data_gates import DataGateBook  # noqa: E402


def setup(tmp_path, n_rounds=6):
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
                 "source_kind": "new", "route_id": "RT-1" if rid % 2 else "RT-2"})
    lg = Ledger(tmp_path / "events.jsonl")
    eng = CycleEngine(tmp_path, cfg, lg, idx, DataGateBook())
    for rid in range(1, n_rounds + 1):
        rel = "rounds/R%02d.md" % rid
        p = eng.root / rel
        p.parent.mkdir(exist_ok=True)
        p.write_text("# r\n", encoding="utf-8")
        (eng.root / ("o%d.csv" % rid)).write_text("x\n", encoding="utf-8")
        eng.close_round(rid, record_path=rel, summary="s%d" % rid,
                        artifact_paths=["o%d.csv" % rid],
                        created_at="2026-12-29T00:%02d:00Z" % rid)
    return cfg, idx, lg


def test_mini_pack_computed_counts_and_skeleton(tmp_path):
    cfg, idx, lg = setup(tmp_path, n_rounds=6)
    pack = build_review_pack(lg.read_all(), idx, cfg, "mini")
    assert pack["kind"] == "mini"
    assert pack["window_rounds"] == [2, 3, 4, 5, 6]
    assert pack["computed"]["counts"]["round.closed"] == 6
    assert pack["computed"]["counts"]["artifact.registered"] == 6
    assert pack["computed"]["duplicate_paths"] == {}
    skeleton = pack["next_window_plan_skeleton"]
    assert skeleton[0]["round_id"] == 7 and skeleton[0]["round_type"] == "S"
    assert len(pack["index_violations"]) == 0


def test_anchor_pack_coverage_matrix(tmp_path):
    cfg, idx, lg = setup(tmp_path, n_rounds=6)
    pack = build_review_pack(lg.read_all(), idx, cfg, "anchor")
    assert pack["kind"] == "anchor"
    assert pack["computed"]["closed_in_window"] == 6
    assert pack["coverage"]["by_type"] == {"S": 5, "L": 1, "R": 0}  # R1-R4 S、R5 L
    assert pack["coverage"]["by_route"] == {"RT-1": 3, "RT-2": 3}
    assert any("新方向" in a for a in pack["required_actions"])
    assert any("查重" in a for a in pack["required_actions"])


def test_duplicate_paths_surface_in_pack(tmp_path):
    cfg, idx, lg = setup(tmp_path, n_rounds=3)
    eng = CycleEngine(tmp_path, cfg, lg, idx, DataGateBook())
    rel = "rounds/R04.md"
    (eng.root / rel).write_text("# r\n", encoding="utf-8")
    (eng.root / "shared.csv").write_text("x\n", encoding="utf-8")
    eng.close_round(4, record_path=rel, summary="dup", artifact_paths=["shared.csv"],
                    created_at="2026-12-29T00:09:00Z")
    (eng.root / "rounds/R05.md").write_text("# r\n", encoding="utf-8")
    eng.close_round(5, record_path="rounds/R05.md", summary="dup2",
                    artifact_paths=["shared.csv"],
                    created_at="2026-12-29T00:10:00Z")
    pack = build_review_pack(lg.read_all(), idx, cfg, "mini")
    assert "shared.csv" in pack["computed"]["duplicate_paths"]
