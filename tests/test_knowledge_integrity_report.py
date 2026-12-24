import hashlib
import json
import uuid

from app.knowledge_integrity_report import build_integrity_report


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_integrity_report_is_portable_and_self_fingerprinted():
    claim = "claim-1"
    result = {"summary": "Review", "factual_accuracy_verified": False}
    result_fingerprint = hashlib.sha256(
        json.dumps(result, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    snapshot = {
        "snapshot_id": str(uuid.uuid5(
            uuid.NAMESPACE_URL, f"cezel-review-snapshot:{claim}:source-1"
        )),
        "node_id": claim,
        "source_fingerprint": "source-1",
        "result_fingerprint": result_fingerprint,
        "integrity_version": 1,
        "created_at": "2026-01-01T00:00:00",
        "result": result,
    }
    report = build_integrity_report([snapshot])
    assert report["integrity_verified"] is True
    assert report["records"][0]["result"] == result
    assert report["records"][0]["content_intact"] is True

    fingerprint = report.pop("report_fingerprint")
    assert hashlib.sha256(canonical(report).encode("utf-8")).hexdigest() == fingerprint
    report["report_fingerprint"] = fingerprint

    record = report["records"][0]
    chain_payload = {
        "snapshot_id": record["snapshot_id"],
        "node_id": record["node_id"],
        "source_fingerprint": record["source_fingerprint"],
        "result_fingerprint": record["computed_result_fingerprint"],
        "previous_chain_hash": record["previous_chain_hash"],
    }
    chain_canonical = json.dumps(chain_payload, ensure_ascii=False, sort_keys=True)
    assert hashlib.sha256(chain_canonical.encode("utf-8")).hexdigest() == record["chain_hash"]
    assert report["chain_root"] == record["chain_hash"]
    assert report["factual_accuracy_verified"] is False


def test_integrity_report_checkpoint_and_tampering():
    claim = "claim-2"
    result = {"value": "original"}
    fingerprint = hashlib.sha256(
        json.dumps(result, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    snapshot = {
        "snapshot_id": str(uuid.uuid5(
            uuid.NAMESPACE_URL, f"cezel-review-snapshot:{claim}:source-2"
        )),
        "node_id": claim,
        "source_fingerprint": "source-2",
        "result_fingerprint": fingerprint,
        "integrity_version": 1,
        "created_at": "2026-01-02T00:00:00",
        "result": result,
    }
    original = build_integrity_report([snapshot])
    verified = build_integrity_report([snapshot], original["chain_root"])
    assert verified["checkpoint_matches"] is True

    changed = {**snapshot, "result": {"value": "tampered"}}
    tampered = build_integrity_report([changed], original["chain_root"])
    assert tampered["integrity_verified"] is False
    assert tampered["checkpoint_matches"] is False
