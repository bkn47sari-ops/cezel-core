from app.knowledge_snapshot_diff import compare_snapshots


def snapshot(snapshot_id, result):
    return {"snapshot_id": snapshot_id, "node_id": "claim-1", "result": result}


def test_snapshot_comparison_reports_added_removed_and_count_changes():
    before = snapshot("old", {
        "core_coverage": ["AI-1", "AI-2"],
        "review_count": 2,
        "average_confidence": 0.6,
        "agreements": [{"text": "same point", "count": 1}, {"text": "removed point", "count": 2}],
        "disagreements": [],
        "missing_context": [],
        "caveats": [],
    })
    after = snapshot("new", {
        "core_coverage": ["AI-1", "AI-3"],
        "review_count": 2,
        "average_confidence": 0.8,
        "agreements": [{"text": "same point", "count": 2}, {"text": "added point", "count": 1}],
        "disagreements": [],
        "missing_context": [],
        "caveats": [],
    })

    result = compare_snapshots(before, after)

    assert result["feedback"]["agreements"]["added"] == [{"text": "added point", "count": 1}]
    assert result["feedback"]["agreements"]["removed"] == [{"text": "removed point", "count": 2}]
    assert result["feedback"]["agreements"]["count_changed"] == [
        {"text": "same point", "before": 1, "after": 2}
    ]
    assert result["core_coverage"] == {"added": ["AI-3"], "removed": ["AI-2"]}
    assert result["average_confidence"]["delta"] == 0.2
    assert result["semantic_equivalence_assessed"] is False
    assert result["factual_accuracy_verified"] is False


def test_snapshot_comparison_handles_missing_confidence():
    result = compare_snapshots(
        snapshot("old", {"average_confidence": None}),
        snapshot("new", {"average_confidence": 0.7}),
    )
    assert result["average_confidence"]["delta"] is None
