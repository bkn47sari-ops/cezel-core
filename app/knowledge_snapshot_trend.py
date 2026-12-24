"""Deterministic time-series view over immutable review snapshots."""


def build_snapshot_trend(snapshots: list[dict]) -> dict:
    ordered = sorted(
        snapshots,
        key=lambda item: (item.get("created_at") or "", item["snapshot_id"]),
    )
    points = []
    for item in ordered:
        result = item["result"]
        points.append({
            "snapshot_id": item["snapshot_id"],
            "created_at": item.get("created_at"),
            "review_count": result.get("review_count", 0),
            "core_coverage": sorted(result.get("core_coverage", [])),
            "agreement_items": len(result.get("agreements", [])),
            "disagreement_items": len(result.get("disagreements", [])),
            "missing_context_items": len(result.get("missing_context", [])),
            "caveat_items": len(result.get("caveats", [])),
            "average_confidence": result.get("average_confidence"),
        })
    return {
        "points": points,
        "count": len(points),
        "chronological": True,
        "semantic_trend_assessed": False,
        "factual_accuracy_verified": False,
        "execution": "deterministic_snapshot_trend",
    }
