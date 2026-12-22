"""
Trail-Blazer 数据画像模块。

对 CSV/Excel 数据集生成结构化画像：字段类型、缺失率、异常值、
分布摘要与相关字段对。仅使用 Python 标准库，可在任意宿主环境运行。

画像只输出统计量，不输出原始数据行，符合 TANLI 套件隐私约定。

用法：
    python data_profile.py <数据文件> [--format json|markdown] [--top-corr 10]

数据指纹（行数、列数、列名、SHA-256）用于日志标识数据集版本。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path

# 类型推断阈值
MAX_CATEGORICAL_CARDINALITY = 20       # 唯一值 <= 20 视为类别（若非全数值）
MISSING_TOKENS = {"", "NA", "N/A", "null", "None", "nan", "NaN", "-", "."}
IQR_K = 1.5                            # 异常值判定倍数
CORR_MIN_ABS = 0.3                     # 相关对输出阈值
CORR_MIN_PAIRS = 30                    # 相关计算的最小有效样本对数


# ---------------------------------------------------------------- 基础工具

def _is_missing(value: str) -> bool:
    return value is None or value.strip() in MISSING_TOKENS


def _to_float(value: str) -> float | None:
    """尝试解析为浮点数；失败返回 None（文本值）。"""
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def sha256_file(path: str | Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def _quantile(sorted_vals: list[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    n = len(sorted_vals)
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < CORR_MIN_PAIRS:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:      # 常量列无相关
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / math.sqrt(sxx * syy)


# ---------------------------------------------------------------- 画像核心

def _classify_column(values: list[str], numeric_count: int, total: int) -> str:
    """根据取值内容推断列类型。"""
    if total == 0:
        return "empty"
    if numeric_count == total:
        return "numeric"
    if numeric_count == 0:
        uniques = {v for v in values if not _is_missing(v)}
        if len(uniques) <= MAX_CATEGORICAL_CARDINALITY:
            return "categorical"
        return "text"
    # 混合：超过 80% 数值按数值处理并报告混合风险
    return "numeric" if numeric_count / total >= 0.8 else "text"


def profile_rows(header: list[str], rows: list[list[str]]) -> dict:
    """核心画像逻辑：与文件读取解耦，便于测试。"""
    n_rows = len(rows)
    n_cols = len(header)
    columns: dict[str, dict] = {}

    # 列索引 -> 原始字符串值
    col_values: dict[int, list[str]] = {i: [] for i in range(n_cols)}
    for row in rows:
        for i in range(n_cols):
            col_values[i].append(row[i] if i < len(row) else "")

    numeric_data: dict[str, list[float]] = {}
    missing_per_row_holes = 0  # 记录缺列行数

    for i, name in enumerate(header):
        vals = col_values[i]
        total = len(vals)
        missing = sum(1 for v in vals if _is_missing(v))
        non_missing = [v for v in vals if not _is_missing(v)]
        nums = [_to_float(v) for v in non_missing]
        numeric_vals = [v for v in nums if v is not None]
        numeric_count = len(numeric_vals)

        col_type = _classify_column(non_missing, numeric_count, len(non_missing)) if non_missing else "empty"
        # ID 列识别：逐行唯一 +（列名疑似 ID 或取值近似连续序号）→ 视为标识符
        if non_missing:
            n_uniques = len(set(non_missing))
            name_id_like = name.lower() == "id" or name.lower().endswith("_id")
            serial_like = False
            if col_type == "numeric" and n_uniques == len(non_missing) == total:
                ints = [float(v) for v in non_missing]
                if all(v.is_integer() for v in ints):
                    serial_like = (max(ints) - min(ints) + 1) <= 1.1 * total
            if n_uniques == len(non_missing) and (name_id_like or serial_like):
                col_type = "id"

        info: dict = {
            "type": col_type,
            "missing": missing,
            "missing_rate": round(missing / total, 4) if total else 0.0,
            "unique": len(set(non_missing)),
        }

        if col_type == "numeric" and numeric_vals:
            sv = sorted(numeric_vals)
            n = len(sv)
            mean = sum(sv) / n
            std = math.sqrt(sum((x - mean) ** 2 for x in sv) / n) if n > 1 else 0.0
            q1 = _quantile(sv, 0.25)
            q3 = _quantile(sv, 0.75)
            iqr = (q3 - q1) if q1 is not None and q3 is not None else 0.0
            lo, hi = q1 - IQR_K * iqr, q3 + IQR_K * iqr
            outliers = sum(1 for x in sv if x < lo or x > hi)
            info["stats"] = {
                "min": sv[0], "q1": round(q1, 4), "median": round(_quantile(sv, 0.5), 4),
                "mean": round(mean, 4), "q3": round(q3, 4), "max": sv[-1],
                "std": round(std, 4),
            }
            info["outliers_iqr"] = outliers
            numeric_data[name] = numeric_vals
        elif col_type in ("categorical", "text") and non_missing:
            freq: dict[str, int] = {}
            for v in non_missing:
                freq[v] = freq.get(v, 0) + 1
            top = sorted(freq.items(), key=lambda kv: -kv[1])[:5]
            info["top5"] = [{"value": k, "count": c, "pct": round(c / len(non_missing), 4)}
                            for k, c in top]
            if len(set(non_missing)) == 1:
                info["constant"] = True
        columns[name] = info

    # 重复行（基于原始行文本）
    row_keys = [tuple((r[i] if i < len(r) else "") for i in range(n_cols)) for r in rows]
    duplicate_rows = n_rows - len(set(row_keys))

    # 相关字段对（基于有效成对样本）
    # 每列先整体预解析一次，避免列对组合级的重复 float 解析（O(k²·n) → O(k·n)）
    corr_pairs = []
    names = list(numeric_data.keys())
    idx_of = {name: i for i, name in enumerate(header)}
    parsed_cols: dict[str, list[float | None]] = {
        name: [_to_float(v) for v in col_values[idx_of[name]]] for name in names
    }
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            xs, ys = [], []
            for fa, fb in zip(parsed_cols[names[a]], parsed_cols[names[b]]):
                if fa is not None and fb is not None:
                    xs.append(fa)
                    ys.append(fb)
            r = _pearson(xs, ys)
            if r is not None and abs(r) >= CORR_MIN_ABS:
                corr_pairs.append({"col_a": names[a], "col_b": names[b],
                                   "r": round(r, 4), "n_pairs": len(xs)})
    corr_pairs.sort(key=lambda p: -abs(p["r"]))
    top_corr = corr_pairs[:10]

    # 质量分级（🟢/🟡/🔴）
    worst = "🟢"
    for info in columns.values():
        mr = info["missing_rate"]
        if mr > 0.2:
            worst = "🔴"
        elif mr > 0.1 and worst != "🔴":
            worst = "🟡"
    if n_rows < 30:
        worst = "🔴" if worst != "🔴" else worst
    elif n_rows < 100 and worst == "🟢":
        worst = "🟡"

    return {
        "dataset": {
            "n_rows": n_rows,
            "n_cols": n_cols,
            "columns": header,
            "duplicate_rows": duplicate_rows,
        },
        "columns": columns,
        "correlations": top_corr,
        "quality_grade": worst,
    }


def profile_csv(path: str | Path) -> dict:
    """读取 CSV 文件并生成画像（UTF-8 with BOM 兼容）。"""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    if not rows:
        raise ValueError("文件为空或无表头")
    profile = profile_rows(rows[0], rows[1:])
    profile["dataset"]["file"] = str(path)
    profile["dataset"]["sha256"] = sha256_file(path)
    return profile


# ---------------------------------------------------------------- 输出渲染

def to_markdown(profile: dict) -> str:
    d = profile["dataset"]
    lines = [
        "# 数据画像",
        "",
        f"- 文件：`{d.get('file', '(内存数据)')}`",
        f"- 规模：{d['n_rows']} 行 × {d['n_cols']} 列；重复行 {d['duplicate_rows']}",
        f"- 质量分级：**{profile['quality_grade']}**",
    ]
    if "sha256" in d:
        lines.append(f"- SHA-256：`{d['sha256'][:16]}...`")
    lines += ["", "| 列名 | 类型 | 缺失率 | 唯一值 | 分布摘要 |", "|------|------|--------|--------|----------|"]
    for name, info in profile["columns"].items():
        if info["type"] == "numeric":
            s = info["stats"]
            summary = (f"min={s['min']}, q1={s['q1']}, med={s['median']}, "
                       f"mean={s['mean']}, q3={s['q3']}, max={s['max']}, std={s['std']}；"
                       f"IQR 异常值 {info['outliers_iqr']} 个")
        elif info["type"] in ("categorical", "text"):
            top = "；".join(f"{t['value']}({t['pct']:.0%})" for t in info.get("top5", []))
            summary = f"Top5：{top}" + ("；常量列" if info.get("constant") else "")
        else:
            summary = "—"
        lines.append(f"| {name} | {info['type']} | {info['missing_rate']:.1%} "
                     f"| {info['unique']} | {summary} |")
    if profile["correlations"]:
        lines += ["", "| 字段 A | 字段 B | Pearson r | 有效对 |", "|--------|--------|-----------|--------|"]
        for p in profile["correlations"]:
            lines.append(f"| {p['col_a']} | {p['col_b']} | {p['r']} | {p['n_pairs']} |")
    else:
        lines += ["", "（无 |r| ≥ %.1f 的数值字段对）" % CORR_MIN_ABS]
    return "\n".join(lines)


# ---------------------------------------------------------------- 命令行

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trail-Blazer 数据画像（纯标准库）")
    parser.add_argument("file", help="CSV 数据文件路径")
    parser.add_argument("--format", choices=["json", "markdown"], default="markdown")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print(f"错误：文件不存在 {path}", file=sys.stderr)
        return 1
    profile = profile_csv(path)
    # Windows 控制台默认编码可能为 GBK，强制 UTF-8 输出（含 emoji 质量分级）
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.format == "json":
        print(json.dumps(profile, ensure_ascii=False, indent=2))
    else:
        print(to_markdown(profile))
    return 0


if __name__ == "__main__":
    sys.exit(main())
