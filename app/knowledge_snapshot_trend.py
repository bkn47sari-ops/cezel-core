"""Deterministic time-series and adjacent-snapshot change analysis."""


def build_snapshot_trend(snapshots: list[dict]) -> dict:
    ordered = sorted(
        snapshots,
        key=lambda item: (item.get("created_at") or "", item["snapshot_id"]),
    )
    points = []
    previous = None
    metric_keys = (
        "review_count",
        "agreement_items",
        "disagreement_items",
        "missing_context_items",
        "caveat_items",
    )
    for item in ordered:
        result = item["result"]
        coverage = sorted(result.get("core_coverage", []))
        point = {
            "snapshot_id": item["snapshot_id"],
            "created_at": item.get("created_at"),
            "review_count": result.get("review_count", 0),
            "core_coverage": coverage,
            "agreement_items": len(result.get("agreements", [])),
            "disagreement_items": len(result.get("disagreements", [])),
            "missing_context_items": len(result.get("missing_context", [])),
            "caveat_items": len(result.get("caveats", [])),
            "average_confidence": result.get("average_confidence"),
        }
        if previous is None:
            point["change_from_previous"] = None
        else:
            deltas = {
                key: point[key] - previous[key]
                for key in metric_keys
            }
            before_confidence = previous["average_confidence"]
            after_confidence = point["average_confidence"]
            confidence_delta = (
                after_confidence - before_confidence
                if isinstance(before_confidence, (int, float))
                and isinstance(after_confidence, (int, float))
                else None
            )
            previous_coverage = set(previous["core_coverage"])
            current_coverage = set(coverage)
            point["change_from_previous"] = {
                "snapshot_id": previous["snapshot_id"],
                "metric_deltas": deltas,
                "core_coverage_added": sorted(current_coverage - previous_coverage),
                "core_coverage_removed": sorted(previous_coverage - current_coverage),
                "average_confidence_delta": confidence_delta,
            }
        points.append(point)
        previous = point
    return {
        "points": points,
        "count": len(points),
        "chronological": True,
        "change_analysis": "adjacent_snapshot_structural_deltas",
        "semantic_trend_assessed": False,
        "factual_accuracy_verified": False,
        "execution": "deterministic_snapshot_trend",
    }
