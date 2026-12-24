"""Rule-based self-evaluation of CEZEL core outputs.

Scores measure observable structure and process signals, never truth,
intelligence, or the quality of hidden reasoning.
"""
from __future__ import annotations

from typing import Any

from app.validation import validate_core_result


def evaluate_core_result(core: str, result: dict[str, Any]) -> dict[str, Any]:
    validation = validate_core_result(core, result)
    errors = validation["errors"]
    required = {
        "AI-1": ["summary", "assumptions", "reasoning_steps", "claims", "open_questions"],
        "AI-2": ["summary", "design", "implementation_steps", "tests", "risks"],
        "AI-3": ["summary", "evidence", "alternatives", "claims", "uncertainties"],
    }[core]

    completeness_ok = all(
        field in result and result[field] not in (None, "", [])
        for field in required
    )
    structure_ok = validation["valid"]
    trace_field = "claims" if core in ("AI-1", "AI-3") else "tests"
    trace_value = result.get(trace_field)
    traceability_ok = bool(trace_value) and isinstance(trace_value, (dict, list))
    uncertainty_field = {"AI-1": "open_questions", "AI-2": "risks", "AI-3": "uncertainties"}[core]
    uncertainty_ok = isinstance(result.get(uncertainty_field), list) and bool(result[uncertainty_field])

    dimensions = [
        {"name": "completeness", "weight": 40, "passed": completeness_ok},
        {"name": "structure", "weight": 30, "passed": structure_ok},
        {"name": "traceability_signal", "weight": 20, "passed": traceability_ok},
        {"name": "uncertainty_and_risk_reporting", "weight": 10, "passed": uncertainty_ok},
    ]
    score = sum(item["weight"] for item in dimensions if item["passed"])
    suggestions = []
    if not completeness_ok:
        suggestions.append("Fill every required output-contract field with meaningful content.")
    if not structure_ok:
        suggestions.append("Correct the schema errors: " + "; ".join(errors[:5]))
    if not traceability_ok:
        suggestions.append(f"Add explicit structured entries to '{trace_field}'.")
    if not uncertainty_ok:
        suggestions.append(f"Expand '{uncertainty_field}' with concrete unresolved questions or risks.")
    if not suggestions:
        suggestions.append("No structural improvement was identified by the current rubric; perform human factual and domain review.")

    return {
        "core": core,
        "score": score,
        "maximum_score": 100,
        "rating": "meets_structural_checks" if score == 100 else "needs_improvement",
        "dimensions": dimensions,
        "suggestions": suggestions,
        "validation": validation,
        "limitations": [
            "This score measures only explicit structure and reporting signals.",
            "It does not measure intelligence, truth, source quality, mathematical correctness, or reasoning quality.",
            "A perfect score is not approval for deployment or consequential use.",
            "No model is called and no result is modified.",
        ],
    }
