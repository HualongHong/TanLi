"""Agent A8.1: 学术图表生成 Agent.

基于审核通过的分析脚本和模型结果，生成符合学术期刊规范的图表
（森林图、分布图等），并输出对应统计支撑数据。
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ..core.agent_input import AgentInput, AgentResult, AgentStatus
from ..core.base_agent import AgentBase

matplotlib.use("Agg")
warnings.filterwarnings("ignore", category=RuntimeWarning)


class FigureAgent(AgentBase):
    """A8.1 学术图表生成 Agent.

    输入:
        - model_results.json: str 模型结果路径
        - data_path: str 数据文件路径（可选）
        - final_study_protocol.md: str 方案路径（可选）
    输出:
        - figure_1_forest_plot.pdf
        - figure_1_data.csv
        - figure_stats_mapping.json
    """

    agent_id = "A8.1"
    name = "学术图表生成 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "model_results.json": {"type": "string"},
            "data_path": {"type": "string"},
            "final_study_protocol.md": {"type": "string"},
        },
        "required": ["model_results.json"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "figure_1_forest_plot.pdf": {"type": "string"},
            "figure_1_data.csv": {"type": "string"},
            "figure_stats_mapping.json": {"type": "string"},
        },
        "required": [
            "figure_1_forest_plot.pdf",
            "figure_1_data.csv",
            "figure_stats_mapping.json",
        ],
    }
    required_capabilities: List[str] = ["visualization", "data_export"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        results_path = inputs.inputs.get("model_results.json")
        if not results_path:
            return self._error("缺少必填输入: model_results.json")

        results_path_obj = Path(results_path)
        if not results_path_obj.exists():
            return self._error(f"模型结果文件不存在: {results_path}")

        data_path = inputs.inputs.get("data_path")
        protocol_path = inputs.inputs.get("final_study_protocol.md")

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        figures_dir = project_dir / "figures"
        figure_data_dir = project_dir / "figure_data"
        figures_dir.mkdir(parents=True, exist_ok=True)
        figure_data_dir.mkdir(parents=True, exist_ok=True)

        try:
            results = json.loads(results_path_obj.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover
            return self._error(f"读取模型结果失败: {exc}")

        # 生成森林图
        figure_paths = self._generate_forest_plot(results, figures_dir, figure_data_dir)

        # 如果提供数据，生成描述统计图
        if data_path and Path(data_path).exists():
            extra = self._generate_descriptive_figures(Path(data_path), figures_dir, figure_data_dir)
            figure_paths.update(extra)

        # 生成映射表
        mapping_path = figure_data_dir / "figure_stats_mapping.json"
        mapping = self._build_mapping(figure_paths)
        mapping_path.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")

        outputs = dict(figure_paths)
        outputs["figure_stats_mapping.json"] = str(mapping_path)

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs=outputs,
            logs=f"已生成 {len(figure_paths)} 个图表",
            metadata={"figure_count": len(figure_paths)},
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    def _generate_forest_plot(
        self,
        results: Dict[str, Any],
        figures_dir: Path,
        figure_data_dir: Path,
    ) -> Dict[str, str]:
        """生成主效应森林图。"""
        coefficients = results.get("coefficients", {})
        pvalues = results.get("pvalues", {})

        # 确定使用 OR 还是 coefficient
        if "odds_ratios" in results and "or_conf_int_95" in results:
            estimates = results["odds_ratios"]
            ci = results["or_conf_int_95"]
            metric = "OR"
            center = 1.0
        elif "conf_int_95" in results:
            estimates = coefficients
            ci = results["conf_int_95"]
            metric = "Coefficient"
            center = 0.0
        else:
            estimates = coefficients
            ci = {}
            metric = "Coefficient"
            center = 0.0

        # 排除截距
        variables = [k for k in estimates if k != "Intercept" and k in coefficients]
        if not variables:
            return {}

        rows: List[Dict[str, Any]] = []
        for var in variables:
            est = estimates.get(var)
            ci_val = ci.get(var, [None, None])
            if est is None or not all(isinstance(x, (int, float)) for x in ci_val):
                continue
            rows.append({
                "variable": var,
                "estimate": float(est),
                "ci_lower": float(ci_val[0]),
                "ci_upper": float(ci_val[1]),
                "pvalue": float(pvalues.get(var, np.nan)) if pvalues else np.nan,
                "metric": metric,
            })

        if not rows:
            return {}

        figures_dir.mkdir(parents=True, exist_ok=True)
        figure_data_dir.mkdir(parents=True, exist_ok=True)

        df = pd.DataFrame(rows)
        data_path = figure_data_dir / "figure_1_data.csv"
        df.to_csv(data_path, index=False, encoding="utf-8")

        # 绘图
        fig, ax = plt.subplots(figsize=(8, max(4, len(df) * 0.6 + 1)))
        y_pos = np.arange(len(df))

        ax.errorbar(
            df["estimate"],
            y_pos,
            xerr=[df["estimate"] - df["ci_lower"], df["ci_upper"] - df["estimate"]],
            fmt="o",
            color="#2c3e50",
            ecolor="#7f8c8d",
            capsize=4,
            markersize=8,
        )
        ax.axvline(center, color="gray", linestyle="--", linewidth=1)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(df["variable"])
        ax.set_xlabel(f"{metric} (95% CI)", fontsize=11)
        ax.set_title("Forest Plot of Main Effects", fontsize=13, fontweight="bold")
        ax.invert_yaxis()
        ax.grid(axis="x", linestyle="--", alpha=0.5)

        # 添加数值标注
        for i, row in df.iterrows():
            label = f"{row['estimate']:.2f} ({row['ci_lower']:.2f}-{row['ci_upper']:.2f})"
            ax.text(
                row["estimate"],
                i - 0.15,
                label,
                fontsize=8,
                ha="center",
                va="top",
            )

        fig.tight_layout()
        plot_path = figures_dir / "figure_1_forest_plot.pdf"
        fig.savefig(plot_path, format="pdf", bbox_inches="tight")
        plt.close(fig)

        return {
            "figure_1_forest_plot.pdf": str(plot_path),
            "figure_1_data.csv": str(data_path),
        }

    def _generate_descriptive_figures(
        self,
        data_path: Path,
        figures_dir: Path,
        figure_data_dir: Path,
    ) -> Dict[str, str]:
        """生成描述统计相关图表（示例：连续变量分布）。"""
        try:
            df = pd.read_csv(data_path)
        except Exception:  # pragma: no cover
            return {}

        figures_dir.mkdir(parents=True, exist_ok=True)
        figure_data_dir.mkdir(parents=True, exist_ok=True)

        numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
        if len(numeric_cols) < 1:
            return {}

        n = min(len(numeric_cols), 4)
        fig, axes = plt.subplots(2, 2, figsize=(10, 8))
        axes = axes.flatten()

        data_rows: List[Dict[str, Any]] = []
        for i, col in enumerate(numeric_cols[:n]):
            series = df[col].dropna()
            axes[i].hist(series, bins=20, color="#2c3e50", edgecolor="white", alpha=0.8)
            axes[i].set_title(col, fontsize=11)
            axes[i].set_xlabel("Value")
            axes[i].set_ylabel("Frequency")
            data_rows.append({
                "figure": "figure_2_distributions",
                "variable": col,
                "n": int(len(series)),
                "mean": float(series.mean()),
                "std": float(series.std()),
            })
        for j in range(i + 1, 4):
            axes[j].set_visible(False)

        fig.tight_layout()
        plot_path = figures_dir / "figure_2_distributions.pdf"
        fig.savefig(plot_path, format="pdf", bbox_inches="tight")
        plt.close(fig)

        data_path_out = figure_data_dir / "figure_2_data.csv"
        pd.DataFrame(data_rows).to_csv(data_path_out, index=False, encoding="utf-8")

        return {
            "figure_2_distributions.pdf": str(plot_path),
            "figure_2_data.csv": str(data_path_out),
        }

    @staticmethod
    def _build_mapping(figure_paths: Dict[str, str]) -> List[Dict[str, Any]]:
        mapping: List[Dict[str, Any]] = []
        figures = {k: v for k, v in figure_paths.items() if k.endswith(".pdf")}
        data_files = {k: v for k, v in figure_paths.items() if k.endswith(".csv")}

        for fig_name, fig_path in figures.items():
            fig_id = fig_name.replace(".pdf", "")
            data_name = fig_id + "_data.csv"
            mapping.append({
                "figure_id": fig_id,
                "figure_file": fig_path,
                "data_file": data_files.get(data_name),
                "statistics": ["estimate", "ci_lower", "ci_upper", "pvalue"],
            })
        return mapping
