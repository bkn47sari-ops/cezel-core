"""Deterministic aggregation of submitted knowledge-graph reviews."""
from __future__ import annotations

from collections import Counter
from typing import Any


def _group_exact(items: list[str]) -> list[dict[str, Any]]:
    counts = Counter(" ".join(item.split()) for item in items if item.strip())
    return [
        {"text": text, "count": count}
        for text, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0].casefold()))
    ]


def synthesize_reviews(node_id: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    allowed = {"AI-1", "AI-2", "AI-3"}
    normalized = [item for item in results if item.get("assigned_core") in allowed]
    cores = sorted({item["assigned_core"] for item in normalized})
    summaries = [item["result"] for item in normalized]
    confidence_values = [
        float(item["confidence"])
        for item in summaries
        if isinstance(item.get("confidence"), (int, float))
        and not isinstance(item.get("confidence"), bool)
        and 0.0 <= float(item["confidence"]) <= 1.0
    ]
    return {
        "node_id": node_id,
        "status": "complete" if cores == ["AI-1", "AI-2", "AI-3"] else "awaiting_reviews",
        "review_count": len(normalized),
        "core_coverage": cores,
        "missing_cores": sorted(allowed - set(cores)),
        "all_cores_submitted": cores == ["AI-1", "AI-2", "AI-3"],
        "agreements": _group_exact([value for result in summaries for value in result.get("agreements", [])]),
        "disagreements": _group_exact([value for result in summaries for value in result.get("disagreements", [])]),
        "missing_context": _group_exact([value for result in summaries for value in result.get("missing_context", [])]),
        "caveats": _group_exact([value for result in summaries for value in result.get("caveats", [])]),
        "average_confidence": round(sum(confidence_values) / len(confidence_values), 4) if confidence_values else None,
        "semantic_consensus_assessed": False,
        "factual_accuracy_verified": False,
        "execution": "deterministic_aggregation",
        "limitations": [
            "Feedback is grouped by exact normalized text only; semantic equivalence is not assessed.",
            "Confidence is a self-reported reviewer value, not a calibrated probability.",
            "Aggregation does not establish factual accuracy or reviewer correctness.",
            "No AI model was called.",
        ],
    }
