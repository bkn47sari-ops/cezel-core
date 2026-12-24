"""Deterministic validation for structured core outputs.

Validation checks shape and basic consistency only. It cannot establish that
claims are true or that reasoning is sound.
"""
from __future__ import annotations

import json
from typing import Any

from app.intelligence import OUTPUT_CONTRACTS

MAX_RESULT_BYTES = 64 * 1024


def validate_core_result(core: str, result: dict[str, Any]) -> dict[str, Any]:
    if core not in OUTPUT_CONTRACTS:
        raise ValueError("Unknown core")
    if not isinstance(result, dict):
        raise ValueError("Result must be a JSON object")

    try:
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        return {
            "core": core,
            "status": "rejected",
            "valid": False,
            "errors": ["Result must contain finite, JSON-serializable values only."],
            "warnings": [],
            "checked_fields": [],
            "limitations": ["Validation does not verify factual accuracy or reasoning quality."],
        }
    if len(encoded) > MAX_RESULT_BYTES:
        return {
            "core": core,
            "status": "rejected",
            "valid": False,
            "errors": [f"Result exceeds the {MAX_RESULT_BYTES}-byte limit."],
            "warnings": [],
            "checked_fields": [],
            "limitations": ["Validation does not verify factual accuracy or reasoning quality."],
        }

    required = OUTPUT_CONTRACTS[core]["required_fields"]
    errors: list[str] = []
    warnings: list[str] = []
    for field in required:
        if field not in result:
            errors.append(f"Missing required field: {field}")
        elif result[field] is None or result[field] == "" or result[field] == []:
            errors.append(f"Required field is empty: {field}")

    if "claims" in result and not isinstance(result["claims"], dict):
        errors.append("Field 'claims' must be a JSON object.")
    if "summary" in result and not isinstance(result["summary"], str):
        errors.append("Field 'summary' must be a string.")
    if isinstance(result.get("claims"), dict) and not result["claims"]:
        warnings.append("No structured claims were supplied.")

    if core == "AI-1" and "reasoning_steps" in result and not isinstance(result["reasoning_steps"], list):
        errors.append("Field 'reasoning_steps' must be a list.")
    if core == "AI-2" and "tests" in result and not isinstance(result["tests"], list):
        errors.append("Field 'tests' must be a list.")
    if core == "AI-3" and "evidence" in result and not isinstance(result["evidence"], list):
        errors.append("Field 'evidence' must be a list.")

    return {
        "core": core,
        "status": "accepted" if not errors else "rejected",
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checked_fields": [field for field in required if field in result],
        "result_bytes": len(encoded),
        "limitations": [
            "Validation checks structure and basic field types only.",
            "It does not verify factual accuracy, source authenticity, calculations, or reasoning quality.",
            "A structurally valid result must still be reviewed before consequential use.",
        ],
    }
