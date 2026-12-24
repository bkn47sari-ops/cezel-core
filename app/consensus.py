"""Deterministic voting over explicit core ballots; no semantic inference."""

from collections import Counter
from typing import Any


def evaluate_ballots(ballots: list[dict[str, Any]]) -> dict[str, Any]:
    if len(ballots) < 2:
        raise ValueError("At least two distinct core ballots are required")
    cores = [str(item["core"]) for item in ballots]
    if len(set(cores)) != len(cores):
        raise ValueError("Only one ballot per core is allowed")
    normalized = [str(item["decision"]).strip().casefold() for item in ballots]
    if any(not value for value in normalized):
        raise ValueError("Decision values cannot be empty")
    counts = Counter(normalized)
    winner, votes = counts.most_common(1)[0]
    has_majority = votes > len(ballots) / 2
    return {
        "status": "consensus" if has_majority else "no_consensus",
        "decision": next(str(item["decision"]).strip() for item, value in zip(ballots, normalized) if value == winner) if has_majority else None,
        "votes_for_decision": votes if has_majority else 0,
        "ballot_count": len(ballots),
        "participating_cores": sorted(cores),
        "vote_distribution": dict(sorted(counts.items())),
        "semantic_agreement_assessed": False,
        "verified": False,
        "limitations": [
            "Only exact case-insensitive decision strings are compared; semantic equivalence is not assessed.",
            "A majority reflects submitted core ballots, not factual correctness or safety approval.",
            "At least two distinct cores must participate; abstentions and weighted voting are not implemented.",
        ],
    }
