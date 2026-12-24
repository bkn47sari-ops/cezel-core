from app.research_access import assess_source_url


def test_source_policy_requires_allowlisted_https_host():
    allowed = {"research.example.org"}
    accepted = assess_source_url("https://research.example.org/paper", allowed)
    assert accepted["allowed_by_policy"] is True
    assert accepted["network_request_made"] is False

    rejected = assess_source_url("https://other.example.org/paper", allowed)
    assert rejected["allowed_by_policy"] is False
    assert rejected["reason"] == "host_not_allowlisted"


def test_source_policy_blocks_local_ip_and_non_https():
    assert assess_source_url("http://research.example.org", {"research.example.org"})["reason"] == "https_required"
    assert assess_source_url("https://127.0.0.1/admin", {"127.0.0.1"})["reason"] == "ip_literal_blocked"
    assert assess_source_url("https://localhost", {"localhost"})["reason"] == "local_hostname_blocked"
    assert assess_source_url("https://user:pass@research.example.org", {"research.example.org"})["reason"] == "invalid_host_or_userinfo"
