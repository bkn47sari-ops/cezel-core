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
