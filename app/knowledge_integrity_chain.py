"""Deterministic hash-chain checkpoints for knowledge review snapshots."""

import hashlib
import json
import secrets
import uuid


def build_snapshot_integrity_chain(snapshots: list[dict], expected_root: str | None = None) -> dict:
    ordered = sorted(
        snapshots,
        key=lambda item: (item.get("created_at") or "", item["snapshot_id"]),
    )
    previous_hash = "0" * 64
    records = []
    for item in ordered:
        serialized = json.dumps(item["result"], ensure_ascii=False, sort_keys=True)
        computed_fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        stored_fingerprint = item.get("result_fingerprint") or ""
        content_intact = secrets.compare_digest(computed_fingerprint, stored_fingerprint)
        expected_id = str(uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"cezel-review-snapshot:{item['node_id']}:{item['source_fingerprint']}",
        ))
        identity_intact = secrets.compare_digest(expected_id, item["snapshot_id"])
        chain_payload = {
            "snapshot_id": item["snapshot_id"],
            "node_id": item["node_id"],
            "source_fingerprint": item["source_fingerprint"],
            "result_fingerprint": computed_fingerprint,
            "previous_chain_hash": previous_hash,
        }
        canonical = json.dumps(chain_payload, ensure_ascii=False, sort_keys=True)
        chain_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        records.append({
            "snapshot_id": item["snapshot_id"],
            "created_at": item.get("created_at"),
            "content_intact": content_intact,
            "snapshot_identity_intact": identity_intact,
            "integrity_verified": content_intact and identity_intact,
            "integrity_baseline": "creation_time" if item.get("integrity_version", 0) >= 1 else "migration_time",
            "previous_chain_hash": previous_hash,
            "chain_hash": chain_hash,
        })
        previous_hash = chain_hash
    checkpoint_matches = (
        secrets.compare_digest(previous_hash, expected_root)
        if expected_root is not None else None
    )
    all_intact = all(record["integrity_verified"] for record in records)
    return {
        "records": records,
        "count": len(records),
        "chain_root": previous_hash,
        "chain_status": "intact" if all_intact else "modified",
        "integrity_verified": all_intact,
        "expected_root_provided": expected_root is not None,
        "checkpoint_matches": checkpoint_matches,
        "checkpoint_status": (
            "not_provided" if expected_root is None
            else "matches" if checkpoint_matches else "mismatch"
        ),
        "scope": "requested_recent_snapshot_window",
        "chain_algorithm": "sha256",
        "tamper_evidence_note": "Save chain_root outside this database to create an independent checkpoint.",
        "factual_accuracy_verified": False,
        "execution": "deterministic_snapshot_hash_chain",
    }
