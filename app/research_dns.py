"""DNS preflight for allowlisted research hosts. Does not fetch HTTP content."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from app.research_access import assess_source_url


def check_public_dns(
    url: str,
    allowed_hosts: set[str],
    resolver=socket.getaddrinfo,
) -> dict[str, object]:
    policy = assess_source_url(url, allowed_hosts)
    if not policy["allowed_by_policy"]:
        return {
            "allowed_by_policy": False,
            "reason": policy["reason"],
            "dns_checked": False,
            "network_request_made": False,
        }

    host = urlsplit(url).hostname
    try:
        records = resolver(host, 443, type=socket.SOCK_STREAM)
        addresses = sorted({record[4][0] for record in records})
    except (OSError, ValueError):
        addresses = []

    if not addresses:
        return {
            "allowed_by_policy": False,
            "reason": "dns_resolution_failed",
            "dns_checked": True,
            "network_request_made": False,
        }

    parsed_addresses = []
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return {
                "allowed_by_policy": False,
                "reason": "invalid_dns_address",
                "dns_checked": True,
                "network_request_made": False,
            }
        if not ip.is_global:
            return {
                "allowed_by_policy": False,
                "reason": "dns_resolved_to_non_public_address",
                "dns_checked": True,
                "network_request_made": False,
            }
        parsed_addresses.append(str(ip))

    return {
        "allowed_by_policy": True,
        "reason": "allowlisted_host_resolves_only_to_public_addresses",
        "dns_checked": True,
        "resolved_address_count": len(parsed_addresses),
        "network_request_made": False,
        "limitations": [
            "DNS preflight does not fetch or verify source content.",
            "DNS answers can change after this check; a future fetcher must pin the vetted address for the connection and verify TLS against the hostname.",
            "Redirects must be disabled or every redirect target must repeat the full policy and DNS checks.",
        ],
    }
