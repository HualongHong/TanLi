"""FastAPI application for PaperMind Suite.

Implements the REST API described in the project specification:
- POST /v1/project/init
- POST /v1/project/{project_id}/stage/{stage_num}/run
- POST /v1/project/{project_id}/human-decision
- GET  /v1/project/{project_id}/status
- GET  /v1/project/{project_id}/output/{filename}
- POST /v1/project/{project_id}/abort
"""

from __future__ import annotations

import secrets
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from ..agents import (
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
from ..core.audit_logger import AuditLogger
from ..core.orchestrator import WorkflowOrchestrator
from ..project import Project
from ..utils.config import SuiteConfig, load_config

app = FastAPI(
    title="PaperMind Suite API",
    description="AI-powered research paper writing agent workflow",
    version="0.1.0",
)

# In-memory project registry.
# Key: project_id, Value: dict with project, orchestrator, config
PROJECTS: Dict[str, Dict[str, Any]] = {}

# Default agent registry: maps agent_id to agent class.
AGENT_REGISTRY: Dict[str, Any] = {
    "A1.1": DataQualityAgent,
    "A2.1": LiteratureCollectionAgent,
    "A2.2": BibliometricAgent,
    "A2.3": RAGBuilderAgent,
    "A3.1": GapAnalysisAgent,
    "A3.2": ProposalAgent,
    "A4.1": EDAAgent,
    "A5.0": ProtocolAgent,
    "A6.1": AnalysisCodeAgent,
    "A7.1": StatReviewAgent,
    "A8.1": FigureAgent,
    "A9.1": MethodsAgent,
    "A9.2": ResultsAgent,
    "A9.3": GroundedTheoryAgent,
    "A9.4": DiscussionAgent,
    "A9.5": IntroductionAgent,
    "A10.1": AbstractAgent,
    "A10.2": KeywordsAgent,
    "A10.3": TitleAgent,
}

DEFAULT_OUTPUT_ROOT = Path("./outputs")


class ProjectInitRequest(BaseModel):
    data_path: str = Field(..., description="Path to the raw data file")
    project_name: Optional[str] = Field(None, description="Optional project name")
    config: Dict[str, Any] = Field(default_factory=dict, description="Override config fields")


class ProjectInitResponse(BaseModel):
    project_id: str
    status: str
    project_dir: str


class StageRunRequest(BaseModel):
    agent_id: str = Field(..., description="Agent ID, e.g. A1.1")
    agent_params: Dict[str, Any] = Field(default_factory=dict, description="Inputs for the agent")


class StageRunResponse(BaseModel):
    status: str
    agent_id: str
    stage: int
    output_files: Dict[str, str]
    logs: str


class HumanDecisionRequest(BaseModel):
    decision_point: str = Field(..., description="H1-H8 or G1")
    decision: Dict[str, Any] = Field(default_factory=dict, description="Human decision payload")
    feedback: str = Field("", description="Optional feedback text")


class HumanDecisionResponse(BaseModel):
    status: str
    decision_point: str
    next_stage: int


class ProjectStatusResponse(BaseModel):
    current_stage: int
    current_state: str
    audit_log: List[Dict[str, Any]]
    registered_agents: List[str]


class AbortRequest(BaseModel):
    reason: str = Field("", description="Reason for aborting")


class AbortResponse(BaseModel):
    status: str
    preserved_outputs: List[str]


def _get_project(project_id: str) -> Dict[str, Any]:
    if project_id not in PROJECTS:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    return PROJECTS[project_id]


def _ensure_agent_registered(orchestrator: WorkflowOrchestrator, agent_id: str) -> None:
    if agent_id in orchestrator._agents:
        return
    agent_cls = AGENT_REGISTRY.get(agent_id)
    if agent_cls is None:
        raise HTTPException(status_code=400, detail=f"Unknown agent_id: {agent_id}")
    orchestrator.register_agent(agent_cls())


def _agent_stage(agent_id: str) -> int:
    if agent_id.startswith("A"):
        try:
            return int(agent_id.split(".")[0][1:])
        except ValueError:
            pass
    return 0


@app.post("/v1/project/init", response_model=ProjectInitResponse)
def init_project(request: ProjectInitRequest) -> ProjectInitResponse:
    """Initialize a new PaperMind project."""
    project_name = request.project_name or f"project_{secrets.token_hex(4)}"
    config = load_config(None)
    if request.config:
        # Simple shallow merge for top-level config keys
        for key, value in request.config.items():
            if hasattr(config, key) and isinstance(value, dict):
                current = getattr(config, key)
                for sub_key, sub_value in value.items():
                    if hasattr(current, sub_key):
                        setattr(current, sub_key, sub_value)

    project = Project(project_name, root_dir=config.project.output_root, config=config)
    dirs = project.init()

    # Copy data file into project data directory if it exists and is not already there
    data_source = Path(request.data_path)
    if data_source.exists():
        dest = dirs["data"] / data_source.name
        if data_source.resolve() != dest.resolve():
            shutil.copy2(str(data_source), str(dest))

    orchestrator = WorkflowOrchestrator(project.project_dir, max_rework=config.workflow.max_rework)
    project_id = secrets.token_urlsafe(12)

    PROJECTS[project_id] = {
        "project": project,
        "orchestrator": orchestrator,
        "config": config,
        "aborted": False,
    }

    return ProjectInitResponse(
        project_id=project_id,
        status="initialized",
        project_dir=str(project.project_dir),
    )


@app.post("/v1/project/{project_id}/stage/{stage_num}/run", response_model=StageRunResponse)
def run_stage(project_id: str, stage_num: int, request: StageRunRequest) -> StageRunResponse:
    """Run a specific agent for a project stage."""
    record = _get_project(project_id)
    if record.get("aborted"):
        raise HTTPException(status_code=410, detail="Project has been aborted")

    orchestrator = record["orchestrator"]
    agent_id = request.agent_id

    expected_stage = _agent_stage(agent_id)
    if expected_stage != stage_num:
        raise HTTPException(
            status_code=400,
            detail=f"Agent {agent_id} belongs to stage {expected_stage}, not {stage_num}",
        )

    _ensure_agent_registered(orchestrator, agent_id)

    result = orchestrator.run_agent(agent_id, request.agent_params)
    orchestrator.advance_state()

    return StageRunResponse(
        status=result.status.value,
        agent_id=agent_id,
        stage=stage_num,
        output_files=result.outputs,
        logs=result.logs,
    )


@app.post("/v1/project/{project_id}/human-decision", response_model=HumanDecisionResponse)
def human_decision(project_id: str, request: HumanDecisionRequest) -> HumanDecisionResponse:
    """Record a human decision at a decision point."""
    record = _get_project(project_id)
    orchestrator = record["orchestrator"]

    from ..core.gateway import DecisionGateway

    decision = DecisionGateway.human_decision(
        request.decision_point,
        request.decision,
        request.feedback,
    )

    orchestrator.logger.log(
        stage=orchestrator.state_machine.state.value,
        agent_id="HUMAN",
        event="human_decision",
        status="accepted",
        human_decision={
            "decision_point": request.decision_point,
            "decision": request.decision,
            "feedback": request.feedback,
        },
    )

    # Advance state for human points (except G1 which is handled by evaluate_gateway)
    if request.decision_point.startswith("H"):
        orchestrator.advance_state()

    return HumanDecisionResponse(
        status=decision.outcome.value,
        decision_point=request.decision_point,
        next_stage=_agent_stage(orchestrator.state_machine.state.value),
    )


@app.get("/v1/project/{project_id}/status", response_model=ProjectStatusResponse)
def get_status(project_id: str) -> ProjectStatusResponse:
    """Get current project status and audit log."""
    record = _get_project(project_id)
    orchestrator = record["orchestrator"]

    return ProjectStatusResponse(
        current_stage=_agent_stage(orchestrator.state_machine.state.value),
        current_state=orchestrator.state_machine.state.value,
        audit_log=orchestrator.logger.read(),
        registered_agents=list(orchestrator._agents.keys()),
    )


@app.get("/v1/project/{project_id}/output/{filename}", response_model=None)
def get_output(project_id: str, filename: str) -> Response:
    """Download or view a project output file."""
    record = _get_project(project_id)
    project_dir = record["project"].project_dir.resolve()

    # Prevent directory traversal
    safe_name = Path(filename).name
    candidates = list(project_dir.rglob(safe_name))
    if not candidates:
        raise HTTPException(status_code=404, detail=f"File '{filename}' not found")

    target = candidates[0].resolve()
    # Ensure the file is within the project directory
    try:
        target.relative_to(project_dir)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path")

    if target.suffix.lower() in {".html", ".pdf", ".png", ".jpg", ".jpeg"}:
        return FileResponse(str(target))

    content = target.read_text(encoding="utf-8", errors="replace")
    return PlainTextResponse(content)


@app.post("/v1/project/{project_id}/abort", response_model=AbortResponse)
def abort_project(project_id: str, request: AbortRequest) -> AbortResponse:
    """Abort a running project."""
    record = _get_project(project_id)
    record["aborted"] = True

    orchestrator = record["orchestrator"]
    orchestrator.logger.log(
        stage=orchestrator.state_machine.state.value,
        agent_id="ORCHESTRATOR",
        event="project_aborted",
        status="aborted",
        metadata={"reason": request.reason},
    )

    project_dir = record["project"].project_dir
    preserved = [str(p) for p in project_dir.rglob("*") if p.is_file()]

    return AbortResponse(status="aborted", preserved_outputs=preserved)
