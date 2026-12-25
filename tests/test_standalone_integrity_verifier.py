import copy
import hashlib
import json
import uuid

from app.knowledge_integrity_report import build_integrity_report
from tools.verify_knowledge_integrity_report import verify_report


def make_report():
    node_id = "claim-verifier-test"
    result = {"summary": "Independent review", "factual_accuracy_verified": False}
    result_fingerprint = hashlib.sha256(
        json.dumps(result, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    snapshot = {
        "snapshot_id": str(uuid.uuid5(
            uuid.NAMESPACE_URL, f"cezel-review-snapshot:{node_id}:source-verifier"
        )),
        "node_id": node_id,
        "source_fingerprint": "source-verifier",
        "result_fingerprint": result_fingerprint,
        "integrity_version": 1,
        "created_at": "2026-12-25T00:00:00",
        "result": result,
    }
    return build_integrity_report([snapshot])


def test_standalone_verifier_accepts_valid_report_and_checkpoint():
    report = make_report()
    result = verify_report(report, report["chain_root"])
    assert result["valid"] is True
    assert result["external_checkpoint_matches"] is True
    assert result["factual_accuracy_verified"] is False


def test_standalone_verifier_rejects_tampered_result_and_resealed_report():
    report = copy.deepcopy(make_report())
    report["records"][0]["result"]["summary"] = "Tampered"
    unsigned = dict(report)
    unsigned.pop("report_fingerprint")
    report["report_fingerprint"] = hashlib.sha256(
        json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    result = verify_report(report)
    assert result["valid"] is False
    assert any("result fingerprint" in error for error in result["errors"])
    assert any("chain hash" in error for error in result["errors"])
