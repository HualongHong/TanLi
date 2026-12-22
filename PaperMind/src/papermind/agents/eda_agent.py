"""Agent A4.1: 探索性数据分析 Agent.

基于选定的研究方案对数据进行 EDA，生成描述统计、
可视化图表、双变量探索和 narrative findings。
"""

from __future__ import annotations

import base64
import io
import json
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from scipy import stats

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase
from ..llm.client import LLMClientFactory

matplotlib.use("Agg")
warnings.filterwarnings("ignore", category=RuntimeWarning)


class EDAAgent(AgentBase):
    """A4.1 探索性数据分析 Agent.

    输入:
        - data_path: str 数据文件路径
        - target_variable: str 结局变量名
        - feature_variables: List[str] 分析变量列表（可选，默认全部）
        - llm_config: dict LLM 配置（可选，默认 mock）
    输出:
        - eda_report.html: 可视化报告
        - eda_findings.md: 叙事摘要
    """

    agent_id = "A4.1"
    name = "探索性数据分析 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "data_path": {"type": "string"},
            "target_variable": {"type": "string"},
            "feature_variables": {"type": "array", "items": {"type": "string"}},
            "llm_config": {"type": "object"},
        },
        "required": ["data_path", "target_variable"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "eda_report.html": {"type": "string"},
            "eda_findings.md": {"type": "string"},
        },
        "required": ["eda_report.html", "eda_findings.md"],
    }
    required_capabilities: List[str] = ["statistics", "visualization", "llm"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        data_path = inputs.inputs.get("data_path")
        target_variable = inputs.inputs.get("target_variable")
        if not data_path or not target_variable:
            return self._error("缺少必填输入: data_path 和 target_variable")

        data_path_obj = Path(data_path)
        if not data_path_obj.exists():
            return self._error(f"数据文件不存在: {data_path}")

        feature_variables = inputs.inputs.get("feature_variables", [])
        llm_config = inputs.inputs.get("llm_config", inputs.config.get("llm", {}))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        figures_dir = project_dir / "figures" / "eda"
        figures_dir.mkdir(parents=True, exist_ok=True)

        try:
            df = self._read_data(data_path_obj)
        except Exception as exc:  # pragma: no cover
            return self._error(f"读取数据失败: {exc}")

        if target_variable not in df.columns:
            return self._error(f"结局变量不存在: {target_variable}")

        selected_vars = self._select_variables(df, target_variable, feature_variables)
        if not selected_vars:
            return self._error("未选择到有效分析变量")

        analysis_df = df[selected_vars + [target_variable]].copy()

        # 描述统计
        desc_stats = self._descriptive_statistics(analysis_df, target_variable)

        # 可视化
        figure_paths = self._generate_figures(analysis_df, target_variable, figures_dir)

        # 双变量分析
        bivariate = self._bivariate_analysis(analysis_df, target_variable)

        # 生成 findings
        findings = self._generate_findings(
            desc_stats, bivariate, target_variable, llm_config
        )

        # 生成 HTML 报告
        html_path = project_dir / "protocol" / "eda_report.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(
            self._render_html(analysis_df, desc_stats, bivariate, figure_paths, target_variable),
            encoding="utf-8",
        )

        findings_path = project_dir / "protocol" / "eda_findings.md"
        findings_path.write_text(findings, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={
                "eda_report.html": str(html_path),
                "eda_findings.md": str(findings_path),
            },
            logs=f"EDA 完成，分析了 {len(selected_vars)} 个变量",
            metadata={
                "n_rows": len(analysis_df),
                "n_features": len(selected_vars),
                "figure_count": len(figure_paths),
            },
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @staticmethod
    def _read_data(path: Path) -> pd.DataFrame:
        suffix = path.suffix.lower()
        if suffix == ".csv":
            return pd.read_csv(path)
        if suffix in {".xlsx", ".xls"}:
            return pd.read_excel(path)
        if suffix == ".parquet":
            return pd.read_parquet(path)
        raise ValueError(f"不支持的文件格式: {suffix}")

    def _select_variables(
        self, df: pd.DataFrame, target_variable: str, feature_variables: List[str]
    ) -> List[str]:
        if feature_variables:
            return [v for v in feature_variables if v in df.columns and v != target_variable]
        # 默认排除 ID 列和纯文本列
        excluded = {target_variable}
        selected: List[str] = []
        for col in df.columns:
            if col in excluded:
                continue
            if pd.api.types.is_datetime64_any_dtype(df[col]):
                continue
            # 排除唯一值过多的类别/文本列或整数 ID 列
            n_unique = df[col].nunique(dropna=True)
            if df[col].dtype == object and n_unique > min(len(df) * 0.5, 100):
                continue
            if pd.api.types.is_integer_dtype(df[col]) and n_unique / max(len(df), 1) > 0.9:
                continue
            selected.append(col)
        return selected

    def _descriptive_statistics(
        self, df: pd.DataFrame, target_variable: str
    ) -> Dict[str, Dict[str, Any]]:
        stats_dict: Dict[str, Dict[str, Any]] = {}
        for col in df.columns:
            series = df[col]
            if pd.api.types.is_numeric_dtype(series):
                stats_dict[col] = {
                    "type": "numeric",
                    "n": int(series.notna().sum()),
                    "missing_pct": round(float(series.isna().mean() * 100), 2),
                    "mean": round(float(series.mean()), 3) if series.notna().any() else None,
                    "std": round(float(series.std()), 3) if series.notna().any() else None,
                    "median": round(float(series.median()), 3) if series.notna().any() else None,
                    "min": round(float(series.min()), 3) if series.notna().any() else None,
                    "max": round(float(series.max()), 3) if series.notna().any() else None,
                    "skewness": round(float(series.skew()), 3) if series.notna().any() else None,
                }
            else:
                stats_dict[col] = {
                    "type": "categorical",
                    "n": int(series.notna().sum()),
                    "missing_pct": round(float(series.isna().mean() * 100), 2),
                    "n_unique": int(series.nunique(dropna=True)),
                    "top_categories": series.value_counts(dropna=True).head(5).to_dict(),
                }
        return stats_dict

    def _generate_figures(
        self, df: pd.DataFrame, target_variable: str, figures_dir: Path
    ) -> Dict[str, str]:
        figure_paths: Dict[str, str] = {}

        # 1. 目标变量分布
        fig, ax = plt.subplots(figsize=(6, 4))
        target_series = df[target_variable]
        if pd.api.types.is_numeric_dtype(target_series) and target_series.nunique() > 10:
            sns.histplot(target_series.dropna(), kde=True, ax=ax)
            ax.set_title(f"Distribution of {target_variable}")
        else:
            target_series.value_counts(dropna=True).plot(kind="bar", ax=ax)
            ax.set_title(f"Distribution of {target_variable}")
            ax.tick_params(axis="x", rotation=45)
        path = figures_dir / "target_distribution.png"
        fig.tight_layout()
        fig.savefig(path, dpi=150)
        plt.close(fig)
        figure_paths["target_distribution"] = str(path)

        # 2. 数值变量直方图
        numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
        if target_variable in numeric_cols:
            numeric_cols.remove(target_variable)
        if numeric_cols:
            n = min(len(numeric_cols), 6)
            fig, axes = plt.subplots(2, 3, figsize=(12, 8))
            axes = axes.flatten()
            for i, col in enumerate(numeric_cols[:n]):
                sns.histplot(df[col].dropna(), kde=True, ax=axes[i])
                axes[i].set_title(col)
            for j in range(i + 1, 6):
                axes[j].set_visible(False)
            path = figures_dir / "numeric_histograms.png"
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            figure_paths["numeric_histograms"] = str(path)

        # 3. 相关矩阵热图
        numeric_df = df.select_dtypes(include=[np.number])
        if len(numeric_df.columns) >= 2:
            corr = numeric_df.corr()
            fig, ax = plt.subplots(figsize=(8, 6))
            sns.heatmap(corr, annot=True, cmap="coolwarm", center=0, ax=ax, fmt=".2f")
            ax.set_title("Correlation Matrix")
            path = figures_dir / "correlation_matrix.png"
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            figure_paths["correlation_matrix"] = str(path)

        # 4. 目标变量 vs 一个数值变量的箱线图
        if numeric_cols:
            first_num = numeric_cols[0]
            fig, ax = plt.subplots(figsize=(6, 4))
            if target_series.nunique() <= 10:
                sns.boxplot(x=target_variable, y=first_num, data=df, ax=ax)
                ax.set_title(f"{first_num} by {target_variable}")
            else:
                sns.scatterplot(x=first_num, y=target_variable, data=df, ax=ax)
                ax.set_title(f"{target_variable} vs {first_num}")
            path = figures_dir / "target_vs_feature.png"
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            figure_paths["target_vs_feature"] = str(path)

        return figure_paths

    def _bivariate_analysis(
        self, df: pd.DataFrame, target_variable: str
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        target_series = df[target_variable]
        target_is_numeric = pd.api.types.is_numeric_dtype(target_series)
        target_is_binary = target_series.nunique(dropna=True) == 2

        for col in df.columns:
            if col == target_variable:
                continue
            series = df[col]
            if pd.api.types.is_numeric_dtype(series):
                corr = target_series.corr(series)
                pvalue = None
                if target_is_numeric:
                    _, pvalue = stats.pearsonr(target_series.dropna(), series.dropna())
                results.append({
                    "variable": col,
                    "type": "numeric",
                    "correlation": round(float(corr), 3) if not pd.isna(corr) else None,
                    "pvalue": round(float(pvalue), 4) if pvalue is not None and not pd.isna(pvalue) else None,
                })
            else:
                # 类别变量与目标的交叉表
                ct = pd.crosstab(series, target_series)
                if target_is_binary and ct.shape == (2, 2):
                    _, pvalue, _, _ = stats.chi2_contingency(ct)
                    results.append({
                        "variable": col,
                        "type": "categorical",
                        "chi2_pvalue": round(float(pvalue), 4),
                    })
                else:
                    results.append({
                        "variable": col,
                        "type": "categorical",
                        "chi2_pvalue": None,
                    })
        return results

    def _generate_findings(
        self,
        desc_stats: Dict[str, Dict[str, Any]],
        bivariate: List[Dict[str, Any]],
        target_variable: str,
        llm_config: Dict[str, Any],
    ) -> str:
        # 优先使用 LLM 生成 narrative summary；失败或 mock 时回退到模板
        try:
            client = LLMClientFactory.from_config(llm_config or {"provider": "mock"})
            prompt = self._build_findings_prompt(desc_stats, bivariate, target_variable)
            response = client.generate(prompt)
            return response.content
        except Exception:  # pragma: no cover
            return self._template_findings(desc_stats, bivariate, target_variable)

    @staticmethod
    def _build_findings_prompt(
        desc_stats: Dict[str, Dict[str, Any]],
        bivariate: List[Dict[str, Any]],
        target_variable: str,
    ) -> str:
        return (
            "你是一位数据科学专家，请根据以下探索性数据分析（EDA）结果撰写一段中文叙事摘要，"
            "包括：数据概览、关键分布特征、与结局变量的关系、潜在混杂或异常模式。\n\n"
            f"结局变量: {target_variable}\n\n"
            "描述统计:\n" + json.dumps(desc_stats, ensure_ascii=False, indent=2) + "\n\n"
            "双变量分析:\n" + json.dumps(bivariate, ensure_ascii=False, indent=2) + "\n\n"
            "请直接输出 Markdown 段落，不要添加标题以外的额外说明。"
        )

    @staticmethod
    def _template_findings(
        desc_stats: Dict[str, Dict[str, Any]],
        bivariate: List[Dict[str, Any]],
        target_variable: str,
    ) -> str:
        lines = [
            f"# EDA Findings for {target_variable}",
            "",
            "## 数据概览",
            f"- 分析变量数: {len(desc_stats) - 1}",
            f"- 结局变量: {target_variable}",
            "",
            "## 关键发现",
        ]

        # 显著相关
        significant = [
            r for r in bivariate
            if (r.get("pvalue") is not None and r["pvalue"] < 0.05)
            or (r.get("chi2_pvalue") is not None and r["chi2_pvalue"] < 0.05)
        ]
        if significant:
            lines.append("- 以下变量与结局变量存在显著关联:")
            for r in significant[:5]:
                lines.append(f"  - {r['variable']}: {r}")
        else:
            lines.append("- 未观察到与结局变量的显著关联（p < 0.05）。")

        # 缺失提示
        high_missing = [
            (name, stat["missing_pct"])
            for name, stat in desc_stats.items()
            if stat.get("missing_pct", 0) > 20
        ]
        if high_missing:
            lines.append("")
            lines.append("## 数据质量提示")
            for name, pct in high_missing:
                lines.append(f"- {name} 缺失率较高（{pct}%），需关注。")

        lines.append("")
        lines.append("*本摘要由模板生成；配置 LLM 后可获得更丰富的叙事解读。*")
        return "\n".join(lines)

    def _render_html(
        self,
        df: pd.DataFrame,
        desc_stats: Dict[str, Dict[str, Any]],
        bivariate: List[Dict[str, Any]],
        figure_paths: Dict[str, str],
        target_variable: str,
    ) -> str:
        """渲染 HTML 报告。"""
        # 将图片转为 base64 嵌入 HTML
        images_html = ""
        for name, path in figure_paths.items():
            with open(path, "rb") as f:
                img_data = base64.b64encode(f.read()).decode("utf-8")
            images_html += f'<h3>{name}</h3><img src="data:image/png;base64,{img_data}" style="max-width:100%;"><br>\n'

        # 描述统计表格
        rows = []
        for col, stat in desc_stats.items():
            if stat["type"] == "numeric":
                rows.append(
                    f"<tr><td>{col}</td><td>numeric</td><td>{stat['n']}</td>"
                    f"<td>{stat['missing_pct']}%</td><td>{stat['mean']}</td>"
                    f"<td>{stat['std']}</td><td>{stat['median']}</td>"
                    f"<td>{stat['min']} - {stat['max']}</td></tr>"
                )
            else:
                top = ", ".join([f"{k}({v})" for k, v in list(stat.get("top_categories", {}).items())[:3]])
                rows.append(
                    f"<tr><td>{col}</td><td>categorical</td><td>{stat['n']}</td>"
                    f"<td>{stat['missing_pct']}%</td><td colspan='4'>unique={stat['n_unique']}; top={top}</td></tr>"
                )

        # 双变量表格
        bivar_rows = []
        for r in bivariate:
            if r["type"] == "numeric":
                p = r.get("pvalue")
                p_str = f"{p:.4f}" if p is not None else "-"
                bivar_rows.append(
                    f"<tr><td>{r['variable']}</td><td>{r['type']}</td>"
                    f"<td>{r.get('correlation', '-')}</td><td>{p_str}</td></tr>"
                )
            else:
                p = r.get("chi2_pvalue")
                p_str = f"{p:.4f}" if p is not None else "-"
                bivar_rows.append(
                    f"<tr><td>{r['variable']}</td><td>{r['type']}</td>"
                    f"<td>-</td><td>{p_str}</td></tr>"
                )

        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>EDA Report - {target_variable}</title>
<style>
body {{ font-family: "Segoe UI", "Microsoft YaHei", sans-serif; margin: 2em; color: #333; }}
h1, h2 {{ color: #2c3e50; border-bottom: 2px solid #ecf0f1; padding-bottom: .3em; }}
table {{ border-collapse: collapse; width: 100%; margin: 1em 0; font-size: .9em; }}
th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
th {{ background-color: #f4f6f7; }}
img {{ margin: 1em 0; border: 1px solid #ddd; }}
</style>
</head>
<body>
<h1>探索性数据分析报告</h1>
<h2>数据集概览</h2>
<p>样本量: {len(df)}；变量数: {len(df.columns)}</p>

<h2>描述统计</h2>
<table>
<tr><th>变量</th><th>类型</th><th>非缺失数</th><th>缺失率</th><th>均值</th><th>标准差</th><th>中位数</th><th>范围</th></tr>
{''.join(rows)}
</table>

<h2>双变量分析</h2>
<table>
<tr><th>变量</th><th>类型</th><th>相关系数</th><th>P 值</th></tr>
{''.join(bivar_rows)}
</table>

<h2>可视化</h2>
{images_html}
</body>
</html>
"""
