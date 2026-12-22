"""data_profile 单元测试。"""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from data_profile import profile_rows, profile_csv, to_markdown, sha256_file  # noqa: E402

HEADER = ["age", "bp", "group", "note"]
ROWS = [
    ["50", "120", "A", "x"],
    ["60", "140", "A", "y"],
    ["70", "160", "B", ""],
    ["80", "", "B", "z"],          # bp 缺失
    ["90", "200", "B", "w"],       # bp 高值
    ["NA", "110", "A", "v"],       # age 缺失
] * 10  # 扩到 60 行，满足相关计算最小样本


def _profile():
    return profile_rows(HEADER, ROWS)


def test_dataset_shape():
    p = _profile()
    assert p["dataset"]["n_rows"] == 60
    assert p["dataset"]["n_cols"] == 4
    assert p["dataset"]["columns"] == HEADER


def test_missing_detection():
    p = _profile()
    assert p["columns"]["bp"]["missing"] == 10       # 每 6 行 1 个缺失
    assert p["columns"]["age"]["missing"] == 10
    assert p["columns"]["note"]["missing"] == 10     # 空串视为缺失
    assert p["columns"]["age"]["missing_rate"] == pytest.approx(0.1667, abs=1e-4)


def test_numeric_stats():
    p = _profile()
    s = p["columns"]["bp"]["stats"]
    assert s["min"] == 110
    assert s["max"] == 200
    assert s["median"] == 140           # 有效值 [110,120,140,160,200]×10，n=50
    assert s["mean"] == 146


def test_categorical_top5():
    p = _profile()
    g = p["columns"]["group"]
    assert g["type"] == "categorical"
    counts = {t["value"]: t["count"] for t in g["top5"]}
    assert counts == {"A": 30, "B": 30}


def test_outlier_iqr():
    # 独立构造：1..20 加一个极端值 100 → 恰好 1 个 IQR 异常
    header = ["x"]
    rows = [[str(i)] for i in range(1, 21)] + [["100"]]
    p = profile_rows(header, rows)
    assert p["columns"]["x"]["outliers_iqr"] == 1


def test_correlation_pairs():
    p = _profile()
    pairs = {(c["col_a"], c["col_b"]) for c in p["correlations"]}
    # age 与 bp 在构造数据中相关（剔除缺失对后）
    assert ("age", "bp") in pairs


def test_correlation_pairs_skip_missing_symmetric():
    # 成对相关必须双侧剔除不可解析值（NA/空串/文本），且与逐对解析语义一致
    header = ["a", "b"]
    n_valid = 35  # >= CORR_MIN_PAIRS
    xs = [str(i) for i in range(n_valid)] + ["NA", "", "bad", "-", "."]
    ys = [str(2 * i + 1) for i in range(n_valid)] + ["7", "9", "zzz", "0", "1"]
    p = profile_rows(header, [list(t) for t in zip(xs, ys)])
    (corr,) = [c for c in p["correlations"] if {c["col_a"], c["col_b"]} == {"a", "b"}]
    assert corr["n_pairs"] == n_valid
    assert abs(corr["r"] - 1.0) < 1e-9  # y = 2x + 1 完美线性


def test_quality_grade():
    p = _profile()
    # 最大缺失率 1/6 ≈ 16.7% → 🟡
    assert p["quality_grade"] == "🟡"


def test_quality_grade_blocked():
    header = ["y", "x"]
    rows = [["1", "2"]] * 30
    for r in rows[:8]:
        r[0] = ""          # y 缺失 > 20% → 🔴
    assert profile_rows(header, rows)["quality_grade"] == "🔴"


def test_markdown_render():
    md = to_markdown(_profile())
    assert "# 数据画像" in md
    assert "| age |" in md
    assert "质量分级" in md


def test_csv_roundtrip(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
    p = profile_csv(f)
    assert p["dataset"]["n_rows"] == 2
    assert p["dataset"]["sha256"] == sha256_file(f)


def test_cli_json(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("a,b\n1,x\n2,y\n3,z\n", encoding="utf-8")
    script = Path(__file__).resolve().parent.parent / "src" / "data_profile.py"
    r = subprocess.run([sys.executable, str(script), str(f), "--format", "json"],
                       capture_output=True, text=True)
    assert r.returncode == 0
    data = json.loads(r.stdout)
    assert data["dataset"]["n_rows"] == 3


def test_cli_missing_file():
    script = Path(__file__).resolve().parent.parent / "src" / "data_profile.py"
    r = subprocess.run([sys.executable, str(script), "nope.csv"],
                       capture_output=True)
    assert r.returncode == 1


def test_example_dataset():
    """示例数据（若存在）应能完整画像。"""
    example = Path(__file__).resolve().parent.parent / "examples" / "demo_health.csv"
    if not example.exists():
        pytest.skip("示例数据不存在")
    p = profile_csv(example)
    assert p["dataset"]["n_rows"] == 300
    assert p["dataset"]["n_cols"] == 9
    assert p["columns"]["income"]["missing_rate"] > 0.2
    assert p["quality_grade"] in ("🟡", "🔴")
