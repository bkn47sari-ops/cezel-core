from app import intelligence


def test_parallel_blueprint_has_three_scoped_contracts():
    result = intelligence.build_blueprint(
        "parallel_review",
        "Assess a low-cost prototype design",
        ["Budget must remain zero"],
    )

    assert result["status"] == "blueprint_only"
    assert result["execution"] == "not_started"
    assert [stage["core"] for stage in result["stages"]] == ["AI-1", "AI-2", "AI-3"]
    assert all(stage["execution"] == "not_started" for stage in result["stages"])
    assert result["stages"][0]["input_contract"]["constraints"] == ["Budget must remain zero"]
    assert "private memory" in " ".join(result["stages"][0]["input_contract"]["must_not_assume"]).lower()


def test_sequential_blueprint_preserves_stage_dependencies():
    result = intelligence.build_blueprint(
        "sequential_review",
        "Review a software architecture",
    )

    assert result["stages"][0]["depends_on_stages"] == []
    assert result["stages"][1]["depends_on_stages"] == [0]
    assert result["stages"][2]["depends_on_stages"] == [1]
    assert all("required_fields" in stage["output_contract"] for stage in result["stages"])


def test_blueprint_rejects_invalid_objective_and_constraints():
    try:
        intelligence.build_blueprint("parallel_review", "no")
    except ValueError:
        pass
    else:
        raise AssertionError("short objective should be rejected")

    try:
        intelligence.build_blueprint("parallel_review", "Valid objective", ["x"] * 21)
    except ValueError:
        pass
    else:
        raise AssertionError("too many constraints should be rejected")
