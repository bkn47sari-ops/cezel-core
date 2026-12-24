"""Deterministic comparison of immutable knowledge review snapshots."""
from __future__ import annotations

_FIELDS = ("agreements", "disagreements", "missing_context", "caveats")


def compare_snapshots(before: dict, after: dict) -> dict:
    old = before["result"]
    new = after["result"]
    changes = {}
    for field in _FIELDS:
        old_items = {item["text"]: item["count"] for item in old.get(field, [])}
        new_items = {item["text"]: item["count"] for item in new.get(field, [])}
        changes[field] = {
            "added": [
                {"text": text, "count": new_items[text]}
                for text in sorted(new_items.keys() - old_items.keys(), key=str.casefold)
            ],
            "removed": [
                {"text": text, "count": old_items[text]}
                for text in sorted(old_items.keys() - new_items.keys(), key=str.casefold)
            ],
            "count_changed": [
                {"text": text, "before": old_items[text], "after": new_items[text]}
                for text in sorted(old_items.keys() & new_items.keys(), key=str.casefold)
                if old_items[text] != new_items[text]
            ],
        }
    old_cores = set(old.get("core_coverage", []))
    new_cores = set(new.get("core_coverage", []))
    old_confidence = old.get("average_confidence")
    new_confidence = new.get("average_confidence")
    return {
        "node_id": before["node_id"],
        "before_snapshot_id": before["snapshot_id"],
        "after_snapshot_id": after["snapshot_id"],
        "core_coverage": {
            "added": sorted(new_cores - old_cores),
            "removed": sorted(old_cores - new_cores),
        },
        "review_count": {
            "before": old.get("review_count", 0),
            "after": new.get("review_count", 0),
            "delta": new.get("review_count", 0) - old.get("review_count", 0),
        },
        "average_confidence": {
            "before": old_confidence,
            "after": new_confidence,
            "delta": round(new_confidence - old_confidence, 4)
            if old_confidence is not None and new_confidence is not None else None,
        },
        "feedback": changes,
        "semantic_equivalence_assessed": False,
        "factual_accuracy_verified": False,
        "execution": "deterministic_snapshot_comparison",
    }
