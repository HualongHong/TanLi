"""Agent A7.1: 统计审核 Agent.

基于 ``model_results.json`` 和相关输出对统计分析进行有效性评审，
输出 ``stat_review.md`` 与判定结果。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.agent_input import AgentInput, AgentResult, AgentStatus, NextAction
from ..core.base_agent import AgentBase


class StatReviewAgent(AgentBase):
    """A7.1 统计审核 Agent.

    输入:
        - model_results.json: str 模型结果路径
        - data_path: str 原始数据路径（可选，用于计算样本量）
        - alpha: float 显著性水平（默认 0.05）
    输出:
        - stat_review.md: 统计审核报告
    """

    agent_id = "A7.1"
    name = "统计审核 Agent"
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "model_results.json": {"type": "string"},
            "data_path": {"type": "string"},
            "alpha": {"type": "number", "default": 0.05},
        },
        "required": ["model_results.json"],
    }
    output_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "stat_review.md": {"type": "string"},
        },
        "required": ["stat_review.md"],
    }
    required_capabilities: List[str] = ["statistical_diagnostics", "model_checking"]

    def execute(self, inputs: AgentInput) -> AgentResult:
        results_path = inputs.inputs.get("model_results.json")
        if not results_path:
            return self._error("缺少必填输入: model_results.json")

        results_path_obj = Path(results_path)
        if not results_path_obj.exists():
            return self._error(f"模型结果文件不存在: {results_path}")

        data_path = inputs.inputs.get("data_path")
        alpha = float(inputs.inputs.get("alpha", 0.05))

        project_dir = Path(inputs.context.get("project_dir", Path.cwd()))
        output_dir = project_dir / "protocol"
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            results = json.loads(results_path_obj.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover
            return self._error(f"读取模型结果失败: {exc}")

        n_obs = results.get("model_info", {}).get("n_obs")
        if data_path and Path(data_path).exists():
            n_obs = self._count_observations(Path(data_path))

        checks = self._run_checks(results, n_obs, alpha)
        outcome = self._determine_outcome(checks)

        report = self._render_report(results, checks, outcome, alpha)
        review_path = output_dir / "stat_review.md"
        review_path.write_text(report, encoding="utf-8")

        return AgentResult(
            status=AgentStatus.SUCCESS,
            outputs={"stat_review.md": str(review_path)},
            logs=f"统计审核完成，判定: {outcome}",
            metadata={
                "outcome": outcome,
                "check_count": len(checks),
                "failed_checks": sum(1 for c in checks if c["status"] == "FAIL"),
            },
            next_recommendation=(
                NextAction.REWORK if outcome == "NEEDS_REWORK" else NextAction.PROCEED
            ),
        )

    def _error(self, message: str) -> AgentResult:
        return AgentResult(
            status=AgentStatus.FAILED,
            outputs={},
            logs=message,
            error=message,
        )

    @staticmethod
    def _count_observations(path: Path) -> int:
        import pandas as pd

        suffix = path.suffix.lower()
        if suffix == ".csv":
            df = pd.read_csv(path)
        elif suffix in {".xlsx", ".xls"}:
            df = pd.read_excel(path)
        elif suffix == ".parquet":
            df = pd.read_parquet(path)
        else:
            return 0
        return int(len(df))

    def _run_checks(
        self, results: Dict[str, Any], n_obs: Optional[int], alpha: float
    ) -> List[Dict[str, Any]]:
        checks: List[Dict[str, Any]] = []

        # 1. 模型收敛检查
        coeffs = results.get("coefficients", {})
        converged = all(
            math.isfinite(v) for v in coeffs.values()
        ) and len(coeffs) > 0
        checks.append({
            "item": "模型收敛",
            "status": "PASS" if converged else "FAIL",
            "detail": "所有系数为有限值" if converged else "存在非有限系数，模型可能未收敛",
        })

        # 2. 效应量与置信区间报告
        has_ci = "conf_int_95" in results or "or_conf_int_95" in results
        checks.append({
            "item": "效应量与置信区间",
            "status": "PASS" if has_ci else "FAIL",
            "detail": "已报告系数/OR 及其 95% CI" if has_ci else "缺少置信区间",
        })

        # 3. 样本量充足性
        n_params = len(coeffs)
        adequate = n_obs is not None and n_obs >= max(n_params * 10, 30)
        checks.append({
            "item": "样本量充足性",
            "status": "PASS" if adequate else "WARN",
            "detail": f"样本量 {n_obs}，参数 {n_params}" if n_obs else "无法评估样本量",
        })

        # 4. 多重比较校正提示
        pvalues = results.get("pvalues", {})
        n_tests = sum(1 for k in pvalues if k != "Intercept")
        needs_correction = n_tests > 1
        checks.append({
            "item": "多重比较校正",
            "status": "WARN" if needs_correction else "PASS",
            "detail": f"共 {n_tests} 个暴露/协变量系数，建议进行多重比较校正" if needs_correction else "仅 1 个关注系数，无需校正",
        })

        # 5. 完全分离/异常效应量检查
        odds_ratios = results.get("odds_ratios", {})
        extreme_or = any(
            v > 100 or v < 0.01
            for k, v in odds_ratios.items()
            if k != "Intercept" and math.isfinite(v)
        )
        checks.append({
            "item": "异常效应量/完全分离",
            "status": "FAIL" if extreme_or else "PASS",
            "detail": "检测到极端 OR，可能存在完全分离或共线性" if extreme_or else "OR 范围合理",
        })

        # 6. p 值报告检查
        has_pvalues = bool(pvalues)
        checks.append({
            "item": "p 值报告",
            "status": "PASS" if has_pvalues else "FAIL",
            "detail": "已报告 p 值" if has_pvalues else "缺少 p 值",
        })

        # 7. 统计功效粗略估计（针对主要效应）
        if n_obs and n_tests > 0:
            # 非常粗略的经验法则：每组事件数 >= 10
            power_ok = n_obs / (n_tests + 1) >= 10
            checks.append({
                "item": "统计功效初估",
                "status": "PASS" if power_ok else "WARN",
                "detail": f"平均每参数可用样本约 {n_obs // (n_params or 1)}",
            })
        else:
            checks.append({
                "item": "统计功效初估",
                "status": "WARN",
                "detail": "无法评估功效",
            })

        return checks

    def _determine_outcome(self, checks: List[Dict[str, Any]]) -> str:
        failed = [c for c in checks if c["status"] == "FAIL"]
        if failed:
            return "NEEDS_REWORK"
        return "PASS"

    def _render_report(
        self, results: Dict[str, Any], checks: List[Dict[str, Any]], outcome: str, alpha: float
    ) -> str:
        lines = [
            "# 统计审核报告",
            "",
            f"**判定结果**: {outcome}",
            "",
            f"**显著性水平 α**: {alpha}",
            "",
            "## 检查项",
            "",
            "| 检查项 | 状态 | 说明 |",
            "|--------|------|------|",
        ]
        for c in checks:
            lines.append(f"| {c['item']} | {c['status']} | {c['detail']} |")

        lines.extend(["", "## 模型结果摘要"])
        model_info = results.get("model_info", {})
        for k, v in model_info.items():
            lines.append(f"- {k}: {v}")

        if outcome == "NEEDS_REWORK":
            lines.extend([
                "",
                "## 修改建议",
                "",
                "1. 检查数据是否存在完全分离、共线性或异常值。",
                "2. 确认模型设定是否合理，协变量选择是否恰当。",
                "3. 如样本量不足，考虑扩大样本或简化模型。",
                "4. 确保所有报告包含效应量与置信区间。",
            ])
        else:
            lines.extend([
                "",
                "## 结论",
                "",
                "统计审核通过，可进入下一阶段。",
            ])

        return "\n".join(lines)
