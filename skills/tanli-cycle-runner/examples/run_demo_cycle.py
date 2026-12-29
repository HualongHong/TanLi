#!/usr/bin/env python3
"""合成 20 轮长短轮周期演示：全程工具驱动，无手工账本。

运行：python3 examples/run_demo_cycle.py [--out DIR]
输出：周期摘要 JSON（数字全部来自 audit/acceptance 重算，非手写）。
"""
import argparse
import json
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "src"))

import acceptance  # noqa: E402
import audit  # noqa: E402
import cycle_config as cc  # noqa: E402
from data_gates import DataGateBook  # noqa: E402
from engine import CycleEngine  # noqa: E402
from ledger import Ledger  # noqa: E402
from review import build_review_pack  # noqa: E402
from round_index import RoundIndex  # noqa: E402
from snapshots import SnapshotStore  # noqa: E402


def five_step_record(rid, rtype, question):
    steps = ["目标回溯与覆盖审计", "发现与证据状态", "异常与支线",
             "缺口池与选择", "下一轮目标与路线指纹"]
    body = ["# ROUND %03d（%s）" % (rid, rtype), "",
            "本轮问题：%s" % question, ""]
    for i, s in enumerate(steps, start=1):
        body.append("## 第 %d 步 %s" % (i, s))
        body.append("- 合成演示内容（真实运行中由模型按 prompts/round-*.md 填写）。")
        body.append("")
    return "\n".join(body)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="工作区目录（默认新建临时目录）")
    args = ap.parse_args()
    root = Path(args.out) if args.out else Path(__import__("tempfile").mkdtemp(prefix="tanli-cycle-demo-"))
    root.mkdir(parents=True, exist_ok=True)

    cfg = cc.freeze_config({
        "cycle_id": "demo-20",
        "project_round_start": 1,
        "project_round_end": 20,
        "microcycle_pattern": "SSSSL",
        "replan_offsets": [10, 20],
        "acceptance_criteria": ["20 条轮次记录", "长轮 3 次重规划 2 次", "产物全部可追溯"],
        "goal_prompt": "prompts/system-prompt.md",
    }, frozen_at="2026-12-29T00:00:00Z")

    idx = RoundIndex(cfg["cycle_id"])
    expected = cc.expected_round_types(cfg)
    for offset, rid in enumerate(range(1, 21)):
        idx.add({"round_id": rid, "cycle_id": cfg["cycle_id"], "cycle_round": offset + 1,
                 "round_type": expected[offset],
                 "record_path": "rounds/ROUND_%03d.md" % rid,
                 "status": "planned", "source_kind": "new",
                 "route_id": "RT-DEMO"})

    ledger = Ledger(root / "ledger" / "events.jsonl")
    gates = DataGateBook()
    gates.update("SYNTH-DB", status="complete", round_id=0, explanation="合成数据")
    gates.update("EXT-DB", status="blocked", round_id=0, explanation="演示用：外部库仅 metadata")
    engine = CycleEngine(root, cfg, ledger, idx, gates, stall_threshold=3)

    (root / "rounds").mkdir(parents=True, exist_ok=True)
    (root / "artifacts").mkdir(parents=True, exist_ok=True)
    reviews = []
    for rid in range(1, 21):
        rtype = expected[rid - 1]
        spec = engine.plan_round(rid)
        (root / spec["record_path"]).write_text(
            five_step_record(rid, rtype, "合成问题 Q%d" % rid), encoding="utf-8")
        art = "artifacts/A%03d.csv" % rid
        (root / art).write_text("metric,value\nround,%d\n" % rid, encoding="utf-8")
        kwargs = {"record_path": spec["record_path"], "summary": "合成轮 %d" % rid,
                  "artifact_paths": [art], "route_id": "RT-DEMO",
                  "novelty": True, "created_at": "2026-12-29T%02d:00:00Z" % (rid % 24)}
        if rtype == "L":
            kwargs["artifact_type"] = "synthesis"
        if rtype == "R":
            kwargs["artifact_type"] = "replan"
        if rid == 6:  # 演示数据门禁：blocked 数据必须走降级模板
            kwargs["dataset_ids"] = ["EXT-DB"]
            kwargs["template_kind"] = "audit"
        engine.close_round(rid, **kwargs)
        if rid % 5 == 0:
            kind = "mini" if rid % 20 != 0 and rid % 10 != 0 else "anchor"
            reviews.append({"round": rid, "kind": kind,
                            "pack": build_review_pack(ledger.read_all(), idx, cfg, kind)})

    events = ledger.read_all()
    # 守门谓词演示：一条 limited、一条 negative，process met + 0 validated 合法
    claims = [
        {"claim_id": "D1", "status": "limited", "evidence_level": "computed",
         "limitations": ["合成数据"], "restart_condition": "真实数据到达后重估"},
        {"claim_id": "D2", "status": "negative", "evidence_level": "computed",
         "limitations": [], "restart_condition": None},
    ]
    result = acceptance.acceptance(events, idx, cfg, root, claims=claims)
    audit_result = audit.run_audit(events, idx, cfg, root)
    store = SnapshotStore(root / "snapshots")
    snap = store.create("gate-020", {"acceptance": result["process_acceptance"]["status"]},
                        source_state_hash=ledger.state_hash(), timepoint=20,
                        created_at="2026-12-29T23:00:00Z")

    summary = {
        "workspace": str(root),
        "rounds_closed": len([e for e in events if e["type"] == "round.closed"]),
        "reviews": [{"round": r["round"], "kind": r["kind"],
                     "closed_in_window": r["pack"]["computed"]["closed_in_window"]}
                    for r in reviews],
        "audit": {"status": audit_result["status"],
                  "computed": audit_result["computed"]},
        "process_acceptance": result["process_acceptance"]["status"],
        "science_acceptance": {"status": result["science_acceptance"]["status"],
                               "validated_count": result["science_acceptance"]["validated_count"]},
        "snapshot": {"id": snap["snapshot_id"], "verified": store.verify(snap["snapshot_id"]) == []},
        "ledger_state_hash": ledger.state_hash(),
        "chain_ok": ledger.verify_chain() == [],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    ok = (summary["rounds_closed"] == 20 and summary["audit"]["status"] == "pass"
          and summary["process_acceptance"] == "met"
          and summary["science_acceptance"]["validated_count"] == 0
          and summary["chain_ok"] and summary["snapshot"]["verified"])
    print("DEMO %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
