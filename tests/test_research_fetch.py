import pytest

from app.research_fetch import ResearchFetchError, fetch_html


def fake_request(status=200, headers=None, body=b"<p>Evidence</p>"):
    calls = []

    def request(host, address, path, timeout, max_bytes):
        calls.append((host, address, path, timeout, max_bytes))
        return status, headers or {"content-type": "text/html; charset=utf-8"}, body

    return request, calls


def test_fetch_uses_vetted_ip_and_preserves_hostname_context():
    requester, calls = fake_request()
    result = fetch_html(
        "https://research.example.org/report?q=1",
        {"research.example.org"},
        resolver=lambda host: ["8.8.8.8"],
        requester=requester,
    )
    assert calls == [("research.example.org", "8.8.8.8", "/report?q=1", 5, 1_000_000)]
    assert result["address_pinned_for_connection"] is True
    assert result["tls_hostname_verified"] is True
    assert result["redirects_followed"] == 0
    assert result["html_content"] == "<p>Evidence</p>"


def test_fetch_rejects_private_dns_answers_before_connecting():
    requester, calls = fake_request()
    with pytest.raises(ResearchFetchError, match="non_public"):
        fetch_html(
            "https://research.example.org/",
            {"research.example.org"},
            resolver=lambda host: ["8.8.8.8", "10.0.0.4"],
            requester=requester,
        )
    assert calls == []


def test_fetch_rejects_redirects_and_never_follows_them():
    requester, calls = fake_request(status=302, headers={"location": "https://other.example.org/"})
    with pytest.raises(ResearchFetchError, match="redirect_blocked"):
        fetch_html(
            "https://research.example.org/",
            {"research.example.org"},
            resolver=lambda host: ["8.8.8.8"],
            requester=requester,
        )
    assert len(calls) == 1


def test_fetch_rejects_non_html_and_oversized_body():
    requester, _ = fake_request(headers={"content-type": "application/octet-stream"})
    with pytest.raises(ResearchFetchError, match="unsupported_content_type"):
        fetch_html(
            "https://research.example.org/",
            {"research.example.org"},
            resolver=lambda host: ["8.8.8.8"],
            requester=requester,
        )

    requester, _ = fake_request(body=b"x" * 11)
    with pytest.raises(ResearchFetchError, match="response_too_large"):
        fetch_html(
            "https://research.example.org/",
            {"research.example.org"},
            resolver=lambda host: ["8.8.8.8"],
            requester=requester,
            max_bytes=10,
        )


def test_fetch_rejects_unlisted_host_before_dns_or_request():
    def forbidden(*args, **kwargs):
        raise AssertionError("must not run")

    with pytest.raises(ResearchFetchError, match="host_not_allowlisted"):
        fetch_html(
            "https://unlisted.example.org/",
            {"research.example.org"},
            resolver=forbidden,
            requester=forbidden,
        )
