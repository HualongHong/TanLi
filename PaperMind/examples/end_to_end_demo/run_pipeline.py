"""端到端 PaperMind 工作流演示脚本。

本脚本串联 A1.1 -> A2.1 -> A2.2 -> A2.3 -> A3.1 -> A3.2 -> A4.1 -> A5.0 ->
A6.1 -> A7.1 -> A8.1 -> A9.x -> A10.x，生成一份完整论文草稿。

运行:
    python examples/end_to_end_demo/run_pipeline.py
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

from papermind.agents import (
    AbstractAgent,
    AnalysisCodeAgent,
    BibliometricAgent,
    DataQualityAgent,
    DiscussionAgent,
    EDAAgent,
    FigureAgent,
    GapAnalysisAgent,
    GroundedTheoryAgent,
    IntroductionAgent,
    KeywordsAgent,
    LiteratureCollectionAgent,
    MethodsAgent,
    ProposalAgent,
    ProtocolAgent,
    RAGBuilderAgent,
    ResultsAgent,
    StatReviewAgent,
    TitleAgent,
)
from papermind.core.orchestrator import WorkflowOrchestrator
from papermind.project import Project


def default_llm_config() -> dict:
    """Read LLM provider/model from environment; default to mock for safety."""
    import os

    provider = os.getenv("PAPERMIND_LLM_PROVIDER", "mock")
    if provider == "mock":
        return {"provider": "mock"}
    return {
        "provider": provider,
        "model": os.getenv("PAPERMIND_LLM_MODEL", "deepseek-chat"),
        "base_url": os.getenv("PAPERMIND_LLM_BASE_URL") or None,
    }


SAMPLE_PLAINTEXT = """PT J
AU Smith, J
TI Machine learning in healthcare: a review
SO Journal of AI in Medicine
PY 2023
AB This review discusses machine learning applications in healthcare.
DE machine learning; healthcare; artificial intelligence
UT WOS:000100000000001
ER
PT J
AU Doe, A
TI Risk factors for cardiovascular disease in older adults
SO Nature Medicine
PY 2022
AB Age and BMI are important risk factors for cardiovascular outcomes.
DE age; BMI; cardiovascular disease; risk factors
UT WOS:000200000000002
ER
PT J
AU Zhang, Y
TI Deep learning for medical image analysis
SO Medical Image Analysis
PY 2023
AB Convolutional neural networks improve diagnostic accuracy.
DE deep learning; medical imaging; diagnosis
UT WOS:000300000000003
ER
EF
"""


def generate_data(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.RandomState(2025)
    n = 300
    df = pd.DataFrame(
        {
            "patient_id": range(1, n + 1),
            "age": rng.normal(60, 10, n).round(1).clip(40, 90),
            "gender": rng.choice(["Male", "Female"], n),
            "bmi": rng.normal(26, 4, n).round(2),
            "systolic_bp": rng.normal(135, 18, n).round(1),
            "smoking": rng.choice(["Never", "Former", "Current"], n, p=[0.5, 0.3, 0.2]),
            "outcome": rng.choice([0, 1], n, p=[0.75, 0.25]),
        }
    )
    path = data_dir / "raw_data.csv"
    df.to_csv(path, index=False)
    print(f"[1/18] 示例数据已生成: {path}")
    return path


def create_literature(literature_dir: Path) -> Path:
    literature_dir.mkdir(parents=True, exist_ok=True)
    path = literature_dir / "wos_export.txt"
    path.write_text(SAMPLE_PLAINTEXT, encoding="utf-8")
    return path


def run_stage(orch: WorkflowOrchestrator, agent, agent_id: str, inputs: dict) -> None:
    orch.register_agent(agent)
    result = orch.run_agent(agent_id, inputs)
    if result.status.value != "success":
        print(f"  警告: {agent_id} 未成功 - {result.error or result.logs}")
    else:
        print(f"  {agent_id} 完成")


def main() -> None:
    demo_dir = Path(__file__).resolve().parent
    project = Project("end_to_end_demo", root_dir=demo_dir / "outputs")
    dirs = project.init()

    data_path = generate_data(dirs["data"])
    orch = WorkflowOrchestrator(project.project_dir, max_rework=3)

    llm_config = default_llm_config()

    # A1.1 数据质量
    run_stage(orch, DataQualityAgent(), "A1.1", {"input_data_path": str(data_path)})

    # A2.1 文献获取
    lit_path = create_literature(dirs["literature"])
    run_stage(orch, LiteratureCollectionAgent(), "A2.1", {"source_type": "plaintext", "input_file": str(lit_path)})

    # A2.2 文献计量
    corpus_path = project.path("literature") / "literature_corpus.jsonl"
    run_stage(orch, BibliometricAgent(), "A2.2", {"literature_corpus.jsonl": str(corpus_path)})

    # A2.3 RAG
    run_stage(orch, RAGBuilderAgent(), "A2.3", {"literature_corpus.jsonl": str(corpus_path)})

    # A3.1 知识缺口
    profile_path = project.path("protocol") / "data_profile.json"
    run_stage(
        orch,
        GapAnalysisAgent(),
        "A3.1",
        {
            "data_profile.json": str(profile_path),
            "literature_corpus.jsonl": str(corpus_path),
            "llm_config": llm_config,
        },
    )

    # A3.2 Proposal
    gap_path = project.path("protocol") / "gap_analysis.md"
    matrix_path = project.path("protocol") / "comparison_matrix.csv"
    run_stage(
        orch,
        ProposalAgent(),
        "A3.2",
        {
            "gap_analysis.md": str(gap_path),
            "comparison_matrix.csv": str(matrix_path),
            "llm_config": llm_config,
        },
    )

    # A4.1 EDA
    run_stage(
        orch,
        EDAAgent(),
        "A4.1",
        {
            "data_path": str(data_path),
            "target_variable": "outcome",
            "feature_variables": ["age", "bmi", "gender", "systolic_bp", "smoking"],
            "llm_config": llm_config,
        },
    )

    # A5.0 框架整合
    proposal_path = project.path("protocol") / "proposal_list.md"
    eda_findings_path = project.path("protocol") / "eda_findings.md"
    run_stage(
        orch,
        ProtocolAgent(),
        "A5.0",
        {
            "proposal_list.md": str(proposal_path),
            "eda_findings.md": str(eda_findings_path),
            "gap_analysis.md": str(gap_path),
            "llm_config": llm_config,
        },
    )

    # A6.1 代码生成与复现
    protocol_path = project.path("protocol") / "final_study_protocol.md"
    run_stage(
        orch,
        AnalysisCodeAgent(),
        "A6.1",
        {
            "final_study_protocol.md": str(protocol_path),
            "data_path": str(data_path),
            "outcome": "outcome",
            "exposure": "age",
            "covariates": ["bmi", "gender", "systolic_bp", "smoking"],
        },
    )

    # A7.1 统计审核
    model_results_path = project.path("figures") / "analysis" / "model_results.json"
    run_stage(
        orch,
        StatReviewAgent(),
        "A7.1",
        {"model_results.json": str(model_results_path), "data_path": str(data_path)},
    )

    # A8.1 图表生成
    run_stage(
        orch,
        FigureAgent(),
        "A8.1",
        {"model_results.json": str(model_results_path), "data_path": str(data_path)},
    )

    # A9.x 论文撰写
    section_paths = []
    for AgentClass, agent_id in [
        (IntroductionAgent, "A9.5"),
        (MethodsAgent, "A9.1"),
        (ResultsAgent, "A9.2"),
        (DiscussionAgent, "A9.4"),
    ]:
        run_stage(
            orch,
            AgentClass(),
            agent_id,
            {"final_study_protocol.md": str(protocol_path), "llm_config": llm_config},
        )
        section_paths.append(str(project.path("manuscript") / f"{AgentClass.section}.md"))

    # A9.3 扎根理论
    run_stage(orch, GroundedTheoryAgent(), "A9.3", {"eda_findings.md": str(eda_findings_path), "llm_config": llm_config})

    # A10.x 终稿
    run_stage(orch, AbstractAgent(), "A10.1", {"sections": section_paths, "model_results.json": str(model_results_path), "llm_config": llm_config})
    run_stage(orch, KeywordsAgent(), "A10.2", {"sections": section_paths})
    run_stage(orch, TitleAgent(), "A10.3", {"sections": section_paths, "llm_config": llm_config})

    print("\n=== 端到端流程完成 ===")
    print(f"项目目录: {project.project_dir}")
    print("关键输出:")
    for subdir in ["protocol", "figures", "manuscript"]:
        print(f"  {subdir}/")
        for path in sorted((project.project_dir / subdir).rglob("*")):
            if path.is_file():
                print(f"    - {path.relative_to(project.project_dir)}")


if __name__ == "__main__":
    main()
