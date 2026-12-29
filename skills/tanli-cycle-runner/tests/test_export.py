"""export 单元测试：交接 manifest 独立重算 + 单一 state hash。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cycle_config as cc  # noqa: E402
from engine import CycleEngine  # noqa: E402
from export import build_export, verify_export  # noqa: E402
from ledger import Ledger  # noqa: E402
from round_index import RoundIndex  # noqa: E402


def _cycle(tmp_path):
    cfg = cc.freeze_config({
        "cycle_id": "x", "project_round_start": 1, "project_round_end": 2,
        "microcycle_pattern": "SS", "replan_offsets": [], "acceptance_criteria": ["x"],
    })
    idx = RoundIndex("x")
    for rid in (1, 2):
        idx.add({"round_id": rid, "cycle_round": rid, "round_type": "S",
                 "record_path": "rounds/R%d.md" % rid, "status": "planned",
                 "source_kind": "new"})
    lg = Ledger(tmp_path / "e.jsonl")
    eng = CycleEngine(tmp_path, cfg, lg, idx)
    for rid in (1, 2):
        p = eng.root / ("rounds/R%d.md" % rid)
        p.parent.mkdir(exist_ok=True)
        p.write_text("# r\n", encoding="utf-8")
        (eng.root / ("o%d.csv" % rid)).write_text("x\n", encoding="utf-8")
        eng.close_round(rid, record_path="rounds/R%d.md" % rid, summary="s",
                        artifact_paths=["o%d.csv" % rid],
                        created_at="2026-12-29T00:0%d:00Z" % rid)
    return cfg, idx, lg, eng


def test_export_manifest_roundtrip(tmp_path):
    cfg, idx, lg, eng = _cycle(tmp_path)
    out = tmp_path / "handoff"
    manifest = build_export(lg.read_all(), idx, cfg, tmp_path, out_dir=out,
                            state_hash=lg.state_hash(),
                            files_extra=["o1.csv"],
                            created_at="2026-12-29T03:00:00Z")
    assert manifest["manifest_sha256"]
    assert manifest["source_state_hash"] == lg.state_hash()
    assert verify_export(manifest, out) == []
    # 篡改交接文件 → 独立重算检出
    (out / "o1.csv").write_text("tampered\n", encoding="utf-8")
    assert verify_export(manifest, out)


def test_export_requires_single_state_hash(tmp_path):
    cfg, idx, lg, eng = _cycle(tmp_path)
    manifest = build_export(lg.read_all(), idx, cfg, tmp_path,
                            out_dir=tmp_path / "h", state_hash=lg.state_hash())
    manifest["source_state_hash"] = None
    assert any("missing-source-state-hash" in p for p in verify_export(manifest, tmp_path / "h"))
