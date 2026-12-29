"""gates 单元测试：守门谓词对真实事故样例 100% 命中、对合法样例 0 误报。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gates import (g01_proxy_not_measured, g02_threshold_needs_ci,  # noqa: E402
                   g03_no_causation_without_design, g04_missing_not_zero,
                   g05_negative_preserved, g06_external_independence,
                   run_claim_predicates)


def test_g01_proxy_flux_not_measured():
    """事故样例：代理通量（浓度×沉积速率×假设干容重）写成实测通量。"""
    bad = {"claim_id": "F1", "evidence_level": "proxy", "stated_as": "measured"}
    assert g01_proxy_not_measured(bad)
    good = {"claim_id": "F1", "evidence_level": "proxy", "stated_as": "proxy"}
    assert g01_proxy_not_measured(good) == []
    good2 = {"claim_id": "F2", "evidence_level": "measured", "stated_as": "measured"}
    assert g01_proxy_not_measured(good2) == []


def test_g02_threshold_needs_ci():
    """事故样例：阈值不带不确定区间。"""
    assert g02_threshold_needs_ci({"claim_id": "C1", "kind": "threshold"})
    assert g02_threshold_needs_ci({"claim_id": "C1", "kind": "threshold",
                                   "interval": "[0.12, 0.31]"}) == []
    assert g02_threshold_needs_ci({"claim_id": "C2", "kind": "point_estimate"}) == []


def test_g03_correlation_not_causation():
    """事故样例：政策/关联层结论写成因果。"""
    bad = {"claim_id": "C3", "statement_kind": "causal", "design": "observational"}
    assert g03_no_causation_without_design(bad)
    ok = {"claim_id": "C3", "statement_kind": "causal", "design": "natural_experiment"}
    assert g03_no_causation_without_design(ok) == []
    ok2 = {"claim_id": "C4", "statement_kind": "associational", "design": "observational"}
    assert g03_no_causation_without_design(ok2) == []


def test_g04_missing_not_zero():
    """事故样例：缺失数据集报成 0（国家法律编码 3.7% 被当 0 类）。"""
    bad = {"claim_id": "C5", "value": 0, "data_status": "missing"}
    assert g04_missing_not_zero(bad)
    ok = {"claim_id": "C5", "value": 0, "data_status": "complete"}
    assert g04_missing_not_zero(ok) == []
    ok2 = {"claim_id": "C6", "value": None, "data_status": "blocked"}
    assert g04_missing_not_zero(ok2) == []


def test_g05_negative_preserved_on_correction():
    """事故对策：阴性/受阻在无证据升级时不得翻成正面。"""
    before = {"C7": {"status": "negative"}, "C8": {"status": "blocked"}}
    flip = {"claim_id": "C7", "new_status": "validated"}
    assert g05_negative_preserved(before, flip)
    legit = {"claim_id": "C8", "new_status": "supported", "evidence_upgraded": True}
    assert g05_negative_preserved(before, legit) == []
    refine = {"claim_id": "C7", "new_status": "limited_negative"}
    assert g05_negative_preserved(before, refine) == []


def test_g06_external_independence():
    """事故样例：Rhone 外核与内部核心同点 0.0 km、同源，独立外部核 5→4。"""
    records = [
        {"source_id": "int-16|C1", "claimed_independent": True,
         "site_id": "16|C1", "coord": (43.3, 4.9)},
        {"source_id": "rhone-core", "claimed_independent": True,
         "site_id": "16|C1", "coord": (43.3, 4.9)},
        {"source_id": "other", "claimed_independent": True,
         "site_id": "X9", "coord": (41.0, 2.1)},
    ]
    problems = g06_external_independence(records)
    assert len(problems) == 1 and problems[0]["rule"] == "G06-independence-duplicate"
    # 坐标缺省也被拦（不允许带 None 键蒙混）
    incomplete = [{"source_id": "s", "claimed_independent": True,
                   "site_id": None, "coord": None}]
    assert g06_external_independence(incomplete)[0]["rule"] == "G06-independence-incomplete-key"
    # 声明非独立的数据源不参与查重
    not_independent = [
        {"source_id": "a", "claimed_independent": False, "site_id": "S", "coord": (1.0, 1.0)},
        {"source_id": "b", "claimed_independent": False, "site_id": "S", "coord": (1.0, 1.0)},
    ]
    assert g06_external_independence(not_independent) == []


def test_run_claim_predicates_aggregates_rules():
    claims = [
        {"claim_id": "ok1", "evidence_level": "measured", "stated_as": "measured",
         "kind": "threshold", "interval": "[1,2]"},
        {"claim_id": "bad1", "evidence_level": "proxy", "stated_as": "measured"},
        {"claim_id": "bad2", "value": 0, "data_status": "unknown"},
    ]
    violations = run_claim_predicates(claims)
    rules = {v["rule"] for v in violations}
    assert rules == {"G01-proxy-as-measured", "G04-missing-as-zero"}
    objs = {v["object"] for v in violations}
    assert objs == {"bad1", "bad2"}
