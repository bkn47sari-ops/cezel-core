"""SSRF-resistant, bounded HTTPS retrieval for allowlisted research sources.

The socket connects to a vetted IP literal while TLS SNI and certificate
verification remain bound to the original hostname. Redirects are never
followed. Only small HTML responses are accepted.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit

from app.research_access import assess_source_url

MAX_RESPONSE_BYTES = 1_000_000
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 5
TOTAL_READ_TIMEOUT_SECONDS = 15


class ResearchFetchError(ValueError):
    pass


def _resolve_public_addresses(host: str) -> list[str]:
    try:
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ResearchFetchError("dns_resolution_failed") from exc

    addresses = sorted({record[4][0] for record in records})
    if not addresses:
        raise ResearchFetchError("dns_resolution_failed")

    for address in addresses:
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError as exc:
            raise ResearchFetchError("invalid_dns_address") from exc
        if not parsed.is_global:
            raise ResearchFetchError("dns_resolved_to_non_public_address")
    return addresses


def _request_pinned(
    host: str,
    address: str,
    path: str,
    timeout: int,
    max_bytes: int,
) -> tuple[int, dict[str, str], bytes]:
    raw_socket = socket.create_connection((address, 443), timeout=timeout)
    try:
        raw_socket.settimeout(READ_TIMEOUT_SECONDS)
        tls_socket = ssl.create_default_context().wrap_socket(
            raw_socket,
            server_hostname=host,
        )
    except Exception:
        raw_socket.close()
        raise

    connection = http.client.HTTPSConnection(host, timeout=timeout)
    connection.sock = tls_socket
    try:
        connection.request(
            "GET",
            path,
            headers={
                "Host": host,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Encoding": "identity",
                "User-Agent": "CEZEL-ResearchBot/1.0",
                "Connection": "close",
            },
        )
        response = connection.getresponse()
        headers = {key.casefold(): value for key, value in response.getheaders()}
        content_length = headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    raise ResearchFetchError("response_too_large")
            except ValueError as exc:
                if str(exc) == "response_too_large":
                    raise
                raise ResearchFetchError("invalid_content_length") from exc
        content_encoding = headers.get("content-encoding", "identity").casefold()
        if content_encoding not in {"", "identity"}:
            raise ResearchFetchError("compressed_response_blocked")

        deadline = time.monotonic() + TOTAL_READ_TIMEOUT_SECONDS
        chunks: list[bytes] = []
        total = 0
        while total <= max_bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ResearchFetchError("response_read_timeout")
            connection.sock.settimeout(min(READ_TIMEOUT_SECONDS, remaining))
            chunk = response.read(min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > max_bytes:
            raise ResearchFetchError("response_too_large")
        body = b"".join(chunks)
        return response.status, headers, body
    finally:
        connection.close()


def fetch_html(
    url: str,
    allowed_hosts: set[str],
    resolver=_resolve_public_addresses,
    requester=_request_pinned,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> dict[str, object]:
    policy = assess_source_url(url, allowed_hosts)
    if not policy["allowed_by_policy"]:
        raise ResearchFetchError(policy["reason"])

    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".").casefold()
    addresses = resolver(host)
    if not addresses:
        raise ResearchFetchError("dns_resolution_failed")

    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise ResearchFetchError("invalid_dns_address") from exc
        if not ip.is_global:
            raise ResearchFetchError("dns_resolved_to_non_public_address")

    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query

    last_error: Exception | None = None
    for address in addresses:
        try:
            status, headers, body = requester(
                host, address, path, CONNECT_TIMEOUT_SECONDS, max_bytes
            )
        except ResearchFetchError:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError) as exc:
            last_error = exc
            continue

        if 300 <= status < 400:
            raise ResearchFetchError("redirect_blocked")
        if status != 200:
            raise ResearchFetchError("upstream_http_error")
        content_type = headers.get("content-type", "").split(";", 1)[0].strip().casefold()
        if content_type not in {"text/html", "application/xhtml+xml"}:
            raise ResearchFetchError("unsupported_content_type")
        if len(body) > max_bytes:
            raise ResearchFetchError("response_too_large")

        charset = "utf-8"
        content_type_header = headers.get("content-type", "")
        for part in content_type_header.split(";")[1:]:
            key, separator, value = part.partition("=")
            if separator and key.strip().casefold() == "charset":
                candidate = value.strip().strip('"').strip("'")
                if candidate:
                    charset = candidate
        try:
            html = body.decode(charset, errors="replace")
        except LookupError:
            html = body.decode("utf-8", errors="replace")

        return {
            "url": url,
            "resolved_address": address,
            "status_code": status,
            "content_type": content_type,
            "downloaded_bytes": len(body),
            "html_content": html,
            "redirects_followed": 0,
            "network_request_made": True,
            "tls_hostname_verified": True,
            "address_pinned_for_connection": True,
        }

    raise ResearchFetchError("upstream_connection_failed") from last_error
