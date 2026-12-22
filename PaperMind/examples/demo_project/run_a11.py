"""A1.1 数据质量分析 Agent 示例脚本。

运行后将生成：
- outputs/demo_project/protocol/data_profile.json
- outputs/demo_project/protocol/data_quality_report.html
"""

from __future__ import annotations

import sys
from pathlib import Path

# 允许在未安装包的情况下从源码导入
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

import numpy as np
import pandas as pd

from papermind.agents import DataQualityAgent
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project


def generate_sample_data(path: Path, n: int = 300) -> None:
    """生成一个示例科研数据集。"""
    rng = np.random.RandomState(2025)
    df = pd.DataFrame(
        {
            "patient_id": range(1, n + 1),
            "age": rng.normal(55, 10, n).round(1).clip(18, 95),
            "gender": rng.choice(["Male", "Female"], n),
            "bmi": rng.normal(26, 4, n).round(2),
            "systolic_bp": rng.normal(130, 18, n).round(1),
            "diastolic_bp": rng.normal(82, 12, n).round(1),
            "smoking": rng.choice(["Never", "Former", "Current"], n, p=[0.5, 0.3, 0.2]),
            "income": np.where(
                rng.rand(n) < 0.25, np.nan, rng.lognormal(10.5, 0.7, n)
            ).round(2),
            "outcome": rng.choice([0, 1], n, p=[0.7, 0.3]),
        }
    )
    df.to_csv(path, index=False)
    print(f"示例数据已生成: {path}")


def main() -> None:
    root_dir = Path(__file__).resolve().parent
    data_path = root_dir / "raw_data.csv"
    if not data_path.exists():
        generate_sample_data(data_path)

    project = Project("demo_project", root_dir=root_dir / "outputs")
    project.init()

    orch = WorkflowOrchestrator(project.project_dir)
    orch.register_agent(DataQualityAgent())

    result = orch.run_agent("A1.1", {"input_data_path": str(data_path)})
    print("\nA1.1 执行结果:")
    print(f"  状态: {result.status.value}")
    for name, path in result.outputs.items():
        print(f"  {name}: {path}")


if __name__ == "__main__":
    main()
