"""合成演示端到端测试：examples/run_demo_cycle.py 按 SKILL.md 流程跑通。"""
import json
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent


def test_demo_cycle_runs_tool_driven(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-B", str(SKILL_ROOT / "examples" / "run_demo_cycle.py"),
         "--out", str(tmp_path)],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    summary = json.loads(proc.stdout[:proc.stdout.rindex("}") + 1])
    assert summary["rounds_closed"] == 20
    assert summary["audit"]["status"] == "pass"
    assert summary["process_acceptance"] == "met"
    assert summary["science_acceptance"]["validated_count"] == 0
    assert summary["chain_ok"] and summary["snapshot"]["verified"]
    # 全部数字来自重算：audit 计数与台账实际事件数一致
    counts = summary["audit"]["computed"]["counts"]
    assert counts["round.closed"] == 20
    assert counts["artifact.registered"] == 20
