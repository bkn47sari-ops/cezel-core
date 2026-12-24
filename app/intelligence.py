"""Deterministic task-brief generation for CEZEL.

This layer structures work and validation criteria. It does not reason with a
language model, execute code, or claim that a task has been completed.
"""
from __future__ import annotations

from typing import Any

from app import orchestrator

OUTPUT_CONTRACTS: dict[str, dict[str, Any]] = {
    "AI-1": {
        "required_fields": ["summary", "assumptions", "reasoning_steps", "claims", "open_questions"],
        "checks": ["Check internal consistency", "Separate facts from assumptions", "Identify unresolved questions"],
    },
    "AI-2": {
        "required_fields": ["summary", "design", "implementation_steps", "tests", "risks"],
        "checks": ["Check feasibility", "Identify failure modes", "Specify testable acceptance criteria"],
    },
    "AI-3": {
        "required_fields": ["summary", "evidence", "alternatives", "claims", "uncertainties"],
        "checks": ["Distinguish evidence from speculation", "Compare credible alternatives", "Record source gaps"],
    },
}


def build_blueprint(mode: str, objective: str, constraints: list[str] | None = None) -> dict[str, Any]:
    """Build a bounded, auditable work blueprint without dispatching tasks."""
    if not isinstance(objective, str) or not 5 <= len(objective.strip()) <= 4000:
        raise ValueError("Objective must contain 5 to 4000 characters")
    stages = orchestrator.build_plan(mode, objective.strip())
    normalized_constraints = [str(item).strip() for item in (constraints or []) if str(item).strip()]
    if len(normalized_constraints) > 20:
        raise ValueError("At most 20 constraints are allowed")

    planned_stages = []
    for stage in stages:
        contract = OUTPUT_CONTRACTS[stage["core"]]
        planned_stages.append({
            **stage,
            "input_contract": {
                "objective": objective.strip(),
                "constraints": normalized_constraints,
                "must_not_assume": [
                    "Other cores' private memory",
                    "Unprovided files, credentials, or external services",
                    "That an earlier stage succeeded unless its result is supplied",
                ],
            },
            "output_contract": contract,
            "handoff_policy": "Share only this task's explicit result through the recipient's authenticated inbox.",
            "execution": "not_started",
        })

    return {
        "blueprint_version": "1.0",
        "mode": mode,
        "objective": objective.strip(),
        "constraints": normalized_constraints,
        "stages": planned_stages,
        "validation_policy": [
            "Every stage must return the required output fields or report why it cannot.",
            "Claims must be structured and traceable to supplied evidence.",
            "Uncertainty and missing information must be explicit.",
            "No stage may deploy code, alter credentials, or modify another core's memory.",
            "A human must approve production changes.",
        ],
        "status": "blueprint_only",
        "execution": "not_started",
        "limitations": [
            "This blueprint is deterministic; no language model was called.",
            "It does not infer facts, execute tasks, or guarantee correctness.",
        ],
    }
