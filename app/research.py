"""Deterministic evidence organization for submitted research sources.

This module never fetches URLs or verifies that a source's claims are true.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any
from urllib.parse import urlsplit


def _publisher_key(value: str) -> str:
    return " ".join(value.casefold().split())


def _valid_reference_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and len(value) <= 2048
        )
    except ValueError:
        return False


def analyze_research(objective: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
    analyzed = []
    claims: dict[str, list[dict[str, Any]]] = defaultdict(list)
    gaps = []
    for index, source in enumerate(sources):
        url = source["url"]
        publisher = source.get("publisher", "").strip()
        title = source.get("title", "").strip()
        published_at = source.get("published_at")
        excerpt = source.get("excerpt", "")
        checks = {
            "reference_url_valid": _valid_reference_url(url),
            "title_present": bool(title),
            "publisher_present": bool(publisher),
            "publication_date_present": bool(published_at),
            "excerpt_present": bool(excerpt.strip()),
        }
        score = sum(checks.values())
        item = {
            "source_index": index,
            "title": title or None,
            "publisher": publisher or None,
            "url": url,
            "metadata_score": score,
            "metadata_score_maximum": 5,
            "checks": checks,
            "claim_status": "submitted_not_verified",
        }
        analyzed.append(item)
        if score < 5:
            gaps.append({"source_index": index, "missing_or_invalid": [
                key for key, passed in checks.items() if not passed
            ]})
        for raw_key, value in source.get("claims", {}).items():
            key = " ".join(str(raw_key).casefold().split())
            if key:
                claims[key].append({
                    "source_index": index,
                    "publisher": publisher or None,
                    "publisher_key": _publisher_key(publisher) if publisher else None,
                    "value": value,
                })

    corroboration = []
    conflicts = []
    for key, entries in sorted(claims.items()):
        distinct_publishers = {e["publisher_key"] for e in entries if e["publisher_key"]}
        values = {repr(e["value"]) for e in entries}
        corroboration.append({
            "claim_key": key,
            "submitted_source_count": len(entries),
            "distinct_publisher_count": len(distinct_publishers),
            "independent_publisher_corroboration": len(distinct_publishers) >= 2,
        })
        if len(values) > 1:
            conflicts.append({
                "claim_key": key,
                "entries": [{k: v for k, v in e.items() if k != "publisher_key"} for e in entries],
                "status": "conflicting_submitted_values",
            })

    return {
        "objective": objective,
        "status": "evidence_map_created",
        "source_count": len(analyzed),
        "sources": analyzed,
        "corroboration": corroboration,
        "conflicts": conflicts,
        "evidence_gaps": gaps,
        "limitations": [
            "URLs are stored as references only; no network request was made.",
            "Metadata scores measure field completeness, not source credibility.",
            "Submitted excerpts and claims are not independently verified.",
            "Different publisher labels do not prove organizational independence.",
            "Conflict detection compares matching claim keys and submitted values only.",
            "This report is an evidence map, not a factual conclusion.",
        ],
    }
