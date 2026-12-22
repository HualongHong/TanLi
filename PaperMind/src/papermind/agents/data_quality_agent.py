"""Agent A1.1: 数据质量分析 Agent.

生成数据画像 JSON 与 HTML 质量报告，支撑工作流阶段一。
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from jinja2 import Template

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase

warnings.filterwarnings("ignore", category=RuntimeWarning)

HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <title>数据质量报告 - {{ dataset_info.file_name }}</title>
    <style>
        body { font-family: "Segoe UI", "Microsoft YaHei", sans-serif; margin: 2em; color: #333; }
        h1, h2 { color: #2c3e50; border-bottom: 2px solid #ecf0f1; padding-bottom: .3em; }
        table { border-collapse: collapse; width: 100%; margin: 1em 0; font-size: .9em; }
        th, td { border: 1px solid #ddd; padding: 8px; text-align: left; }
        th { background-color: #f4f6f7; }
        .metric { display: inline-block; min-width: 160px; margin: .5em 1em .5em 0; }
        .metric strong { font-size: 1.4em; color: #2980b9; }
        .flag-high { color: #c0392b; font-weight: bold; }
        .flag-mid { color: #d35400; font-weight: bold; }
        .flag-low { color: #27ae60; }
        pre { background: #f8f9fa; padding: 1em; overflow-x: auto; }
        .section { margin-bottom: 2em; }
    </style>
</head>
<body>
    <h1>数据质量报告</h1>
    <div class="section">
        <p><strong>文件：</strong>{{ dataset_info.file_path }}</p>
        <div class="metric"><strong>{{ dataset_info.n_rows }}</strong><br>行数</div>
        <div class="metric"><strong>{{ dataset_info.n_cols }}</strong><br>列数</div>
        <div class="metric"><strong>{{ "%.2f"|format(dataset_info.memory_mb) }}</strong><br>内存 (MB)</div>
        <div class="metric"><strong>{{ dataset_info.file_type }}</strong><br>文件类型</div>
    </div>

    <div class="section">
        <h2>预处理建议</h2>
        {% if preprocessing_recommendations %}
        <table>
            <tr><th>变量</th><th>问题</th><th>建议</th><th>优先级</th></tr>
            {% for rec in preprocessing_recommendations %}
            <tr>
                <td>{{ rec.var }}</td>
                <td>{{ rec.issue }}</td>
                <td>{{ rec.action }}</td>
                <td class="flag-{{ 'high' if rec.priority == 'high' else 'mid' }}">{{ rec.priority }}</td>
            </tr>
            {% endfor %}
        </table>
        {% else %}
        <p>未发现严重质量问题。</p>
        {% endif %}
    </div>

    <div class="section">
        <h2>变量画像</h2>
        <table>
            <tr>
                <th>变量名</th>
                <th>推断类型</th>
                <th>存储类型</th>
                <th>缺失 %</th>
                <th>唯一值</th>
                <th>均值 / 中位数</th>
                <th>标准差</th>
                <th>偏度</th>
                <th>峰度</th>
                <th>IQR 异常值</th>
                <th>Z-score 异常值</th>
                <th>建议</th>
            </tr>
            {% for v in variables %}
            <tr>
                <td>{{ v.name }}</td>
                <td>{{ v.type_inferred }}</td>
                <td>{{ v.storage_type }}</td>
                <td class="flag-{{ 'high' if v.missing_pct > 30 else ('mid' if v.missing_pct > 5 else 'low') }}">{{ "%.2f"|format(v.missing_pct) }}%</td>
                <td>{{ v.n_unique }}</td>
                <td>{{ "%.3f"|format(v.mean) if v.mean is not none else '-' }} / {{ "%.3f"|format(v.median) if v.median is not none else '-' }}</td>
                <td>{{ "%.3f"|format(v.std) if v.std is not none else '-' }}</td>
                <td>{{ "%.3f"|format(v.skewness) if v.skewness is not none else '-' }}</td>
                <td>{{ "%.3f"|format(v.kurtosis) if v.kurtosis is not none else '-' }}</td>
                <td>{{ v.outliers_iqr }}</td>
                <td>{{ v.outliers_zscore }}</td>
                <td>{{ v.suggested_action }}</td>
            </tr>
            {% endfor %}
        </table>
    </div>

    <div class="section">
        <h2>共线性初筛 (VIF)</h2>
        {% if multicollinearity.high_vif_pairs %}
        <p>检测到以下高共线性变量对（VIF &gt; {{ multicollinearity.vif_threshold }}）：</p>
        <ul>
            {% for pair in multicollinearity.high_vif_pairs %}
            <li>{{ pair[0] }} ↔ {{ pair[1] }} (VIF = {{ "%.2f"|format(pair[2]) }})</li>
            {% endfor %}
        </ul>
        {% else %}
        <p>未检测到显著共线性问题。</p>
        {% endif %}
    </div>

    <div class="section">
        <h2>原始画像 JSON</h2>
        <pre>{{ profile_json }}</pre>
    </div>
</body>
</html>
"""


