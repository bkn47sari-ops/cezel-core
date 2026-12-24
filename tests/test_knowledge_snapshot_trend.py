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
    assert report["semantic_trend_assessed"] is False
    assert report["factual_accuracy_verified"] is False
