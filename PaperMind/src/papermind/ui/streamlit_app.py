"""PaperMind Suite Streamlit UI.

Run with:
    streamlit run src/papermind/ui/streamlit_app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

# Add repo src to path when running directly
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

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
from papermind.llm.models import RECOMMENDED_MODELS, default_model, list_models
from papermind.project import Project
from papermind.utils.config import load_config

st.set_page_config(page_title="PaperMind Suite", layout="wide")

if "llm_provider" not in st.session_state:
    st.session_state["llm_provider"] = "deepseek"
if "llm_model" not in st.session_state:
    st.session_state["llm_model"] = default_model(st.session_state["llm_provider"])

AGENT_REGISTRY = {
    "A1.1 数据质量": DataQualityAgent,
    "A2.1 文献获取": LiteratureCollectionAgent,
    "A2.2 文献计量": BibliometricAgent,
    "A2.3 RAG 构建": RAGBuilderAgent,
    "A3.1 知识缺口": GapAnalysisAgent,
    "A3.2 Proposal": ProposalAgent,
    "A4.1 EDA": EDAAgent,
    "A5.0 框架整合": ProtocolAgent,
    "A6.1 代码生成": AnalysisCodeAgent,
    "A7.1 统计审核": StatReviewAgent,
    "A8.1 图表生成": FigureAgent,
    "A9.1 方法": MethodsAgent,
    "A9.2 结果": ResultsAgent,
    "A9.3 扎根理论": GroundedTheoryAgent,
    "A9.4 讨论": DiscussionAgent,
    "A9.5 引言": IntroductionAgent,
    "A10.1 摘要": AbstractAgent,
    "A10.2 关键词": KeywordsAgent,
    "A10.3 题名": TitleAgent,
}


def agent_id_from_label(label: str) -> str:
    return label.split()[0]


def ensure_orchestrator() -> WorkflowOrchestrator:
    """Get or create the orchestrator for the current project."""
    if "orchestrator" not in st.session_state or st.session_state.get("project_dir") != st.session_state.get("current_project_dir"):
        config = load_config(None)
        project_dir = Path(st.session_state["project_dir"])
        st.session_state["orchestrator"] = WorkflowOrchestrator(project_dir, max_rework=config.workflow.max_rework)
        st.session_state["current_project_dir"] = str(project_dir)
    return st.session_state["orchestrator"]


def _on_provider_change() -> None:
    """Reset model to the recommended default when provider changes."""
    provider = st.session_state["llm_provider"]
    st.session_state["llm_model"] = default_model(provider)


def render_sidebar() -> None:
    with st.sidebar:
        st.title("PaperMind Suite")
        st.markdown("---")

        st.subheader("1. LLM 设置")
        st.selectbox(
            "Provider",
            options=list(RECOMMENDED_MODELS.keys()),
            key="llm_provider",
            on_change=_on_provider_change,
        )
        available_models = list_models(st.session_state["llm_provider"])
        current_model = st.session_state["llm_model"]
        model_index = available_models.index(current_model) if current_model in available_models else 0
        st.selectbox("Model", options=available_models, index=model_index, key="llm_model")
        st.caption("API Key 请通过环境变量设置，如 DEEPSEEK_API_KEY")
        st.markdown("---")

        st.subheader("2. 创建/加载项目")
        project_name = st.text_input("项目名称", value="demo_project")
        data_path = st.text_input("数据文件路径", value="examples/demo_project/raw_data.csv")

        if st.button("初始化项目", use_container_width=True):
            if not project_name:
                st.error("请输入项目名称")
                return
            config = load_config(None)
            project = Project(project_name, root_dir=config.project.output_root, config=config)
            dirs = project.init()
            st.session_state["project_dir"] = str(project.project_dir)
            st.session_state["project_name"] = project_name
            st.session_state["data_path"] = data_path
            # Reset orchestrator
            st.session_state.pop("orchestrator", None)
            st.success(f"项目已初始化: {project.project_dir}")

        if "project_dir" in st.session_state:
            st.info(f"当前项目: {st.session_state['project_name']}")
            st.caption(st.session_state["project_dir"])


@st.cache_data
def list_output_files(project_dir: str) -> list[Path]:
    path = Path(project_dir)
    if not path.exists():
        return []
    files = [p for p in path.rglob("*") if p.is_file()]
    return sorted(files)


def render_run_agent() -> None:
    st.header("运行 Agent")
    if "project_dir" not in st.session_state:
        st.info("请先在左侧创建或加载项目")
        return

    selected_label = st.selectbox("选择 Agent", list(AGENT_REGISTRY.keys()))
    agent_id = agent_id_from_label(selected_label)
    agent_cls = AGENT_REGISTRY[selected_label]

    # Default params suggestion based on agent
    default_params = suggest_params(agent_id, st.session_state.get("data_path", ""), st.session_state["project_dir"])
    params_json = st.text_area("Agent 参数 (JSON)", value=json.dumps(default_params, ensure_ascii=False, indent=2), height=150)

    col1, col2 = st.columns([1, 4])
    with col1:
        run_button = st.button("运行", use_container_width=True)

    if run_button:
        try:
            params = json.loads(params_json)
        except json.JSONDecodeError as exc:
            st.error(f"JSON 格式错误: {exc}")
            return

        orch = ensure_orchestrator()
        if agent_id not in orch._agents:
            orch.register_agent(agent_cls())

        with st.spinner(f"正在运行 {agent_id}..."):
            result = orch.run_agent(agent_id, params)

        if result.is_success():
            st.success(f"{agent_id} 运行成功")
            st.json(result.outputs)
        else:
            st.error(f"{agent_id} 运行失败: {result.error or result.logs}")


def _current_llm_config() -> dict:
    return {
        "provider": st.session_state.get("llm_provider", "mock"),
        "model": st.session_state.get("llm_model", default_model("mock")),
    }


def suggest_params(agent_id: str, data_path: str, project_dir: str) -> dict:
    llm_config = _current_llm_config()
    project_dir_path = Path(project_dir)
    if agent_id == "A1.1":
        return {"input_data_path": data_path}
    if agent_id == "A2.1":
        return {"source_type": "plaintext", "input_file": str(project_dir_path / "literature" / "wos_export.txt")}
    if agent_id == "A2.2":
        return {"literature_corpus.jsonl": str(project_dir_path / "literature" / "literature_corpus.jsonl")}
    if agent_id == "A2.3":
        return {"literature_corpus.jsonl": str(project_dir_path / "literature" / "literature_corpus.jsonl")}
    if agent_id == "A3.1":
        return {
            "data_profile.json": str(project_dir_path / "protocol" / "data_profile.json"),
            "literature_corpus.jsonl": str(project_dir_path / "literature" / "literature_corpus.jsonl"),
            "llm_config": llm_config,
        }
    if agent_id == "A3.2":
        return {
            "gap_analysis.md": str(project_dir_path / "protocol" / "gap_analysis.md"),
            "comparison_matrix.csv": str(project_dir_path / "protocol" / "comparison_matrix.csv"),
            "llm_config": llm_config,
        }
    if agent_id == "A4.1":
        return {
            "data_path": data_path,
            "target_variable": "outcome",
            "llm_config": llm_config,
        }
    if agent_id == "A5.0":
        return {
            "proposal_list.md": str(project_dir_path / "protocol" / "proposal_list.md"),
            "llm_config": llm_config,
        }
    if agent_id == "A6.1":
        return {
            "final_study_protocol.md": str(project_dir_path / "protocol" / "final_study_protocol.md"),
            "data_path": data_path,
            "outcome": "outcome",
            "exposure": "age",
        }
    if agent_id == "A7.1":
        return {
            "model_results.json": str(project_dir_path / "figures" / "analysis" / "model_results.json"),
            "data_path": data_path,
        }
    if agent_id == "A8.1":
        return {
            "model_results.json": str(project_dir_path / "figures" / "analysis" / "model_results.json"),
            "data_path": data_path,
        }
    if agent_id in ("A9.1", "A9.2", "A9.4", "A9.5"):
        return {
            "final_study_protocol.md": str(project_dir_path / "protocol" / "final_study_protocol.md"),
            "llm_config": llm_config,
        }
    if agent_id == "A9.3":
        return {
            "eda_findings.md": str(project_dir_path / "protocol" / "eda_findings.md"),
            "llm_config": llm_config,
        }
    if agent_id == "A10.1":
        return {
            "sections": [
                str(project_dir_path / "manuscript" / "introduction.md"),
                str(project_dir_path / "manuscript" / "methods.md"),
                str(project_dir_path / "manuscript" / "results.md"),
                str(project_dir_path / "manuscript" / "discussion.md"),
            ],
            "llm_config": llm_config,
        }
    if agent_id == "A10.2":
        return {
            "sections": [
                str(project_dir_path / "manuscript" / "introduction.md"),
                str(project_dir_path / "manuscript" / "methods.md"),
            ],
        }
    if agent_id == "A10.3":
        return {
            "sections": [
                str(project_dir_path / "manuscript" / "introduction.md"),
                str(project_dir_path / "manuscript" / "results.md"),
            ],
            "llm_config": llm_config,
        }
    return {}


def render_status() -> None:
    st.header("项目状态")
    if "project_dir" not in st.session_state:
        st.info("请先在左侧创建或加载项目")
        return

    orch = ensure_orchestrator()
    st.subheader("工作流状态")
    st.write(f"当前状态: `{orch.state_machine.state.value}`")
    st.write(f"已注册 Agent: {', '.join(orch._agents.keys()) or '无'}")

    st.subheader("审计日志")
    logs = orch.logger.read()
    if not logs:
        st.caption("暂无日志")
    else:
        st.dataframe(logs, use_container_width=True)


def render_outputs() -> None:
    st.header("输出文件")
    if "project_dir" not in st.session_state:
        st.info("请先在左侧创建或加载项目")
        return

    files = list_output_files(st.session_state["project_dir"])
    if not files:
        st.caption("暂无输出文件")
        return

    project_dir = Path(st.session_state["project_dir"])
    file_labels = [str(f.relative_to(project_dir)) for f in files]
    selected = st.selectbox("选择文件", file_labels)
    if selected:
        target = project_dir / selected
        st.caption(f"大小: {target.stat().st_size} bytes")
        if target.suffix.lower() in {".png", ".jpg", ".jpeg"}:
            st.image(str(target))
        elif target.suffix.lower() == ".html":
            st.components.v1.html(target.read_text(encoding="utf-8"), height=600, scrolling=True)
        else:
            content = target.read_text(encoding="utf-8", errors="replace")
            st.text_area("内容", content, height=500)


def main() -> None:
    render_sidebar()

    tab_run, tab_status, tab_outputs = st.tabs(["运行 Agent", "项目状态", "输出文件"])
    with tab_run:
        render_run_agent()
    with tab_status:
        render_status()
    with tab_outputs:
        render_outputs()


if __name__ == "__main__":
    main()