@dataclass
class VariableProfile:
    """单个变量的画像条目。"""

    name: str
    type_inferred: str
    storage_type: str
    missing_pct: float
    missing_pattern: str = "unknown"
    n_unique: int = 0
    mean: Optional[float] = None
    median: Optional[float] = None
    std: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    skewness: Optional[float] = None
    kurtosis: Optional[float] = None
    outliers_iqr: int = 0
    outliers_zscore: int = 0
    suggested_action: str = "keep"


class DataQualityAgent(AgentBase):
    """A1.1 数据质量分析 Agent.

    输入:
        - input_data_path: str 原始数据文件路径，支持 .csv, .xlsx, .sav, .dta, .parquet
    输出:
        - data_quality_report.html: 可视化质量报告
        - data_profile.json: 机器可读数据画像
    """

    agent_id: str = "A1.1"
    name: str = "数据质量分析 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "input_data_path": {
                "type": "string",
                "description": "原始数据文件路径",
            },
        },
        "required": ["input_data_path"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "data_quality_report.html": {"type": "string"},
            "data_profile.json": {"type": "string"},
        },
        "required": ["data_quality_report.html", "data_profile.json"],
    }
    required_capabilities: List[str] = ["file_io", "statistics", "visualization"]

    # 可配置阈值
    MISSING_HIGH_PCT: float = 30.0
    MISSING_MID_PCT: float = 5.0
    VIF_THRESHOLD: float = 5.0
    ZSCORE_THRESHOLD: float = 3.0

    def execute(self, inputs: AgentInput) -> AgentResult:
        """执行数据质量分析。"""
        input_path_str = inputs.inputs.get("input_data_path")
        if not input_path_str:
            return self._error("缺少必填输入: input_data_path")

        input_path = Path(input_path_str)
        if not input_path.exists():
            return self._error(f"数据文件不存在: {input_path}")

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "protocol"
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            df = self._read_data(input_path)
        except Exception as exc:  # pragma: no cover - I/O edge cases
            return self._error(f"读取数据失败: {exc}")

        profile = self._build_profile(df, input_path)
        json_path = output_dir / "data_profile.json"
        html_path = output_dir / "data_quality_report.html"

        json_path.write_text(
            json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        html_path.write_text(
            self._render_html(profile, input_path), encoding="utf-8"
        )

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={
                "data_quality_report.html": str(html_path),
                "data_profile.json": str(json_path),
            },
            logs=f"已分析 {profile['dataset_info']['n_rows']} 行 x {profile['dataset_info']['n_cols']} 列",
            metadata={
                "n_rows": profile["dataset_info"]["n_rows"],
                "n_cols": profile["dataset_info"]["n_cols"],
            },
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @classmethod
    def _read_data(cls, path: Path) -> pd.DataFrame:
        """根据扩展名读取数据。"""
        suffix = path.suffix.lower()
        if suffix == ".csv":
            return pd.read_csv(path)
        if suffix in {".xlsx", ".xls"}:
            return pd.read_excel(path)
        if suffix == ".sav":
            try:
                import pyreadstat
            except ImportError as exc:  # pragma: no cover
                raise ImportError("读取 .sav 需要安装 pyreadstat") from exc
            df, _ = pyreadstat.read_sav(str(path))
            return df
        if suffix == ".dta":
            try:
                import pyreadstat
            except ImportError as exc:  # pragma: no cover
                raise ImportError("读取 .dta 需要安装 pyreadstat") from exc
            df, _ = pyreadstat.read_dta(str(path))
            return df
        if suffix == ".parquet":
            return pd.read_parquet(path)
        raise ValueError(f"不支持的文件格式: {suffix}")

    def _build_profile(self, df: pd.DataFrame, input_path: Path) -> Dict[str, Any]:
        """构建 data_profile.json 结构。"""
        dataset_info = {
            "n_rows": int(len(df)),
            "n_cols": int(len(df.columns)),
            "file_type": input_path.suffix.lower().lstrip("."),
            "file_path": str(input_path.resolve()),
            "file_name": input_path.name,
            "memory_mb": round(df.memory_usage(deep=True).sum() / 1024 / 1024, 4),
        }

        variables: List[Dict[str, Any]] = []
        preprocessing_recommendations: List[Dict[str, Any]] = []

        for col in df.columns:
            var_profile = self._profile_variable(df, col)
            variables.append(var_profile.to_dict())
            rec = self._recommendation_for(var_profile)
            if rec:
                preprocessing_recommendations.append(rec)

        multicollinearity = self._compute_vif(df)

        return {
            "dataset_info": dataset_info,
            "variables": variables,
            "multicollinearity": multicollinearity,
            "preprocessing_recommendations": preprocessing_recommendations,
        }

    def _profile_variable(self, df: pd.DataFrame, col: str) -> VariableProfile:
        """对单个变量进行画像。"""
        series = df[col]
        storage_type = str(series.dtype)
        inferred = self._infer_type(series)
        missing_pct = float(series.isna().mean() * 100)
        n_unique = int(series.nunique(dropna=True))

        profile = VariableProfile(
            name=col,
            type_inferred=inferred,
            storage_type=storage_type,
            missing_pct=missing_pct,
            n_unique=n_unique,
        )

        if inferred in ("continuous", "discrete"):
            numeric = pd.to_numeric(series, errors="coerce").dropna()
            if len(numeric):
                profile.mean = float(numeric.mean())
                profile.median = float(numeric.median())
                profile.std = float(numeric.std())
                profile.min = float(numeric.min())
                profile.max = float(numeric.max())
                profile.skewness = float(numeric.skew())
                profile.kurtosis = float(numeric.kurtosis())
                profile.outliers_iqr = int(self._count_iqr_outliers(numeric))
                profile.outliers_zscore = int(self._count_zscore_outliers(numeric))

        profile.missing_pattern = self._estimate_missing_pattern(series)
        profile.suggested_action = self._suggest_action(profile)
        return profile

    @staticmethod
    def _infer_type(series: pd.Series) -> str:
        """推断变量类型。"""
        if pd.api.types.is_datetime64_any_dtype(series):
            return "datetime"
        if pd.api.types.is_bool_dtype(series):
            return "binary"

        numeric = pd.to_numeric(series, errors="coerce")
        non_null_count = series.notna().sum()
        numeric_count = numeric.notna().sum()

        if numeric_count / max(non_null_count, 1) < 0.8:
            return "categorical" if series.nunique(dropna=True) <= 20 else "text"

        if pd.api.types.is_integer_dtype(series):
            return "discrete"
        return "continuous"

    @staticmethod
    def _count_iqr_outliers(series: pd.Series) -> int:
        q1 = series.quantile(0.25)
        q3 = series.quantile(0.75)
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        return int(((series < lower) | (series > upper)).sum())

    @staticmethod
    def _count_zscore_outliers(series: pd.Series) -> int:
        mean = series.mean()
        std = series.std()
        if std == 0 or pd.isna(std):
            return 0
        z_scores = (series - mean).abs() / std
        return int((z_scores > DataQualityAgent.ZSCORE_THRESHOLD).sum())

    @staticmethod
    def _estimate_missing_pattern(series: pd.Series) -> str:
        """简单估计缺失模式（MCAR/MAR/MNAR 初筛）。"""
        missing_pct = series.isna().mean() * 100
        if missing_pct == 0:
            return "complete"
        if missing_pct < 5:
            return "MCAR_estimated"
        # 更复杂的缺失模式需要借助其他变量，此处仅做简单标记
        return "MAR_or_MNAR_unknown"

    def _suggest_action(self, profile: VariableProfile) -> str:
        """根据画像给出处理建议。"""
        if profile.missing_pct > self.MISSING_HIGH_PCT:
            return "consider_drop_or_impute"
        if profile.missing_pct > self.MISSING_MID_PCT:
            return "impute"
        if profile.type_inferred == "text":
            return "review_text_encoding"
        if profile.outliers_iqr > max(profile.n_unique * 0.05, 5):
            return "review_outliers"
        return "keep"

    def _recommendation_for(self, profile: VariableProfile) -> Optional[Dict[str, Any]]:
        """当问题严重时生成预处理建议条目。"""
        if profile.missing_pct > self.MISSING_HIGH_PCT:
            return {
                "var": profile.name,
                "issue": f"missing_{profile.missing_pct:.1f}pct",
                "action": "consider_drop_or_impute",
                "priority": "high",
            }
        if profile.missing_pct > self.MISSING_MID_PCT:
            return {
                "var": profile.name,
                "issue": f"missing_{profile.missing_pct:.1f}pct",
                "action": "impute",
                "priority": "medium",
            }
        return None

    def _compute_vif(self, df: pd.DataFrame) -> Dict[str, Any]:
        """计算数值变量的 VIF，识别高共线性变量对。"""
        numeric_df = df.select_dtypes(include=[np.number]).dropna()
        if numeric_df.shape[1] < 2 or numeric_df.shape[0] < 3:
            return {"high_vif_pairs": [], "max_vif": 0.0, "vif_threshold": self.VIF_THRESHOLD}

        try:
            from statsmodels.stats.outliers_influence import variance_inflation_factor
        except ImportError:  # pragma: no cover
            return {"high_vif_pairs": [], "max_vif": 0.0, "vif_threshold": self.VIF_THRESHOLD}

        # 添加常量会导致 VIF 异常，因此只对非完全共线性变量计算
        X = numeric_df.copy()
        # 移除方差为 0 的列
        X = X.loc[:, X.std() > 0]
        if X.shape[1] < 2 or X.shape[0] < X.shape[1] + 1:
            return {"high_vif_pairs": [], "max_vif": 0.0, "vif_threshold": self.VIF_THRESHOLD}

        vif_values = []
        for i in range(X.shape[1]):
            try:
                vif = variance_inflation_factor(X.values, i)
            except Exception:  # pragma: no cover
                vif = np.nan
            vif_values.append((X.columns[i], float(vif)))

        high_pairs = []
        for col, vif in vif_values:
            if vif > self.VIF_THRESHOLD and not np.isnan(vif):
                high_pairs.append([col, "(model)", round(vif, 2)])

        max_vif = max((vif for _, vif in vif_values if not np.isnan(vif)), default=0.0)
        return {
            "high_vif_pairs": high_pairs,
            "max_vif": round(max_vif, 2),
            "vif_threshold": self.VIF_THRESHOLD,
        }

    def _render_html(self, profile: Dict[str, Any], input_path: Path) -> str:
        """渲染 HTML 报告。"""
        template = Template(HTML_TEMPLATE)
        return template.render(
            dataset_info=profile["dataset_info"],
            variables=profile["variables"],
            multicollinearity=profile["multicollinearity"],
            preprocessing_recommendations=profile["preprocessing_recommendations"],
            profile_json=json.dumps(profile, ensure_ascii=False, indent=2),
        )


# Helper: make VariableProfile serializable
VariableProfile.to_dict = lambda self: {  # type: ignore[attr-defined]
    "name": self.name,
    "type_inferred": self.type_inferred,
    "storage_type": self.storage_type,
    "missing_pct": self.missing_pct,
    "missing_pattern": self.missing_pattern,
    "n_unique": self.n_unique,
    "mean": self.mean,
    "median": self.median,
    "std": self.std,
    "min": self.min,
    "max": self.max,
    "skewness": self.skewness,
    "kurtosis": self.kurtosis,
    "outliers_iqr": self.outliers_iqr,
    "outliers_zscore": self.outliers_zscore,
    "suggested_action": self.suggested_action,
}
