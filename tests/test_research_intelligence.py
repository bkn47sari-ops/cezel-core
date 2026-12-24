from app.research_intelligence import analyze_source_independence


def test_same_host_pages_are_not_counted_as_distinct_sources():
    result = analyze_source_independence([
        {"url": "https://news.example.org/a", "value": 42},
        {"url": "https://news.example.org/b", "value": 42},
    ])
    assert result["source_count"] == 2
    assert result["distinct_host_count"] == 1
    assert result["status"] == "single_host_only"


def test_distinct_hosts_are_reported_without_claiming_independence():
    result = analyze_source_independence([
        {"url": "https://alpha.example/a", "value": 42},
        {"url": "https://beta.example/b", "value": 42},
    ])
    assert result["distinct_host_count"] == 2
    assert result["status"] == "multiple_distinct_hosts"
    assert result["organizational_independence_verified"] is False


def test_conflicting_values_do_not_get_misrepresented_as_corroboration():
    result = analyze_source_independence([
        {"url": "https://alpha.example/a", "value": 42},
        {"url": "https://beta.example/b", "value": 39},
    ])
    assert result["max_distinct_hosts_supporting_one_value"] == 1
    assert result["status"] == "single_host_only"



def test_structured_claim_values_use_stable_comparison():
    result = analyze_source_independence([
        {"url": "https://alpha.example/a", "value": {"x": 1, "y": 2}},
        {"url": "https://beta.example/b", "value": {"y": 2, "x": 1}},
    ])
    assert result["max_distinct_hosts_supporting_one_value"] == 2
    assert result["status"] == "multiple_distinct_hosts"

from app.research_intelligence import assess_evidence_metadata, assess_claim_evidence_quality


def test_metadata_score_rewards_traceability_without_claiming_truth():
    result = assess_evidence_metadata({
        "url": "https://example.org/report", "title": "Annual report",
        "publisher": "Example publisher", "published_at": "2026-12-20",
        "content_sha256": "a" * 64, "support_status": "textual_value_match",
        "evidence_excerpt": "Revenue was 10.",
    })
    assert result["score"] == 100
    assert result["label"] == "complete"
    assert result["factual_accuracy_verified"] is False
    assert result["source_credibility_verified"] is False


def test_missing_or_invalid_metadata_receives_no_points_for_failed_checks():
    result = assess_evidence_metadata({
        "url": "http://127.0.0.1/private", "title": "", "publisher": None,
        "published_at": "yesterday", "content_sha256": "not-a-hash",
        "support_status": "excerpt_found_value_not_found", "evidence_excerpt": "",
    })
    assert result["score"] == 0
    assert result["label"] == "sparse"


def test_quality_summary_handles_empty_evidence():
    result = assess_claim_evidence_quality([])
    assert result["entry_count"] == 0
    assert result["average_score"] is None


def test_quality_summary_reports_each_evidence_item():
    result = assess_claim_evidence_quality([{"evidence_id": "ev-1", "url": "https://example.org"}])
    assert result["entry_count"] == 1
    assert result["entries"][0]["evidence_id"] == "ev-1"
    assert result["entries"][0]["factual_accuracy_verified"] is False


from app.research_intelligence import analyze_claim_contradictions


def test_claim_analysis_groups_matching_values_by_host_and_text_support():
    result = analyze_claim_contradictions([
        {"url": "https://alpha.example/a", "value": 10, "support_status": "textual_value_match"},
        {"url": "https://beta.example/b", "value": 10, "support_status": "excerpt_found_value_not_found"},
    ])
    assert result["status"] == "single_submitted_value"
    assert result["value_groups"][0]["evidence_count"] == 2
    assert result["value_groups"][0]["distinct_host_count"] == 2
    assert result["value_groups"][0]["support_signals"]["textual_value_matches"] == 1
    assert result["winner"] is None
    assert result["verified"] is False


def test_claim_analysis_reports_conflicting_values_without_selecting_winner():
    result = analyze_claim_contradictions([
        {"url": "https://alpha.example/a", "value": 10, "support_status": "textual_value_match"},
        {"url": "https://beta.example/b", "value": 12, "support_status": "textual_value_match"},
    ])
    assert result["status"] == "conflicting_submitted_values"
    assert result["value_group_count"] == 2
    assert result["winner"] is None
    assert result["semantic_analysis_performed"] is False


def test_multiple_pages_on_same_host_count_as_one_host():
    result = analyze_claim_contradictions([
        {"url": "https://alpha.example/a", "value": "yes"},
        {"url": "https://alpha.example/b", "value": "yes"},
    ])
    assert result["value_groups"][0]["distinct_host_count"] == 1


def test_claim_analysis_handles_empty_evidence():
    result = analyze_claim_contradictions([])
    assert result["status"] == "no_evidence"
    assert result["value_group_count"] == 0
