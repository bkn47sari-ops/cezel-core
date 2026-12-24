from app.research_dns import check_public_dns


def _resolver_for(addresses):
    return lambda host, port, type: [
        (2, type, 6, "", (address, port)) for address in addresses
    ]


def test_dns_preflight_accepts_only_public_addresses_for_allowlisted_host():
    result = check_public_dns(
        "https://research.example.org/paper",
        {"research.example.org"},
        resolver=_resolver_for(["8.8.8.8", "1.1.1.1"]),
    )
    assert result["allowed_by_policy"] is True
    assert result["resolved_address_count"] == 2
    assert result["network_request_made"] is False


def test_dns_preflight_rejects_private_or_mixed_dns_answers():
    for addresses in (["127.0.0.1"], ["8.8.8.8", "10.0.0.2"]):
        result = check_public_dns(
            "https://research.example.org/paper",
            {"research.example.org"},
            resolver=_resolver_for(addresses),
        )
        assert result["allowed_by_policy"] is False
        assert result["reason"] == "dns_resolved_to_non_public_address"


def test_dns_preflight_does_not_resolve_unapproved_hosts():
    def forbidden_resolver(*args, **kwargs):
        raise AssertionError("DNS must not run for a host outside the allowlist")

    result = check_public_dns(
        "https://unlisted.example.org/paper",
        {"research.example.org"},
        resolver=forbidden_resolver,
    )
    assert result["reason"] == "host_not_allowlisted"
    assert result["dns_checked"] is False


def test_dns_preflight_reports_resolution_failure():
    def failed_resolver(*args, **kwargs):
        raise OSError("temporary DNS failure")

    result = check_public_dns(
        "https://research.example.org/paper",
        {"research.example.org"},
        resolver=failed_resolver,
    )
    assert result["reason"] == "dns_resolution_failed"
