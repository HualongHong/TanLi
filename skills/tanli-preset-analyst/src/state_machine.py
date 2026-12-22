from __future__ import annotations

from typing import Any, Dict, Optional

STATES = (
    "INTAKE", "PREFLIGHT", "PLANNED", "WAIT_G1", "WAIT_G2", "WAIT_G3",
    "READY_TO_RUN", "RUNNING", "SUCCEEDED", "FAILED", "BLOCKED",
    "BUNDLED", "IMPORTED", "REVIEWED", "EVIDENCE_EXPORTED", "CANCELLED",
)

# Pure state transition table: failure and blocked states never advance silently.
ALLOWED_TRANSITIONS: Dict[str, Dict[str, str]] = {
    "INTAKE": {"preflight_pass": "PREFLIGHT", "preflight_block": "BLOCKED", "cancel": "CANCELLED"},
    "PREFLIGHT": {"plan_created_no_gate": "PLANNED", "plan_created_gate_G1": "WAIT_G1",
                  "plan_created_gate_G2": "WAIT_G2", "plan_created_gate_G3": "WAIT_G3",
                  "cancel": "CANCELLED"},
    "PLANNED": {"run_requested": "RUNNING", "invalidate": "PLANNED", "cancel": "CANCELLED"},
    "WAIT_G1": {"gate_G1_approved": "READY_TO_RUN", "gate_rejected": "CANCELLED", "invalidate": "PLANNED"},
    "WAIT_G2": {"gate_G2_approved": "READY_TO_RUN", "gate_rejected": "CANCELLED", "invalidate": "PLANNED"},
    "WAIT_G3": {"gate_G3_approved": "READY_TO_RUN", "gate_rejected": "CANCELLED", "invalidate": "PLANNED"},
    "READY_TO_RUN": {"run_requested": "RUNNING", "invalidate": "PLANNED", "cancel": "CANCELLED"},
    "RUNNING": {"run_succeeded": "SUCCEEDED", "run_failed": "FAILED", "run_timeout": "FAILED", "run_blocked": "BLOCKED"},
    "SUCCEEDED": {"bundle_created": "BUNDLED", "results_imported": "IMPORTED", "reviewed": "REVIEWED"},
    "BUNDLED": {"run_requested": "RUNNING", "results_imported": "IMPORTED", "cancel": "CANCELLED"},
    "IMPORTED": {"reviewed": "REVIEWED", "review_block": "BLOCKED"},
    "REVIEWED": {"export_evidence": "EVIDENCE_EXPORTED", "review_block": "BLOCKED", "run_requested": "RUNNING"},
    "FAILED": {"replan": "INTAKE", "cancel": "CANCELLED"},
    "BLOCKED": {"replan": "INTAKE", "cancel": "CANCELLED"},
    "CANCELLED": {"replan": "INTAKE"},
}

TERMINAL_SUCCESS = "EVIDENCE_EXPORTED"


class StateTransitionError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def transition(current: str, event: str) -> str:
    if current not in ALLOWED_TRANSITIONS:
        raise StateTransitionError("UNKNOWN_STATE", "unknown state %r" % current)
    nxt = ALLOWED_TRANSITIONS[current].get(event)
    if nxt is None:
        raise StateTransitionError("ILLEGAL_TRANSITION", "event %r not allowed from state %s" % (event, current))
    return nxt


def initial_state_for_gates(gates: list) -> str:
    ordered = [g for g in ("G1", "G2", "G3") if g in gates]
    if not ordered:
        return "PLANNED"
    return "WAIT_%s" % ordered[0]


def advance_with_plan_and_approvals(plan: Dict[str, Any], approvals: list, input_hashes_now: Dict[str, str],
                                    env_locks_now: Dict[str, Any]) -> Dict[str, Any]:
    """Pure decision helper: verifies TOCTOU bindings before allowing RUNNING."""
    from decisions import compute_plan_hash

    computed_plan_sha = compute_plan_hash(plan)
    if computed_plan_sha != plan.get("plan_sha256"):
        raise StateTransitionError("PLAN_SELF_HASH_INVALID", "plan content was modified after creation")

    if input_hashes_now != plan.get("input_hashes", {}):
        raise StateTransitionError("INPUT_CONTENT_CHANGED", "one or more input content hashes changed since plan approval window opened")

    env_now_cmp = {k: v for k, v in (env_locks_now or {}).items()}
    env_plan_cmp = {k: v for k, v in (plan.get("environment_locks") or {}).items()}
    if env_now_cmp != env_plan_cmp:
        raise StateTransitionError("ENV_LOCK_CHANGED", "environment lock hashes changed since plan creation; re-plan and re-approve")

    required_gates = plan.get("human_gates_required", [])
    for gate in required_gates:
        relevant = [a for a in approvals if a.get("gate") == gate and a.get("plan_sha256") == plan["plan_sha256"]]
        if not relevant:
            raise StateTransitionError("MISSING_APPROVAL_FOR_GATE", "missing approval for gate %s" % gate)
        latest = relevant[-1]
        if latest.get("choice") != "approve":
            raise StateTransitionError("GATE_NOT_APPROVED", "latest decision for gate %s is %r (not approve)" % (gate, latest.get("choice")))
        if not latest.get("selected_option_id"):
            raise StateTransitionError("MISSING_OPTION_ID", "approval for gate %s lacks selected_option_id" % gate)
    return {"ok": True, "next_state": "RUNNING", "plan_sha256": plan["plan_sha256"]}
