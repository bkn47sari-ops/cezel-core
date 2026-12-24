from app import storage


def test_research_evidence_persists_and_deduplicates_by_url_and_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "evidence.db"))
    storage.initialize()

    first, created = storage.save_research_evidence(
        "evidence-1",
        "https://research.example.org/report",
        "Energy report",
        "Research Lab",
        "2026-12-01",
        "abc123",
        "Extracted evidence text.",
        {"capacity": 42},
    )
    second, created_again = storage.save_research_evidence(
        "evidence-2",
        "https://research.example.org/report",
        "Energy report",
        "Research Lab",
        "2026-12-01",
        "abc123",
        "Extracted evidence text.",
        {"capacity": 99},
    )

    assert created is True
    assert created_again is False
    assert second["evidence_id"] == first["evidence_id"]
    assert second["claims"] == {"capacity": 42}
    assert len(storage.list_research_evidence()) == 1


def test_research_evidence_claim_comparison_flags_conflicting_submitted_values(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "evidence-claims.db"))
    storage.initialize()

    storage.save_research_evidence(
        "evidence-a", "https://a.example.org/report", "Report A", "Lab A",
        None, "hash-a", "Evidence A", {"capacity": 42},
    )
    storage.save_research_evidence(
        "evidence-b", "https://b.example.org/report", "Report B", "Lab B",
        None, "hash-b", "Evidence B", {"capacity": 39},
    )

    comparison = storage.compare_research_claims(" Capacity ")
    assert comparison["status"] == "conflicting_submitted_values"
    assert comparison["evidence_count"] == 2
    assert comparison["verified"] is False


def test_research_claim_assessment_requires_exact_excerpt_and_value(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "evidence-assessment.db"))
    storage.initialize()
    storage.save_research_evidence(
        "evidence-check",
        "https://research.example.org/report",
        "Capacity report",
        "Research Lab",
        None,
        "hash-check",
        "The measured capacity reached 42 gigawatt hours in 2026.",
        {"capacity": 42},
    )

    matched = storage.assess_research_claim_evidence(
        "evidence-check", "capacity",
        "The measured capacity reached 42 gigawatt hours in 2026.",
    )
    assert matched["support_status"] == "textual_value_match"
    assert matched["evidence_excerpt"].startswith("The measured")
    assert matched["verified"] is False

    missing_value = storage.assess_research_claim_evidence(
        "evidence-check", "capacity",
        "The measured capacity reached 39 gigawatt hours in 2026.",
    )
    assert missing_value["support_status"] == "excerpt_not_found"
    assert missing_value["evidence_excerpt"] is None

    unsupported = storage.assess_research_claim_evidence(
        "evidence-check", "capacity",
        "The measured capacity reached 42 megawatt hours.",
    )
    assert unsupported["support_status"] == "excerpt_not_found"
