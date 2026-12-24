"""Deterministic aggregation for completed orchestrator plans."""

import json
from collections import defaultdict
from typing import Any


def aggregate_plan(plan_id: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    if not tasks:
        raise ValueError("No tasks found for this plan")

    statuses = [task["status"] for task in tasks]
    if "failed" in statuses:
        plan_status = "failed"
    elif "cancelled" in statuses:
        plan_status = "cancelled"
    elif all(status == "completed" for status in statuses):
        plan_status = "completed"
    elif any(status in ("queued_waiting_for_worker", "worker_claimed") for status in statuses):
        plan_status = "in_progress"
    else:
        plan_status = "planned_not_dispatched"

    outputs: list[dict[str, Any]] = []
    claims_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for task in sorted(tasks, key=lambda item: (item.get("created_at") or "", item["task_id"])):
        if task["status"] != "completed":
            continue
        result = task.get("result") or {}
        outputs.append({
            "task_id": task["task_id"],
            "core": task["assigned_core"],
            "result": result,
        })
        claims = result.get("claims") if isinstance(result, dict) else None
        if isinstance(claims, dict):
            for key, value in claims.items():
                claims_by_key[str(key)].append({
                    "task_id": task["task_id"],
                    "core": task["assigned_core"],
                    "value": value,
                    "normalized": json.dumps(value, sort_keys=True, ensure_ascii=False),
                })

    conflicts = []
    for key, claims in sorted(claims_by_key.items()):
        distinct = {claim["normalized"] for claim in claims}
        if len(distinct) > 1:
            conflicts.append({
                "claim": key,
                "values": [
                    {name: claim[name] for name in ("task_id", "core", "value")}
                    for claim in claims
                ],
            })

    return {
        "plan_id": plan_id,
        "status": plan_status,
        "task_count": len(tasks),
        "completed_count": sum(status == "completed" for status in statuses),
        "failed_count": sum(status == "failed" for status in statuses),
        "cancelled_count": sum(status == "cancelled" for status in statuses),
        "pending_count": sum(status in ("planned_not_dispatched", "queued_waiting_for_worker", "worker_claimed") for status in statuses),
        "outputs": outputs,
        "conflicts": conflicts,
        "report": {
            "status": plan_status,
            "completed_outputs": outputs,
            "conflicts": conflicts,
            "limitations": [
                "Conflict detection compares only matching keys in structured result.claims objects.",
                "Free-text semantic disagreements are not inferred; no language model is used for aggregation.",
            ],
        },
    }
