"""human_gate 单元测试：未回执阻塞推进、周期末默认停止（完成判据第 5 条）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from human_gate import (HumanGateBook, HumanGateError,  # noqa: E402
                        require_next_cycle_approval)
from ledger import Ledger  # noqa: E402


def book(tmp_path):
    lg = Ledger(tmp_path / "e.jsonl")
    return lg, HumanGateBook(lg)


def test_request_then_receipt_lifecycle(tmp_path):
    lg, hg = book(tmp_path)
    hg.request("G-BUDGET-1", "budget", summary="CRO 报价待批",
               route_id="RT-WET", created_at="2026-12-29T00:00:00Z")
    assert hg.pending(lg.read_all()) == ["G-BUDGET-1"]
    hg.receipt("G-BUDGET-1", approved_by="pi@lab", scope=" Wet实验预算 ≤$25k",
               budget=25000, expires_at="2027-03-01",
               created_at="2026-12-29T01:00:00Z")
    assert hg.pending(lg.read_all()) == []


def test_receipt_requires_request_and_real_human(tmp_path):
    lg, hg = book(tmp_path)
    with pytest.raises(HumanGateError):
        hg.receipt("NOPE", approved_by="pi@lab", scope="x")
    hg.request("G-1", "ethics", summary="访谈知情同意")
    with pytest.raises(HumanGateError):
        hg.receipt("G-1", approved_by="agent", scope="x")  # 模型不能自我批准
    with pytest.raises(HumanGateError):
        hg.receipt("G-1", approved_by="pi@lab", scope="")


def test_unreceipted_gate_blocks_route(tmp_path):
    """未回执人审门阻塞相关路线推进。"""
    lg, hg = book(tmp_path)
    hg.request("G-EXT-1", "external_access", summary="BGCI 数据登录",
               route_id="RT-BGCI", created_at="2026-12-29T00:00:00Z")
    hg.assert_route_unblocked("RT-OTHER")  # 无关路线不受影响
    with pytest.raises(HumanGateError):
        hg.assert_route_unblocked("RT-BGCI")
    hg.receipt("G-EXT-1", approved_by="pi@lab", scope="只读访问 90 天")
    hg.assert_route_unblocked("RT-BGCI")   # 回执后解除


def test_regression_cycle_end_defaults_to_stop(tmp_path):
    """完成判据第 5 条：Gate 后不自动创建下一周期。"""
    lg, hg = book(tmp_path)
    with pytest.raises(HumanGateError):
        require_next_cycle_approval(lg.read_all())
    # 其他类型的回执不构成下一周期批准
    hg.request("G-PUB-1", "publication", summary="投稿批准")
    hg.receipt("G-PUB-1", approved_by="pi@lab", scope="允许投稿")
    with pytest.raises(HumanGateError):
        require_next_cycle_approval(lg.read_all())
    # 显式 human_decision + next_cycle 回执才放行
    hg.request("G-NEXT-1", "human_decision", summary="是否启动 cycle 2")
    hg.receipt("G-NEXT-1", approved_by="pi@lab", scope="next_cycle:start cycle2",
               created_at="2026-12-29T02:00:00Z")
    require_next_cycle_approval(lg.read_all())
