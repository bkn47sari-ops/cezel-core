from app.self_evaluation import evaluate_core_result


def test_ai1_complete_result_gets_structural_score_only():
    report = evaluate_core_result("AI-1", {
        "summary": "Reviewed",
        "assumptions": ["SI units"],
        "reasoning_steps": ["Convert", "Calculate"],
        "claims": {"answer": 42},
        "open_questions": ["Confirm tolerance"],
    })
    assert report["score"] == 100
    assert report["rating"] == "meets_structural_checks"
    assert any("does not measure intelligence" in item for item in report["limitations"])


def test_ai2_incomplete_result_gets_actionable_suggestions():
    report = evaluate_core_result("AI-2", {
        "summary": "Build service",
        "design": "Layered",
        "implementation_steps": ["Create endpoint"],
        "tests": [],
        "risks": ["Timeout"],
    })
    assert report["score"] < 100
    assert report["rating"] == "needs_improvement"
    assert report["suggestions"]


def test_ai3_uses_its_own_uncertainty_and_evidence_contract():
    report = evaluate_core_result("AI-3", {
        "summary": "Research",
        "evidence": ["Official report"],
        "alternatives": ["A", "B"],
        "claims": {"trend": "increasing"},
        "uncertainties": ["Sample size"],
    })
    assert report["score"] == 100
    assert all(item["passed"] for item in report["dimensions"])
