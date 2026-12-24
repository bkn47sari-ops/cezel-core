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

import re
from datetime import date, datetime

_HASH_RE = re.compile(r"^[a-fA-F0-9]{64}$")


def assess_evidence_metadata(entry: dict) -> dict:
    """Score metadata traceability only; this is not a source credibility score."""
    try:
        parsed = urlsplit(str(entry.get("url") or ""))
        valid_https = parsed.scheme.casefold() == "https" and bool(parsed.hostname)
    except ValueError:
        valid_https = False
    checks = {
        "https_url": (valid_https, 20),
        "title_present": (bool(str(entry.get("title") or "").strip()), 20),
        "publisher_present": (bool(str(entry.get("publisher") or "").strip()), 15),
        "publication_date_parseable": (_parse_date(entry.get("published_at")), 15),
        "sha256_fingerprint_valid": (bool(_HASH_RE.fullmatch(str(entry.get("content_sha256") or ""))), 15),
        "claim_excerpt_matched": (entry.get("support_status") == "textual_value_match" and bool(str(entry.get("evidence_excerpt") or "").strip()), 15),
    }
    score = sum(weight for passed, weight in checks.values() if passed)
    return {
        "score": score,
        "label": "complete" if score >= 85 else "partial" if score >= 50 else "sparse",
        "checks": {name: {"passed": passed, "points": weight} for name, (passed, weight) in checks.items()},
        "meaning": "metadata_and_traceability_only",
        "factual_accuracy_verified": False,
        "source_credibility_verified": False,
    }


def _parse_date(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    candidate = value.strip()
    try:
        date.fromisoformat(candidate)
        return True
    except ValueError:
        try:
            datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False


def assess_claim_evidence_quality(entries: list[dict]) -> dict:
    assessments = [
        {"evidence_id": entry.get("evidence_id"), **assess_evidence_metadata(entry)}
        for entry in entries
    ]
    scores = [item["score"] for item in assessments]
    return {
        "entry_count": len(assessments),
        "average_score": round(sum(scores) / len(scores), 1) if scores else None,
        "entries": assessments,
        "meaning": "metadata_and_traceability_only",
        "limitations": [
            "A high score does not mean the source is reliable or the claim is true.",
            "Publisher labels and publication dates are caller-supplied metadata.",
            "A textual excerpt match does not establish semantic support or context.",
        ],
    }
