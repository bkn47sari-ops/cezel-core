from app.knowledge_snapshot_trend import build_snapshot_trend


def test_snapshot_trend_orders_points_and_reports_structural_metrics():
    snapshots = [
        {"snapshot_id": "new", "created_at": "2026-02-02", "result": {
            "review_count": 3, "core_coverage": ["AI-3", "AI-1"],
            "agreements": [{"text": "A"}], "disagreements": [],
            "missing_context": [{"text": "M"}], "caveats": [],
            "average_confidence": 0.8,
        }},
        {"snapshot_id": "old", "created_at": "2026-02-01", "result": {
            "review_count": 1, "core_coverage": ["AI-1"],
            "agreements": [], "disagreements": [{"text": "D"}],
            "missing_context": [], "caveats": [{"text": "C"}],
            "average_confidence": 0.4,
        }},
    ]
    report = build_snapshot_trend(snapshots)
    assert [point["snapshot_id"] for point in report["points"]] == ["old", "new"]
    assert report["points"][1]["core_coverage"] == ["AI-1", "AI-3"]
    assert report["points"][1]["review_count"] == 3
    change = report["points"][1]["change_from_previous"]
    assert change["metric_deltas"]["review_count"] == 2
    assert change["core_coverage_added"] == ["AI-3"]
    assert change["average_confidence_delta"] == 0.4
    assert report["points"][0]["change_from_previous"] is None
    assert report["semantic_trend_assessed"] is False
    assert report["factual_accuracy_verified"] is False


def test_snapshot_trend_handles_missing_confidence():
    snapshots = [
        {"snapshot_id": "a", "created_at": "2026-01-01", "result": {
            "review_count": 1, "core_coverage": [], "average_confidence": None,
        }},
        {"snapshot_id": "b", "created_at": "2026-01-02", "result": {
            "review_count": 1, "core_coverage": [], "average_confidence": 0.5,
        }},
    ]
    report = build_snapshot_trend(snapshots)
    assert report["points"][1]["change_from_previous"]["average_confidence_delta"] is None
