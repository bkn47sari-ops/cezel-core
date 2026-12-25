"""Portable, independently verifiable exports for knowledge snapshot integrity."""

import hashlib
import json

from app.knowledge_integrity_chain import build_snapshot_integrity_chain


def _canonical_json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _snapshot_result_fingerprint(value: dict) -> str:
    # Match migration-20 snapshot fingerprints and the integrity-chain implementation.
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def build_integrity_report(
    snapshots: list[dict],
    expected_root: str | None = None,
) -> dict:
    ordered = sorted(
        snapshots,
        key=lambda item: (item.get("created_at") or "", item["snapshot_id"]),
    )
    chain = build_snapshot_integrity_chain(ordered, expected_root)
    records = []
    for snapshot, check in zip(ordered, chain["records"]):
        records.append({
            "snapshot_id": snapshot["snapshot_id"],
            "node_id": snapshot["node_id"],
            "source_fingerprint": snapshot["source_fingerprint"],
            "created_at": snapshot.get("created_at"),
            "integrity_baseline": check["integrity_baseline"],
            "stored_result_fingerprint": snapshot.get("result_fingerprint") or "",
            "computed_result_fingerprint": _snapshot_result_fingerprint(snapshot["result"]),
            "content_intact": check["content_intact"],
            "snapshot_identity_intact": check["snapshot_identity_intact"],
            "integrity_verified": check["integrity_verified"],
            "result": snapshot["result"],
            "previous_chain_hash": check["previous_chain_hash"],
            "chain_hash": check["chain_hash"],
        })
    report = {
        "report_schema": "cezel.knowledge_review_integrity_report.v1",
        "hash_algorithm": "sha256",
        "canonical_json": "UTF-8 JSON, sorted keys, no insignificant whitespace, ensure_ascii=false",
        "result_fingerprint_json": "UTF-8 JSON, sorted keys, ensure_ascii=false, Python json.dumps default separators",
        "chain_canonical_json": "UTF-8 JSON, sorted keys, ensure_ascii=false, Python json.dumps default separators",
        "chain_payload_fields": [
            "snapshot_id", "node_id", "source_fingerprint",
            "computed_result_fingerprint", "previous_chain_hash",
        ],
        "records": records,
        "count": len(records),
        "chain_root": chain["chain_root"],
        "chain_status": chain["chain_status"],
        "integrity_verified": chain["integrity_verified"],
        "expected_root_provided": chain["expected_root_provided"],
        "checkpoint_matches": chain["checkpoint_matches"],
        "checkpoint_status": chain["checkpoint_status"],
        "scope": chain["scope"],
        "factual_accuracy_verified": False,
        "report_integrity": "SHA-256 of this report with report_fingerprint omitted",
        "verification_note": (
            "Recompute each result fingerprint from result using sorted-key JSON with Python json.dumps "
            "default separators; verify snapshot identity using UUIDv5 URL namespace and "
            "'cezel-review-snapshot:{node_id}:{source_fingerprint}'; recompute each chain hash using "
            "sorted-key JSON with Python json.dumps default separators and map "
            "computed_result_fingerprint to chain payload key result_fingerprint; then recompute "
            "report_fingerprint using compact sorted-key JSON excluding that field."
        ),
        "limitations": [
            "The report is not digitally signed.",
            "An external checkpoint is needed to detect replacement of the entire report.",
            "Hash integrity does not establish factual accuracy or source credibility.",
            "Only the requested recent snapshot window is included.",
        ],
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical_json(report).encode("utf-8")
    ).hexdigest()
    return report
