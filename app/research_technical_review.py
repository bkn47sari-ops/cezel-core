"""Deterministic structural review for synthesized research reports."""

from typing import Any


REQUIRED_SYNTHESIS_FIELDS = (
    "agreements", "disagreements", "unsupported_conclusions",
    "missing_context", "caveats",
)


def review_report(report: dict[str, Any], expected_claim_key: str) -> dict[str, Any]:
    """Check report integrity and protocol invariants; never assess factual truth."""
    errors: list[str] = []
    if report.get("claim_key") != expected_claim_key:
        errors.append("claim_key_mismatch")
    if report.get("verified") is not False:
        errors.append("report_must_remain_unverified")

    evidence_count = report.get("evidence_count")
    if isinstance(evidence_count, bool) or not isinstance(evidence_count, int) or evidence_count < 1:
        errors.append("invalid_evidence_count")

    reviews = report.get("independent_reviews")
    if not isinstance(reviews, list) or not 1 <= len(reviews) <= 8:
        errors.append("invalid_independent_reviews")
        reviews = []
    if report.get("review_count") != len(reviews):
        errors.append("review_count_mismatch")

    for index, entry in enumerate(reviews):
        if not isinstance(entry, dict) or not isinstance(entry.get("review"), dict):
            errors.append(f"review_{index}_malformed")
            continue
        review = entry["review"]
        if review.get("verified") is not False:
            errors.append(f"review_{index}_must_remain_unverified")
        for field in ("agreements", "disagreements", "unsupported_conclusions", "missing_context", "caveats"):
            values = review.get(field, [])
            if not isinstance(values, list) or len(values) > 20 or any(not isinstance(value, str) for value in values):
                errors.append(f"review_{index}_{field}_invalid")

    synthesis = report.get("synthesis")
    if not isinstance(synthesis, dict):
        errors.append("synthesis_missing")
        synthesis = {}
    for field in REQUIRED_SYNTHESIS_FIELDS:
        values = synthesis.get(field)
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            errors.append(f"synthesis_{field}_invalid")

    independence = report.get("source_independence")
    if not isinstance(independence, dict) or independence.get("organizational_independence_verified") is not False:
        errors.append("source_independence_flag_invalid")
    contradiction = report.get("contradiction_analysis")
    if (not isinstance(contradiction, dict)
            or contradiction.get("verified") is not False
            or contradiction.get("winner") is not None
            or contradiction.get("semantic_analysis_performed") is not False):
        errors.append("contradiction_flags_invalid")
    quality = report.get("evidence_quality")
    if not isinstance(quality, dict) or quality.get("factual_accuracy_verified") is not False:
        errors.append("evidence_quality_flag_invalid")

    return {
        "status": "passed" if not errors else "rejected",
        "checks_passed": 10 - len(errors),
        "errors": errors,
        "factual_accuracy_assessed": False,
        "verified": False,
        "limitations": [
            "This engine checks structure, traceability flags, and protocol invariants only.",
            "It does not evaluate technical correctness, semantic reasoning, source credibility, or factual truth.",
            "A passed report is structurally acceptable, not approved or verified.",
        ],
    }
