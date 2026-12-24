"""Fail-closed URL policy for future research retrieval.

This module evaluates URL syntax and an explicit hostname allowlist only.
It performs no DNS lookup and makes no network request.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def assess_source_url(url: str, allowed_hosts: set[str]) -> dict[str, object]:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".").casefold()
        port = parsed.port
    except ValueError:
        host = ""
        port = -1
        parsed = None

    reason = "allowed_by_host_policy"
    allowed = True
    if parsed is None or parsed.scheme.casefold() != "https":
        allowed, reason = False, "https_required"
    elif not host or parsed.username is not None or parsed.password is not None:
        allowed, reason = False, "invalid_host_or_userinfo"
    elif port not in (None, 443):
        allowed, reason = False, "nonstandard_port_blocked"
    elif host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        allowed, reason = False, "local_hostname_blocked"
    else:
        try:
            ipaddress.ip_address(host)
            allowed, reason = False, "ip_literal_blocked"
        except ValueError:
            normalized = {item.strip().rstrip(".").casefold() for item in allowed_hosts if item.strip()}
            if host not in normalized:
                allowed, reason = False, "host_not_allowlisted"

    return {
        "url": url,
        "allowed_by_policy": allowed,
        "reason": reason,
        "network_request_made": False,
        "limitations": [
            "This is a hostname policy check, not a DNS or destination-IP security check.",
            "No URL was fetched and no source content was verified.",
            "A future fetcher must re-check DNS results, block private and reserved IP ranges, pin the vetted destination, and disable redirects.",
        ],
    }
