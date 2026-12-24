from app.research import analyze_research


def test_research_map_detects_conflicts_and_publisher_corroboration():
    report = analyze_research("Compare battery technologies", [
        {
            "title": "Study A", "url": "https://example.org/a",
            "publisher": "Lab One", "published_at": "2026-01-01",
            "excerpt": "A submitted excerpt.",
            "claims": {"energy_density": 250, "lifespan": "10 years"},
        },
        {
            "title": "Study B", "url": "https://example.net/b",
            "publisher": "Lab Two", "published_at": "2026-02-01",
            "excerpt": "Another submitted excerpt.",
            "claims": {"energy_density": 220, "lifespan": "10 years"},
        },
    ])
    assert report["status"] == "evidence_map_created"
    assert report["source_count"] == 2
    assert report["corroboration"][0]["distinct_publisher_count"] == 2
    assert report["corroboration"][0]["independent_publisher_corroboration"] is True
    assert report["conflicts"][0]["claim_key"] == "energy_density"
    assert report["sources"][0]["metadata_score"] == 5
    assert any("not independently verified" in item for item in report["limitations"])


def test_research_map_flags_incomplete_metadata_and_rejects_unsafe_url_shape():
    report = analyze_research("Check source metadata", [{
        "title": "Unfinished source",
        "url": "javascript:alert(1)",
        "publisher": "",
        "published_at": None,
        "excerpt": "",
        "claims": {},
    }])
    assert report["sources"][0]["metadata_score"] == 1
    assert "reference_url_valid" in report["evidence_gaps"][0]["missing_or_invalid"]
    assert report["conflicts"] == []
