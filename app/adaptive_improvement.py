"""Deterministic adaptive improvement recommendations.

Only rubric failures are counted. No model is called and no source code,
configuration, credentials, or submitted result is changed.
"""
from __future__ import annotations

from typing import Any

DIMENSION_GUIDANCE = {
    "completeness": "Improve the core prompt/output contract so every required field is completed.",
    "structure": "Add schema-aware checks before a result is marked complete.",
    "traceability_signal": "Require explicit structured claims or test cases that can be reviewed.",
    "uncertainty_and_risk_reporting": "Require concrete unresolved questions, risks, and limitations.",
}


def build_improvement_report(
    core: str,
    evaluation: dict[str, Any],
    occurrence_counts: dict[str, int],
) -> dict[str, Any]:
    failed = [
        item["name"] for item in evaluation.get("dimensions", [])
        if not item.get("passed", False)
    ]
    findings = []
    for name in failed:
        count = int(occurrence_counts.get(name, 0))
        findings.append({
            "pattern": name,
            "occurrences": count,
            "recurring": count >= 3,
            "priority": "high" if count >= 3 else "normal",
            "recommendation": DIMENSION_GUIDANCE.get(name, "Review this failed evaluation dimension."),
        })
    return {
        "core": core,
        "status": "improvement_needed" if findings else "no_structural_issue_detected",
        "findings": findings,
        "recurring_patterns": [item["pattern"] for item in findings if item["recurring"]],
        "actions": [
            "Review the recommendation and supporting failed dimension.",
            "Create a human-reviewed evolution proposal if the change is justified.",
            "Test any approved change in an isolated branch before release.",
        ] if findings else [
            "Continue factual, domain, and security review; structural checks alone are insufficient."
        ],
        "execution": "not_started",
        "limitations": [
            "Occurrence counts represent submissions to this endpoint, not independently verified incidents.",
            "Recommendations are deterministic heuristics, not model-generated diagnoses.",
            "No code, prompt, configuration, memory, or result is modified automatically.",
            "A recurring pattern is a review signal, not proof of a root cause.",
        ],
    }
