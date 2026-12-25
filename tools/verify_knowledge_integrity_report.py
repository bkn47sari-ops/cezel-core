"""Standalone verifier for CEZEL portable knowledge integrity reports.

Usage:
  python tools/verify_knowledge_integrity_report.py report.json
  python tools/verify_knowledge_integrity_report.py report.json --expected-root <sha256>
"""
import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path


def _json_default(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _json_compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_report(report, expected_root=None):
    errors = []
    if not isinstance(report, dict) or report.get("report_schema") != "cezel.knowledge_review_integrity_report.v1":
        return {"valid": False, "errors": ["unsupported or invalid report schema"]}

    records = report.get("records")
    if not isinstance(records, list):
        return {"valid": False, "errors": ["records must be a list"]}

    if report.get("count") != len(records):
        errors.append("record count mismatch")

    previous_hash = "0" * 64
    for index, record in enumerate(records):
        prefix = f"records[{index}]"
        try:
            computed_result = _sha256(_json_default(record["result"]))
            if computed_result != record.get("computed_result_fingerprint"):
                errors.append(f"{prefix}: computed result fingerprint mismatch")
            if computed_result != record.get("stored_result_fingerprint"):
                errors.append(f"{prefix}: stored result fingerprint mismatch")

            expected_id = str(uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"cezel-review-snapshot:{record['node_id']}:{record['source_fingerprint']}",
            ))
            identity_ok = expected_id == record.get("snapshot_id")
            content_ok = (
                computed_result == record.get("computed_result_fingerprint")
                and computed_result == record.get("stored_result_fingerprint")
            )
            if not identity_ok:
                errors.append(f"{prefix}: snapshot UUIDv5 identity mismatch")
            if record.get("snapshot_identity_intact") is not identity_ok:
                errors.append(f"{prefix}: snapshot identity flag mismatch")
            if record.get("content_intact") is not content_ok:
                errors.append(f"{prefix}: content integrity flag mismatch")
            if record.get("integrity_verified") is not (identity_ok and content_ok):
                errors.append(f"{prefix}: integrity flag mismatch")

            if record.get("previous_chain_hash") != previous_hash:
                errors.append(f"{prefix}: previous chain link mismatch")
            chain_payload = {
                "snapshot_id": record["snapshot_id"],
                "node_id": record["node_id"],
                "source_fingerprint": record["source_fingerprint"],
                "result_fingerprint": computed_result,
                "previous_chain_hash": previous_hash,
            }
            chain_hash = _sha256(_json_default(chain_payload))
            if chain_hash != record.get("chain_hash"):
                errors.append(f"{prefix}: chain hash mismatch")
            previous_hash = chain_hash
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"{prefix}: malformed record ({exc})")
            break

    if report.get("chain_root") != previous_hash:
        errors.append("chain root mismatch")

    all_records_intact = all(
        isinstance(record, dict) and record.get("integrity_verified") is True
        for record in records
    )
    expected_status = "intact" if all_records_intact else "modified"
    if report.get("chain_status") != expected_status:
        errors.append("chain status does not match record checks")
    if report.get("integrity_verified") is not all_records_intact:
        errors.append("report integrity flag mismatch")

    unsigned = dict(report)
    claimed_report_fingerprint = unsigned.pop("report_fingerprint", None)
    actual_report_fingerprint = _sha256(_json_compact(unsigned))
    if actual_report_fingerprint != claimed_report_fingerprint:
        errors.append("report fingerprint mismatch")

    checkpoint_matches = None
    if expected_root is not None:
        checkpoint_matches = expected_root == previous_hash
        if not checkpoint_matches:
            errors.append("external checkpoint root mismatch")

    return {
        "valid": not errors,
        "errors": errors,
        "record_count": len(records),
        "chain_root": previous_hash,
        "report_fingerprint_valid": actual_report_fingerprint == claimed_report_fingerprint,
        "external_checkpoint_checked": expected_root is not None,
        "external_checkpoint_matches": checkpoint_matches,
        "factual_accuracy_verified": False,
    }


def main():
    parser = argparse.ArgumentParser(description="Verify a CEZEL portable integrity report.")
    parser.add_argument("report", type=Path, help="Path to exported JSON report")
    parser.add_argument("--expected-root", help="Previously saved external SHA-256 chain root")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"valid": False, "errors": [str(exc)]}, ensure_ascii=False))
        return 2

    result = verify_report(report, args.expected_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
