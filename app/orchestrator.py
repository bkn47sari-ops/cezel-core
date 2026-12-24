"""Deterministic planning for multi-core CEZEL workflows.

This module creates task blueprints only. It does not invoke models or dispatch work.
"""
from __future__ import annotations

from typing import Any

WORKFLOWS: dict[str, list[dict[str, Any]]] = {
    "parallel_review": [
        {"core": "AI-1", "task_type": "analysis", "label": "Analysis"},
        {"core": "AI-2", "task_type": "software", "label": "Engineering review"},
        {"core": "AI-3", "task_type": "research", "label": "Research review"},
    ],
    "sequential_review": [
        {"core": "AI-1", "task_type": "analysis", "label": "Initial analysis"},
        {"core": "AI-3", "task_type": "research", "label": "Research and challenge"},
        {"core": "AI-2", "task_type": "software", "label": "Engineering assessment"},
    ],
    "analysis_then_engineering": [
        {"core": "AI-1", "task_type": "analysis", "label": "Analysis"},
        {"core": "AI-2", "task_type": "software", "label": "Engineering"},
    ],
}


def build_plan(mode: str, objective: str) -> list[dict[str, Any]]:
    if mode not in WORKFLOWS:
        raise ValueError("Unsupported orchestration workflow")
    stages = WORKFLOWS[mode]
    plan: list[dict[str, Any]] = []
    for index, stage in enumerate(stages):
        dependencies = [] if mode == "parallel_review" or index == 0 else [index - 1]
        plan.append({
            "stage": index + 1,
            "label": stage["label"],
            "core": stage["core"],
            "task_type": stage["task_type"],
            "objective": f"{stage['label']}: {objective}",
            "depends_on_stages": dependencies,
        })
    return plan
