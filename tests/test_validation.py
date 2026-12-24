import pytest

from app.validation import validate_core_result


def test_ai1_accepts_complete_structured_result():
    result = {
        "summary": "Calculation reviewed",
        "assumptions": ["Input values are in SI units"],
        "reasoning_steps": ["Convert units", "Apply formula"],
        "claims": {"result": 42},
        "open_questions": ["Confirm tolerance"],
    }
    report = validate_core_result("AI-1", result)
    assert report["valid"] is True
    assert report["status"] == "accepted"
    assert report["errors"] == []


def test_ai2_rejects_missing_fields_and_wrong_test_type():
    report = validate_core_result(
        "AI-2",
        {
            "summary": "Implementation plan",
            "design": "Layered service",
            "implementation_steps": ["Build API"],
            "tests": "not a list",
            "risks": ["Database outage"],
        },
    )
    assert report["valid"] is False
    assert any("tests" in error.lower() for error in report["errors"])


def test_ai3_requires_evidence_list_and_nonempty_uncertainties():
    report = validate_core_result(
        "AI-3",
        {
            "summary": "Research summary",
            "evidence": "not a list",
            "alternatives": ["Option A", "Option B"],
            "claims": {"market": "unknown"},
            "uncertainties": [],
        },
    )
    assert report["valid"] is False
    assert any("evidence" in error.lower() for error in report["errors"])
    assert any("uncertainties" in error.lower() for error in report["errors"])


def test_validator_rejects_non_json_values_and_oversized_payload():
    invalid = validate_core_result("AI-1", {"value": float("nan")})
    assert invalid["status"] == "rejected"
    assert invalid["valid"] is False

    oversized = validate_core_result("AI-1", {"payload": "x" * 70000})
    assert oversized["status"] == "rejected"
    assert "limit" in oversized["errors"][0]


def test_validator_rejects_unknown_core():
    with pytest.raises(ValueError):
        validate_core_result("AI-4", {})
