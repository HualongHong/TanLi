"""trail_log 单元测试。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trail_log import TrailLog  # noqa: E402

FP = {"n_rows": 300, "n_cols": 9, "columns": "patient_id,age,...", "sha256": "abcd1234"}
RATINGS_V1 = {"P1": {"问题价值": 3, "数据支撑": 3, "新颖性潜力": 2, "可行性": 3},
              "P2": {"问题价值": 3, "数据支撑": 2, "新颖性潜力": 3, "可行性": 2}}
RATINGS_V2 = {"P1": {"问题价值": 3, "数据支撑": 3, "新颖性潜力": 2, "可行性": 3},
              "P2": {"问题价值": 3, "数据支撑": 3, "新颖性潜力": 3, "可行性": 4}}


@pytest.fixture
def log(tmp_path):
    t = TrailLog(tmp_path / "trail-log-demo.md", dataset_id="demo")
    t.init(FP, domain="心血管流行病学")
    return t


def test_init_creates_file(log, tmp_path):
    assert (tmp_path / "trail-log-demo.md").exists()
    text = log.read()
    assert "demo" in text and "abcd1234" in text


def test_init_idempotent(log):
    log.init({"n_rows": 1})
    assert "abcd1234" in log.read()  # 二次 init 不覆盖


def test_append_and_read(log):
    log.append_run("R1", "🟡", g1_decision="清洗后进入",
                   phase_outputs={"阶段一": "数据画像摘要"}, proposal_ratings=RATINGS_V1,
                   human_decisions=["选择 P1，否决 P2：样本量不足"])
    text = log.read()
    assert "R1" in text and "🟡" in text
    assert "选择 P1" in text
    assert "| P1 | 3/5 |" in text


def test_append_without_init_raises(tmp_path):
    t = TrailLog(tmp_path / "x.md")
    with pytest.raises(FileNotFoundError):
        t.append_run("R1", "🟢")


def test_get_run_ids(log):
    for rid in ("R1", "R2", "R3"):
        log.append_run(rid, "🟢")
    assert log.get_run_ids() == ["R1", "R2", "R3"]


def test_latest_ratings(log):
    log.append_run("R1", "🟡", proposal_ratings=RATINGS_V1)
    log.append_run("R2", "🟡", proposal_ratings=RATINGS_V2)
    assert log.get_latest_ratings("P2")["可行性"] == 4
    assert log.get_latest_ratings("P9") is None


def test_compare_proposal_versions(log):
    log.append_run("R1", "🟡", proposal_ratings=RATINGS_V1)
    log.append_run("R2", "🟡", proposal_ratings=RATINGS_V2)
    summary = log.compare_proposal_versions("P2")
    assert any("2/5 → 4/5（提升" in s for s in summary)
    flat = log.compare_proposal_versions("P1")
    assert any("保持 3/5" in s for s in flat)


def test_compare_insufficient_history(log):
    log.append_run("R1", "🟡", proposal_ratings=RATINGS_V1)
    assert "不足两次" in log.compare_proposal_versions("P1")[0]


def test_compress(log):
    for i in range(7):
        log.append_run(f"R{i+1}", "🟢", proposal_ratings=RATINGS_V1,
                       human_decisions=[f"决策{i+1}"])
    log.compress(max_runs=3)
    text = log.read()
    assert "历史运行摘要（已压缩）" in text
    _, _, archived_and_recent = text.partition("## 历史运行摘要")
    # 压缩区含早期运行 R1，但只保留摘要（不含具体决策文本）；近期运行 R5-R7 完整保留
    assert "R1" in archived_and_recent and "决策1" not in archived_and_recent
    assert "R7" in archived_and_recent and "决策5" in archived_and_recent


def test_atomic_write_leaves_no_tmp_litter(log, tmp_path):
    for i in range(7):
        log.append_run(f"R{i+1}", "🟢")
    log.compress(max_runs=3)
    leftovers = list(tmp_path.glob("*.tmp")) + list(tmp_path.glob("trail-log-demo.md.*.tmp"))
    assert leftovers == []
    # 压缩后的日志仍可被完整解析
    assert len(log.get_run_ids()) == 7
