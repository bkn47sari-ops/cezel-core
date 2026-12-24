from __future__ import annotations

from collections import defaultdict
import json
from urllib.parse import urlsplit


def analyze_source_independence(entries: list[dict[str, object]]) -> dict[str, object]:
    """Count distinct exact hostnames without claiming organizational independence."""
    hosts_by_value: dict[str, set[str]] = defaultdict(set)
    host_counts: dict[str, int] = defaultdict(int)
    for entry in entries:
        url = str(entry.get("url") or "")
        try:
            host = (urlsplit(url).hostname or "").casefold().rstrip(".")
        except ValueError:
            host = ""
        if not host:
            continue
        value_key = json.dumps(entry.get("value"), sort_keys=True, ensure_ascii=False, default=str)
        hosts_by_value[value_key].add(host)
        host_counts[host] += 1

    distinct_hosts = sorted(host_counts)
    max_hosts_for_value = max(
        (len(hosts) for hosts in hosts_by_value.values()),
        default=0,
    )
    if not entries:
        status = "no_sources"
    elif max_hosts_for_value >= 2:
        status = "multiple_distinct_hosts"
    else:
        status = "single_host_only"

    return {
        "source_count": len(entries),
        "distinct_host_count": len(distinct_hosts),
        "distinct_hosts": distinct_hosts,
        "repeated_host_count": sum(1 for count in host_counts.values() if count > 1),
        "max_distinct_hosts_supporting_one_value": max_hosts_for_value,
        "status": status,
        "organizational_independence_verified": False,
    }
