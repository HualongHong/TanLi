"""data_gates 单元测试：状态机、降级模板、blocked 预算、重启触发。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from data_gates import (ALLOWED_BLOCKED_TEMPLATES, DataGateBook,  # noqa: E402
                        DataGateError)


def test_blocked_requires_verifiable_explanation():
    book = DataGateBook()
    with pytest.raises(DataGateError):
        book.update("GlobalDB", status="blocked", round_id=1)  # 无说明 = 糊过去
    gate = book.update("GlobalDB", status="blocked", round_id=1,
                       explanation="公开库仅含metadata，无浓度数据", owner="agent")
    assert gate["status"] == "blocked" and gate["changed_since"] in (True, False)


def test_unknown_status_rejected():
    book = DataGateBook()
    with pytest.raises(DataGateError):
        book.update("X", status="sorta-there", round_id=1)


def test_round_entry_requires_degraded_template():
    """blocked 数据只能落审计/敏感性/阴性模板（数据门禁决定轮次上限）。"""
    book = DataGateBook()
    book.update("GlobalDB", status="blocked", round_id=1, explanation="无原始数据")
    assert book.check_round_entry(["GlobalDB"], "audit") == []
    assert book.check_round_entry(["GlobalDB"], None)
    assert book.check_round_entry(["GlobalDB"], "main_experiment")
    for tpl in ALLOWED_BLOCKED_TEMPLATES:
        assert book.check_round_entry(["GlobalDB"], tpl) == []
    # 未建档数据集不得被引用
    assert any(p["rule"] == "DG-unknown-dataset"
               for p in book.check_round_entry(["NeverHeard"], "audit"))


def test_blocked_budget_and_reopen_trigger():
    book = DataGateBook()
    book.update("Ashumet", status="blocked", round_id=1, explanation="需DUA")
    book.set_blocked_budget("Ashumet", 3)
    for _ in range(3):
        book.track_blocked_round("R-SURF", "Ashumet")
    assert book.budget_violations() == []
    book.track_blocked_round("R-SURF", "Ashumet")
    violations = book.budget_violations()
    assert violations and violations[0]["rule"] == "DG-blocked-budget-exceeded"
    # 数据到达 + 重启条件 → 触发重开审查
    assert book.reopen_triggers() == []  # blocked 不触发
    book.update("Ashumet", status="complete", round_id=20,
                restart_condition="获得DUA后重开表面沉积路线")
    assert book.reopen_triggers() == ["Ashumet"]
