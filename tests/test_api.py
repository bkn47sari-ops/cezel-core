import pytest
import uuid
from fastapi.testclient import TestClient

from app import storage
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setenv("CEZEL_API_TOKEN", "test-secret-token")
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "")
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "")
    monkeypatch.setenv("CEZEL_WORKER_TOKEN", "test-worker-secret")
    with TestClient(app) as test_client:
        yield test_client


def auth():
    return {"Authorization": "Bearer test-secret-token"}


def test_api_documentation_is_disabled_by_default(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = client.get(path)
        assert response.status_code == 404




def test_task_operations_summary_requires_admin_and_counts_all_tasks(client):
    denied = client.get("/internal/operations/tasks")
    assert denied.status_code == 401

    first = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "analysis", "objective": "Summary queued task", "constraints": []},
    )
    second = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "software", "objective": "Summary planned task", "constraints": []},
    )
    assert first.status_code == 200
    assert second.status_code == 200

    queued = client.post(f"/internal/tasks/{first.json()['task_id']}/queue", headers=auth())
    assert queued.status_code == 200
    claimed = client.post(
        "/internal/worker/claim",
        headers={"Authorization": "Bearer test-worker-secret"},
        json={"worker_id": "summary-worker"},
    )
    assert claimed.status_code == 200

    response = client.get("/internal/operations/tasks", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == "all_tasks"
    assert body["total"] == 2
    assert body["by_status"]["worker_claimed"] == 1
    assert body["by_status"]["planned_not_dispatched"] == 1
    assert body["active_worker_leases"] == 1
    assert body["expired_worker_leases"] == 0
    assert body["failed_tasks"] == 0


def test_task_operations_summary_reports_worker_and_core_attempt_metrics(client):
    task_id = "analytics-" + uuid.uuid4().hex
    storage.create_task(
        task_id, "analysis", "AI-2", "Measure worker execution", [],
        status="queued_waiting_for_worker",
    )
    claimed = storage.claim_next_task("analytics-worker")
    assert claimed is not None and claimed["task_id"] == task_id
    finished = storage.finish_task(
        task_id, "analytics-worker", "completed", result={"ok": True},
    )
    assert finished is not None and finished["status"] == "completed"

    response = client.get("/internal/operations/tasks", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["attempts"]["total"] == 1
    assert body["attempts"]["completed"] == 1
    assert body["attempts"]["failed"] == 0
    assert body["attempts"]["success_rate_percent"] == 100.0
    assert body["attempts"]["average_duration_seconds"] is not None
    assert body["by_worker"]["analytics-worker"]["completed"] == 1
    assert body["by_core"]["AI-2"]["completed"] == 1


def test_cancelled_worker_attempt_is_closed_in_analytics(client):
    task_id = "cancel-" + uuid.uuid4().hex
    storage.create_task(
        task_id, "analysis", "AI-3", "Cancel a running task", [],
        status="queued_waiting_for_worker",
    )
    claimed = storage.claim_next_task("cancel-worker")
    assert claimed is not None and claimed["task_id"] == task_id
    assert storage.request_task_cancellation(task_id) is not None
    cancelled = storage.acknowledge_task_cancellation(task_id, "cancel-worker")
    assert cancelled is not None and cancelled["status"] == "cancelled"

    summary = storage.task_operations_summary()
    assert summary["attempts"]["cancelled"] == 1
    assert summary["attempts"]["in_progress"] == 0
    assert summary["by_worker"]["cancel-worker"]["cancelled"] == 1
    assert summary["by_core"]["AI-3"]["cancelled"] == 1


def test_health_is_public(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_request_body_limit_rejects_oversized_content_length(client):
    response = client.post(
        "/internal/tasks/plan",
        headers={**auth(), "Content-Length": str(2 * 1024 * 1024 + 1)},
        content=b"{}",
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "Request body exceeds the 2 MiB limit"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_request_framing_rejects_duplicate_content_length(client):
    response = client.post(
        "/internal/tasks/plan",
        headers=[
            ("Authorization", "Bearer test-secret-token"),
            ("Content-Length", "2"),
            ("Content-Length", "2"),
        ],
        content=b"{}",
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Ambiguous request framing headers"


def test_request_framing_rejects_content_length_with_transfer_encoding(client):
    response = client.post(
        "/internal/tasks/plan",
        headers=[
            ("Authorization", "Bearer test-secret-token"),
            ("Content-Length", "2"),
            ("Transfer-Encoding", "chunked"),
        ],
        content=b"{}",
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Ambiguous request framing headers"


def test_request_body_limit_rejects_invalid_content_length(client):
    response = client.post(
        "/internal/tasks/plan",
        headers={**auth(), "Content-Length": "not-a-number"},
        content=b"{}",
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid Content-Length header"


def test_security_headers_are_present_on_public_and_error_responses(client):
    for path in ("/health", "/internal/models"):
        response = client.get(path)
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert response.headers["X-Permitted-Cross-Domain-Policies"] == "none"
        assert response.headers["X-DNS-Prefetch-Control"] == "off"
        assert response.headers["X-XSS-Protection"] == "0"
        assert response.headers["X-Download-Options"] == "noopen"
        assert response.headers["Origin-Agent-Cluster"] == "?1"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_sensitive_pages_and_internal_responses_are_not_cached(client):
    admin = client.get("/admin")
    internal = client.get("/internal/models", headers=auth())
    assert admin.headers["Cache-Control"] == "no-store"
    assert internal.headers["Cache-Control"] == "no-store"
    assert internal.headers["Pragma"] == "no-cache"


def test_hsts_is_only_set_for_https_requests(client):
    http_response = client.get("/health")
    https_response = client.get("https://testserver/health")
    assert "Strict-Transport-Security" not in http_response.headers
    assert https_response.headers["Strict-Transport-Security"] == "max-age=31536000"


def test_internal_endpoint_rejects_missing_token(client):
    response = client.get("/internal/models")
    assert response.status_code == 401


def test_internal_endpoint_rejects_wrong_token(client):
    response = client.get(
        "/internal/models",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert response.status_code == 401


def test_memory_is_scoped_to_selected_core(client):
    first = client.put(
        "/internal/memory",
        headers=auth(),
        json={"core": "AI-1", "key": "plan", "content": "analysis memory"},
    )
    second = client.put(
        "/internal/memory",
        headers=auth(),
        json={"core": "AI-2", "key": "plan", "content": "engineering memory"},
    )
    assert first.status_code == 200
    assert second.status_code == 200

    ai1 = client.get("/internal/memory/AI-1", headers=auth()).json()["memories"]
    ai2 = client.get("/internal/memory/AI-2", headers=auth()).json()["memories"]
    assert len(ai1) == 1 and ai1[0]["content"] == "analysis memory"
    assert len(ai2) == 1 and ai2[0]["content"] == "engineering memory"


def test_memory_delete_only_affects_matching_core(client):
    client.put(
        "/internal/memory",
        headers=auth(),
        json={"core": "AI-1", "key": "shared", "content": "one"},
    )
    client.put(
        "/internal/memory",
        headers=auth(),
        json={"core": "AI-2", "key": "shared", "content": "two"},
    )

    response = client.delete("/internal/memory/AI-1/shared", headers=auth())
    assert response.status_code == 200
    remaining = client.get("/internal/memory/AI-2", headers=auth()).json()["memories"]
    assert len(remaining) == 1
    assert remaining[0]["content"] == "two"


def test_evolution_proposal_requires_review_and_does_not_execute(client):
    created = client.post(
        "/internal/evolution/proposals",
        headers=auth(),
        json={
            "core": "AI-2",
            "title": "Add unit tests",
            "description": "Propose a test suite.",
        },
    )
    assert created.status_code == 200
    proposal_id = created.json()["proposal"]["id"]
    assert created.json()["proposal"]["status"] == "pending"

    reviewed = client.post(
        f"/internal/evolution/proposals/{proposal_id}/review",
        headers=auth(),
        json={"decision": "approved"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["proposal"]["status"] == "approved"
    assert "does not execute" in reviewed.json()["message"]


def test_already_reviewed_proposal_cannot_be_reviewed_again(client):
    created = client.post(
        "/internal/evolution/proposals",
        headers=auth(),
        json={
            "core": "AI-1",
            "title": "Improve reasoning",
            "description": "A proposal.",
        },
    )
    proposal_id = created.json()["proposal"]["id"]
    first = client.post(
        f"/internal/evolution/proposals/{proposal_id}/review",
        headers=auth(),
        json={"decision": "rejected"},
    )
    second = client.post(
        f"/internal/evolution/proposals/{proposal_id}/review",
        headers=auth(),
        json={"decision": "approved"},
    )
    assert first.status_code == 200
    assert second.status_code == 404


def test_chat_fails_closed_without_inference_backend(client):
    response = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-1", "message": "Hello"},
    )
    assert response.status_code == 503
    assert "No inference model is configured" in response.json()["detail"]


def test_chat_uses_explicitly_configured_backend(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_backend")
    module.generate = lambda core, message: {
        "response": f"{core}:{message}",
        "metadata": {"engine": "test-double"},
    }
    monkeypatch.setitem(sys.modules, "test_cezel_backend", module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_backend:generate")

    response = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-2", "message": "Build a test"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["core"] == "AI-2"
    assert body["response"] == "AI-2:Build a test"
    assert body["metadata"] == {"engine": "test-double"}
    assert isinstance(body["request_id"], str)
    assert len(body["request_id"]) == 36

    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert events[0]["event_type"] == "inference.completed"
    assert events[0]["resource_key"] == body["request_id"]
    assert events[0]["core"] == "AI-2"
    assert "Build a test" not in str(events)


def test_chat_rejects_invalid_backend_output(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_bad_backend")
    module.generate = lambda core, message: {"response": ""}
    monkeypatch.setitem(sys.modules, "test_cezel_bad_backend", module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_bad_backend:generate")

    response = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-1", "message": "Hello"},
    )
    assert response.status_code == 502


def test_chat_rejects_non_json_backend_metadata(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_metadata_backend")
    module.generate = lambda core, message: {"response": "ok", "metadata": {"bad": object()}}
    monkeypatch.setitem(sys.modules, "test_cezel_metadata_backend", module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_metadata_backend:generate")

    response = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-1", "message": "Hello"},
    )
    assert response.status_code == 502


def test_models_reports_inference_backend_status(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_status_backend")
    module.generate = lambda core, message: {"response": "ok"}
    monkeypatch.setitem(sys.modules, "test_cezel_status_backend", module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_status_backend:generate")

    response = client.get("/internal/models", headers=auth())
    assert response.status_code == 200
    assert response.json()["inference_ready"] is True
    assert response.json()["inference"]["status"] == "backend_loaded"


def test_authentication_fails_closed_when_token_is_not_configured(client, monkeypatch):
    monkeypatch.setenv("CEZEL_API_TOKEN", "")
    response = client.get("/internal/models", headers=auth())
    assert response.status_code == 503


def test_core_scoped_token_cannot_access_another_core(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")

    ai1_auth = {"Authorization": "Bearer ai-one-secret"}
    created = client.put(
        "/internal/memory",
        headers=ai1_auth,
        json={"core": "AI-1", "key": "private", "content": "AI-1 only"},
    )
    assert created.status_code == 200

    blocked_read = client.get("/internal/memory/AI-2", headers=ai1_auth)
    blocked_write = client.put(
        "/internal/memory",
        headers=ai1_auth,
        json={"core": "AI-2", "key": "intrusion", "content": "not allowed"},
    )
    assert blocked_read.status_code == 401
    assert blocked_write.status_code == 401

    ai2_auth = {"Authorization": "Bearer ai-two-secret"}
    assert client.get("/internal/memory/AI-2", headers=ai2_auth).status_code == 200


def test_admin_token_can_manage_all_core_memories(client):
    response = client.put(
        "/internal/memory",
        headers=auth(),
        json={"core": "AI-3", "key": "admin", "content": "admin access"},
    )
    assert response.status_code == 200


def test_admin_panel_serves_dashboard_shell_without_exposing_api_data(client):
    response = client.get("/admin")
    assert response.status_code == 200
    assert "CEZEL" in response.text
    assert "Yönetici erişimi" in response.text
    assert "Değerlendirme geçmişi" in response.text
    assert "/internal/evaluations/AI-1?limit=10" in response.text
    assert "/internal/evaluations/AI-2?limit=10" in response.text
    assert "/internal/evaluations/AI-3?limit=10" in response.text
    assert "test-secret-token" not in response.text



def test_audit_endpoint_records_metadata_without_content_or_tokens(client):
    response = client.put(
        "/internal/memory",
        headers=auth(),
        json={"core": "AI-1", "key": "audit-key", "content": "sensitive memory body"},
    )
    assert response.status_code == 200

    events = client.get("/internal/audit", headers=auth())
    assert events.status_code == 200
    event = events.json()["events"][0]
    assert event["event_type"] == "memory.write"
    assert event["actor_scope"] == "admin"
    assert event["core"] == "AI-1"
    assert event["resource_key"] == "audit-key"
    assert "sensitive memory body" not in str(events.json())
    assert "test-secret-token" not in str(events.json())


def test_core_scoped_memory_write_is_audited_as_core_actor(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    response = client.put(
        "/internal/memory",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"core": "AI-1", "key": "core-audit", "content": "private"},
    )
    assert response.status_code == 200

    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert events[0]["actor_scope"] == "AI-1"
    assert events[0]["resource_key"] == "core-audit"


def test_readiness_endpoint_checks_database(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "available"}

def test_readiness_returns_service_unavailable_when_database_check_fails(client, monkeypatch):
    monkeypatch.setattr(storage, "check_connection", lambda: False)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == "Database is not ready"

def test_readiness_returns_service_unavailable_when_database_raises(client, monkeypatch):
    def unavailable():
        raise RuntimeError("database connection failed")

    monkeypatch.setattr(storage, "check_connection", unavailable)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == "Database is not ready"


def test_audit_endpoint_enforces_maximum_limit(client):
    for index in range(3):
        response = client.put(
            "/internal/memory",
            headers=auth(),
            json={"core": "AI-1", "key": f"audit-{index}", "content": "metadata only"},
        )
        assert response.status_code == 200

    response = client.get("/internal/audit?limit=999999", headers=auth())
    assert response.status_code == 200
    assert len(response.json()["events"]) <= 500



def test_orchestrator_parallel_review_creates_three_unqueued_core_tasks(client):
    response = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={
            "mode": "parallel_review",
            "objective": "Assess a new CEZEL product concept",
            "constraints": ["Do not access external secrets"],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "planned_not_dispatched"
    assert body["execution"] == "not_started"
    assert [task["core"] for task in body["tasks"]] == ["AI-1", "AI-2", "AI-3"]
    assert all(task["status"] == "planned_not_dispatched" for task in body["tasks"])
    assert all(task["depends_on_task_ids"] == [] for task in body["tasks"])
    saved = client.get("/internal/tasks", headers=auth()).json()["tasks"]
    assert len(saved) == 3
    assert all(body["plan_id"] in str(task["constraints"]) for task in saved)


def test_orchestrator_sequential_review_records_task_dependencies(client):
    response = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={
            "mode": "sequential_review",
            "objective": "Review the proposed battery system",
        },
    )
    assert response.status_code == 200
    tasks = response.json()["tasks"]
    assert len(tasks) == 3
    assert tasks[0]["depends_on_task_ids"] == []
    assert tasks[1]["depends_on_task_ids"] == [tasks[0]["task_id"]]
    assert tasks[2]["depends_on_task_ids"] == [tasks[1]["task_id"]]
    assert all(task["status"] == "planned_not_dispatched" for task in tasks)


def test_orchestrator_requires_admin_authentication(client):
    response = client.post(
        "/internal/orchestrator/plan",
        json={"mode": "parallel_review", "objective": "Plan a technical review"},
    )
    assert response.status_code == 401


def test_task_planner_assigns_analysis_to_ai1_without_execution(client):
    response = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "analysis", "objective": "Evaluate two engineering options."},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["assigned_core"] == "AI-1"
    assert result["status"] == "planned_not_dispatched"
    assert result["execution"] == "blocked"
    assert "no model was called" in result["reason"]


@pytest.mark.parametrize(
    ("task_type", "expected_core"),
    [("software", "AI-2"), ("research", "AI-3")],
)
def test_task_planner_maps_task_types(client, task_type, expected_core):
    response = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": task_type, "objective": "Prepare a scoped technical task."},
    )
    assert response.status_code == 200
    assert response.json()["assigned_core"] == expected_core


def test_task_planner_requires_admin_authentication(client):
    response = client.post(
        "/internal/tasks/plan",
        json={"task_type": "analysis", "objective": "Evaluate a proposal."},
    )
    assert response.status_code == 401


def test_task_planner_rejects_unknown_task_type(client):
    response = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "finance", "objective": "Evaluate a proposal."},
    )
    assert response.status_code == 422


def test_task_plan_is_persisted_and_can_be_retrieved(client):
    created = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={
            "task_type": "software",
            "objective": "Design a safe task registry.",
            "constraints": ["No model calls", "Admin approval required"],
        },
    )
    assert created.status_code == 200
    planned = created.json()
    assert planned["status"] == "planned_not_dispatched"
    assert planned["constraints"] == ["No model calls", "Admin approval required"]

    fetched = client.get(f"/internal/tasks/{planned['task_id']}", headers=auth())
    assert fetched.status_code == 200
    assert fetched.json()["task"]["objective"] == "Design a safe task registry."
    assert fetched.json()["task"]["assigned_core"] == "AI-2"


def test_task_list_returns_persisted_tasks_and_filters_status(client):
    client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "research", "objective": "Research system boundaries."},
    )
    response = client.get("/internal/tasks?status=planned_not_dispatched", headers=auth())
    assert response.status_code == 200
    assert len(response.json()["tasks"]) == 1
    assert response.json()["tasks"][0]["assigned_core"] == "AI-3"


def test_task_detail_returns_404_for_unknown_id(client):
    response = client.get("/internal/tasks/not-a-real-task", headers=auth())
    assert response.status_code == 404


def test_task_list_requires_admin_authentication(client):
    response = client.get("/internal/tasks")
    assert response.status_code == 401



def _create_analysis_task(client):
    response = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "analysis", "objective": "Check controlled task transitions."},
    )
    assert response.status_code == 200
    return response.json()["task_id"]


def test_task_can_be_queued_without_claiming_execution(client):
    task_id = _create_analysis_task(client)
    response = client.post(f"/internal/tasks/{task_id}/queue", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["task"]["status"] == "queued_waiting_for_worker"
    assert body["execution"] == "not_started"
    assert "No model has been called" in body["message"]


def test_task_cannot_be_queued_twice(client):
    task_id = _create_analysis_task(client)
    first = client.post(f"/internal/tasks/{task_id}/queue", headers=auth())
    second = client.post(f"/internal/tasks/{task_id}/queue", headers=auth())
    assert first.status_code == 200
    assert second.status_code == 409


def test_task_queue_requires_admin_authentication(client):
    task_id = _create_analysis_task(client)
    response = client.post(f"/internal/tasks/{task_id}/queue")
    assert response.status_code == 401


def test_task_can_be_cancelled_before_worker_execution(client):
    task_id = _create_analysis_task(client)
    queued = client.post(f"/internal/tasks/{task_id}/queue", headers=auth())
    assert queued.status_code == 200

    cancelled = client.post(f"/internal/tasks/{task_id}/cancel", headers=auth())
    assert cancelled.status_code == 200
    assert cancelled.json()["task"]["status"] == "cancelled"


def test_cancelled_task_cannot_be_queued_again(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/cancel", headers=auth()).status_code == 200
    response = client.post(f"/internal/tasks/{task_id}/queue", headers=auth())
    assert response.status_code == 409


def test_queue_unknown_task_returns_404(client):
    response = client.post("/internal/tasks/unknown/queue", headers=auth())
    assert response.status_code == 404


def test_task_queue_and_cancel_are_audited(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(f"/internal/tasks/{task_id}/cancel", headers=auth()).status_code == 200
    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert [event["event_type"] for event in events[:2]] == ["task.cancel", "task.queue"]



def worker_auth():
    return {"Authorization": "Bearer test-worker-secret"}


def test_worker_claims_oldest_queued_task_with_lease(client):
    first = _create_analysis_task(client)
    second = client.post(
        "/internal/tasks/plan",
        headers=auth(),
        json={"task_type": "software", "objective": "Prepare an isolated worker test."},
    ).json()["task_id"]
    assert client.post(f"/internal/tasks/{first}/queue", headers=auth()).status_code == 200
    assert client.post(f"/internal/tasks/{second}/queue", headers=auth()).status_code == 200

    claimed = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-test-01"},
    )
    assert claimed.status_code == 200
    task = claimed.json()["task"]
    assert task["task_id"] == first
    assert task["status"] == "worker_claimed"
    assert task["worker_id"] == "worker-test-01"
    assert task["attempt_count"] == 1
    assert task["lease_expires_at"]
    assert claimed.json()["execution"] == "not_started"


def test_worker_cannot_claim_same_unexpired_task_twice(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200

    first = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-one"},
    )
    second = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-two"},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["task"] is None
    assert second.json()["status"] == "idle"


def test_worker_claim_requires_separate_worker_token(client):
    response = client.post(
        "/internal/worker/claim",
        headers=auth(),
        json={"worker_id": "worker-test"},
    )
    assert response.status_code == 401


def test_worker_claim_fails_closed_without_worker_token(client, monkeypatch):
    monkeypatch.setenv("CEZEL_WORKER_TOKEN", "")
    response = client.post(
        "/internal/worker/claim",
        json={"worker_id": "worker-test"},
    )
    assert response.status_code == 503


def test_worker_claim_rejects_invalid_worker_id(client):
    response = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "invalid worker id"},
    )
    assert response.status_code == 422


def test_worker_claim_action_is_audited_without_credentials(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    response = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-audit"},
    )
    assert response.status_code == 200
    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert events[0]["event_type"] == "task.claim"
    assert events[0]["actor_scope"] == "worker-audit"
    assert "test-worker-secret" not in str(events)



def test_worker_can_renew_its_active_lease(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    claimed = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-heartbeat"},
    )
    original_expiry = claimed.json()["task"]["lease_expires_at"]

    renewed = client.post(
        f"/internal/worker/{task_id}/heartbeat",
        headers=worker_auth(),
        json={"worker_id": "worker-heartbeat"},
    )
    assert renewed.status_code == 200
    assert renewed.json()["task"]["lease_expires_at"] >= original_expiry
    assert renewed.json()["execution"] == "not_started"


def test_worker_cannot_renew_another_workers_lease(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-owner"},
    ).status_code == 200

    response = client.post(
        f"/internal/worker/{task_id}/heartbeat",
        headers=worker_auth(),
        json={"worker_id": "worker-imposter"},
    )
    assert response.status_code == 409


def test_worker_heartbeat_requires_worker_authentication(client):
    response = client.post(
        "/internal/worker/unknown/heartbeat",
        json={"worker_id": "worker-test"},
    )
    assert response.status_code == 401



def test_worker_can_complete_owned_task_and_store_result(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-finisher"},
    ).status_code == 200

    response = client.post(
        f"/internal/worker/{task_id}/complete",
        headers=worker_auth(),
        json={"worker_id": "worker-finisher", "result": {"summary": "validated"}},
    )
    assert response.status_code == 200
    assert response.json()["task"]["status"] == "completed"
    assert response.json()["task"]["result"] == {"summary": "validated"}
    assert response.json()["task"]["finished_at"]


def test_worker_cannot_complete_another_workers_task(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-owner"},
    ).status_code == 200

    response = client.post(
        f"/internal/worker/{task_id}/complete",
        headers=worker_auth(),
        json={"worker_id": "worker-other", "result": {"summary": "forged"}},
    )
    assert response.status_code == 409


def test_worker_can_fail_owned_task(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-failer"},
    ).status_code == 200

    response = client.post(
        f"/internal/worker/{task_id}/fail",
        headers=worker_auth(),
        json={"worker_id": "worker-failer", "error_message": "executor unavailable"},
    )
    assert response.status_code == 200
    assert response.json()["task"]["status"] == "failed"
    assert response.json()["task"]["error_message"] == "executor unavailable"


def test_worker_finish_requires_worker_authentication(client):
    response = client.post(
        "/internal/worker/unknown/complete",
        json={"worker_id": "worker-test", "result": {}},
    )
    assert response.status_code == 401


def test_completed_task_cannot_be_completed_twice(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-once"},
    ).status_code == 200
    payload = {"worker_id": "worker-once", "result": {"ok": True}}
    assert client.post(
        f"/internal/worker/{task_id}/complete", headers=worker_auth(), json=payload
    ).status_code == 200
    assert client.post(
        f"/internal/worker/{task_id}/complete", headers=worker_auth(), json=payload
    ).status_code == 409



def test_admin_requests_cancellation_for_claimed_task_and_worker_acknowledges(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    claimed = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-cancel"},
    )
    assert claimed.status_code == 200

    requested = client.post(f"/internal/tasks/{task_id}/cancel", headers=auth())
    assert requested.status_code == 200
    assert requested.json()["task"]["status"] == "worker_claimed"
    assert requested.json()["task"]["cancel_requested"] is True

    heartbeat = client.post(
        f"/internal/worker/{task_id}/heartbeat",
        headers=worker_auth(),
        json={"worker_id": "worker-cancel"},
    )
    assert heartbeat.status_code == 200
    assert heartbeat.json()["cancel_requested"] is True

    acknowledged = client.post(
        f"/internal/worker/{task_id}/cancelled",
        headers=worker_auth(),
        json={"worker_id": "worker-cancel"},
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["task"]["status"] == "cancelled"
    assert acknowledged.json()["task"]["lease_expires_at"] is None


def test_worker_cannot_acknowledge_cancellation_without_request(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-no-cancel"},
    ).status_code == 200
    response = client.post(
        f"/internal/worker/{task_id}/cancelled",
        headers=worker_auth(),
        json={"worker_id": "worker-no-cancel"},
    )
    assert response.status_code == 409


def test_admin_can_cancel_claimed_task_only_by_request_not_force(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-active"},
    ).status_code == 200
    response = client.post(f"/internal/tasks/{task_id}/cancel", headers=auth())
    assert response.status_code == 200
    assert response.json()["task"]["status"] == "worker_claimed"
    assert response.json()["task"]["cancel_requested"] is True


def test_sequential_orchestrator_blocks_queue_until_parent_completes(client):
    plan = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={
            "mode": "sequential_review",
            "objective": "Validate the next CEZEL engineering workflow",
        },
    ).json()
    first, second, third = plan["tasks"]

    blocked = client.post(f"/internal/tasks/{second['task_id']}/queue", headers=auth())
    assert blocked.status_code == 409
    assert "dependencies are not completed" in blocked.json()["detail"]

    assert client.post(f"/internal/tasks/{first['task_id']}/queue", headers=auth()).status_code == 200
    claimed = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "dependency-worker"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["task"]["task_id"] == first["task_id"]

    completed = client.post(
        f"/internal/worker/{first['task_id']}/complete",
        headers=worker_auth(),
        json={"worker_id": "dependency-worker", "result": {"approved": True}},
    )
    assert completed.status_code == 200
    assert completed.json()["auto_queued_task_ids"] == [second["task_id"]]

    second_state = client.get(
        f"/internal/tasks/{second['task_id']}", headers=auth()
    )
    assert second_state.status_code == 200
    assert second_state.json()["task"]["status"] == "queued_waiting_for_worker"

    still_blocked = client.post(f"/internal/tasks/{third['task_id']}/queue", headers=auth())
    assert still_blocked.status_code == 409


def test_worker_claim_skips_queued_task_with_unfinished_dependency(client):
    plan = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={
            "mode": "analysis_then_engineering",
            "objective": "Check worker-side dependency enforcement",
        },
    ).json()
    first, second = plan["tasks"]

    # Simulate an internal or accidental queue bypass. The worker must still refuse it.
    assert storage.transition_task(
        second["task_id"], ["planned_not_dispatched"], "queued_waiting_for_worker"
    ) is not None

    idle = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "dependency-guard"},
    )
    assert idle.status_code == 200
    assert idle.json()["task"] is None

    assert client.post(f"/internal/tasks/{first['task_id']}/queue", headers=auth()).status_code == 200
    claimed = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "dependency-guard"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["task"]["task_id"] == first["task_id"]


def test_orchestrator_result_report_waits_for_all_tasks(client):
    plan = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={
            "mode": "parallel_review",
            "objective": "Compare three engineering proposals",
        },
    ).json()
    plan_id = plan["plan_id"]

    report = client.get(f"/internal/orchestrator/plans/{plan_id}/result", headers=auth())
    assert report.status_code == 200
    assert report.json()["status"] == "planned_not_dispatched"
    assert report.json()["completed_count"] == 0
    assert report.json()["pending_count"] == 3
    assert report.json()["outputs"] == []


def test_orchestrator_aggregates_results_and_flags_structured_conflicts(client):
    plan = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={
            "mode": "parallel_review",
            "objective": "Compare three engineering proposals",
        },
    ).json()
    tasks = plan["tasks"]
    for task in tasks:
        queued = client.post(f"/internal/tasks/{task['task_id']}/queue", headers=auth())
        assert queued.status_code == 200

    claims_by_core = {
        "AI-1": {"recommended_voltage": "12V", "safety_checked": True},
        "AI-2": {"recommended_voltage": "24V", "safety_checked": True},
        "AI-3": {"recommended_voltage": "12V", "safety_checked": True},
    }
    for index in range(3):
        claimed = client.post(
            "/internal/worker/claim",
            headers=worker_auth(),
            json={"worker_id": "aggregate-worker"},
        )
        assert claimed.status_code == 200
        task = claimed.json()["task"]
        assert task is not None
        completed = client.post(
            f"/internal/worker/{task['task_id']}/complete",
            headers=worker_auth(),
            json={
                "worker_id": "aggregate-worker",
                "result": {
                    "summary": f"{task['assigned_core']} review complete",
                    "claims": claims_by_core[task["assigned_core"]],
                },
            },
        )
        assert completed.status_code == 200

    report = client.get(
        f"/internal/orchestrator/plans/{plan['plan_id']}/result",
        headers=auth(),
    )
    assert report.status_code == 200
    body = report.json()
    assert body["status"] == "completed"
    assert body["completed_count"] == 3
    assert len(body["outputs"]) == 3
    assert len(body["conflicts"]) == 1
    assert body["conflicts"][0]["claim"] == "recommended_voltage"
    assert len(body["conflicts"][0]["values"]) == 3
    assert "Free-text semantic disagreements are not inferred; no language model is used for aggregation." in body["report"]["limitations"]


def test_orchestrator_result_requires_admin_auth_and_valid_plan(client):
    unauthorized = client.get("/internal/orchestrator/plans/not-real/result")
    assert unauthorized.status_code == 401

    missing = client.get(
        "/internal/orchestrator/plans/not-real/result",
        headers=auth(),
    )
    assert missing.status_code == 404


def test_core_message_delivery_isolated_and_acknowledged(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    sent = client.post(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={
            "sender_core": "AI-1",
            "task_id": "task-123",
            "payload": {"question": "Review this calculation", "value": 42},
        },
    )
    assert sent.status_code == 200
    message = sent.json()["message"]
    assert message["sender_core"] == "AI-1"
    assert message["recipient_core"] == "AI-2"
    assert message["status"] == "pending"

    denied = client.get(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-one-secret"},
    )
    assert denied.status_code == 401

    inbox = client.get(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-two-secret"},
    )
    assert inbox.status_code == 200
    assert inbox.json()["count"] == 1
    assert inbox.json()["messages"][0]["payload"]["value"] == 42

    ack = client.post(
        f"/internal/cores/AI-2/messages/{message['message_id']}/ack",
        headers={"Authorization": "Bearer ai-two-secret"},
    )
    assert ack.status_code == 200
    assert ack.json()["acknowledged"] is True
    assert ack.json()["already_acknowledged"] is False

    # A lost response must not make a safe retry fail or duplicate the audit event.
    repeated_ack = client.post(
        f"/internal/cores/AI-2/messages/{message['message_id']}/ack",
        headers={"Authorization": "Bearer ai-two-secret"},
    )
    assert repeated_ack.status_code == 200
    assert repeated_ack.json()["already_acknowledged"] is True
    assert repeated_ack.json()["message"]["status"] == "acknowledged"

    empty = client.get(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-two-secret"},
    )
    assert empty.json()["count"] == 0


def test_core_message_sender_cannot_impersonate_another_core(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    response = client.post(
        "/internal/cores/AI-3/messages",
        headers={"Authorization": "Bearer ai-two-secret"},
        json={"sender_core": "AI-1", "payload": {"data": "spoof"}},
    )
    assert response.status_code == 401


def test_core_message_rejects_self_delivery_and_oversized_payload(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    same_core = client.post(
        "/internal/cores/AI-1/messages",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"sender_core": "AI-1", "payload": {"data": "loop"}},
    )
    assert same_core.status_code == 422

    too_large = client.post(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"sender_core": "AI-1", "payload": {"data": "x" * 17000}},
    )
    assert too_large.status_code == 413


def test_core_message_acknowledgement_is_recipient_only(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    sent = client.post(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"sender_core": "AI-1", "payload": {"status": "check"}},
    ).json()["message"]

    denied = client.post(
        f"/internal/cores/AI-2/messages/{sent['message_id']}/ack",
        headers={"Authorization": "Bearer ai-one-secret"},
    )
    assert denied.status_code == 401


def test_intelligence_blueprint_is_authenticated_and_does_not_execute(client):
    unauthorized = client.post(
        "/internal/intelligence/blueprint",
        json={"mode": "parallel_review", "objective": "Assess the prototype"},
    )
    assert unauthorized.status_code == 401

    response = client.post(
        "/internal/intelligence/blueprint",
        headers=auth(),
        json={
            "mode": "parallel_review",
            "objective": "Assess the prototype",
            "constraints": ["No external API"],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blueprint_only"
    assert body["execution"] == "not_started"
    assert len(body["stages"]) == 3
    assert all(stage["output_contract"]["required_fields"] for stage in body["stages"])


def test_intelligence_blueprint_rejects_invalid_mode(client):
    response = client.post(
        "/internal/intelligence/blueprint",
        headers=auth(),
        json={"mode": "automatic_magic", "objective": "Assess the prototype"},
    )
    assert response.status_code == 422


def test_core_message_acknowledgement_is_idempotent(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    sent = client.post(
        "/internal/cores/AI-2/messages",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"sender_core": "AI-1", "payload": {"item": "once"}},
    ).json()["message"]
    url = f"/internal/cores/AI-2/messages/{sent['message_id']}/ack"
    headers = {"Authorization": "Bearer ai-two-secret"}
    first = client.post(url, headers=headers)
    repeated = client.post(url, headers=headers)
    assert first.status_code == 200
    assert first.json()["already_acknowledged"] is False
    assert repeated.status_code == 200
    assert repeated.json()["already_acknowledged"] is True
    assert repeated.json()["message"]["status"] == "acknowledged"


def test_core_validation_endpoint_requires_core_token_and_returns_report(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    payload = {
        "summary": "Reviewed",
        "assumptions": ["Inputs are correct"],
        "reasoning_steps": ["Check values"],
        "claims": {"answer": 42},
        "open_questions": ["Confirm source"],
    }
    denied = client.post("/internal/validation/AI-1/result", json=payload)
    assert denied.status_code == 401

    accepted = client.post(
        "/internal/validation/AI-1/result",
        headers={"Authorization": "Bearer ai-one-secret"},
        json=payload,
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    rejected = client.post(
        "/internal/validation/AI-1/result",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"summary": "Incomplete"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["errors"]



def test_self_evaluation_endpoint_is_core_authenticated_and_audited(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    payload = {
        "summary": "Reviewed calculation",
        "assumptions": ["SI units"],
        "reasoning_steps": ["Convert units", "Apply formula"],
        "claims": {"answer": 42},
        "open_questions": ["Confirm tolerance"],
    }
    denied = client.post("/internal/self-evaluation/AI-1/result", json=payload)
    assert denied.status_code == 401

    response = client.post(
        "/internal/self-evaluation/AI-1/result",
        headers={"Authorization": "Bearer ai-one-secret"},
        json=payload,
    )
    assert response.status_code == 200
    report = response.json()
    assert report["score"] == 100
    assert report["maximum_score"] == 100
    assert report["rating"] == "meets_structural_checks"
    assert all(item["passed"] for item in report["dimensions"])
    assert any(event["event_type"] == "core.result_self_evaluated" for event in client.get("/internal/audit", headers=auth()).json()["events"])


def test_self_evaluation_never_claims_factual_accuracy(client):
    payload = {
        "summary": "Claim with no proof",
        "assumptions": ["Assumed input"],
        "reasoning_steps": ["Step"],
        "claims": {"answer": "definitely true"},
        "open_questions": ["Verify source"],
    }
    response = client.post(
        "/internal/self-evaluation/AI-1/result",
        headers=auth(),
        json=payload,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["score"] == 100
    assert any("does not measure" in item for item in body["limitations"])



def test_adaptive_improvement_tracks_repeated_structural_patterns(client):
    payload = {
        "summary": "Incomplete output",
        "assumptions": ["Assumption"],
        "reasoning_steps": ["Step"],
        "claims": {},
        "open_questions": [],
    }
    reports = []
    for _ in range(3):
        response = client.post(
            "/internal/adaptive-improvement/AI-1/result",
            headers=auth(),
            json=payload,
        )
        assert response.status_code == 200
        reports.append(response.json()["improvement"])

    last = reports[-1]
    assert last["status"] == "improvement_needed"
    assert "traceability_signal" in last["recurring_patterns"]
    assert "uncertainty_and_risk_reporting" in last["recurring_patterns"]
    assert last["execution"] == "not_started"
    assert any("modified automatically" in item for item in last["limitations"])


def test_adaptive_improvement_requires_core_authentication(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    response = client.post(
        "/internal/adaptive-improvement/AI-2/result",
        json={"summary": "x"},
    )
    assert response.status_code == 401
    allowed = client.post(
        "/internal/adaptive-improvement/AI-2/result",
        headers={"Authorization": "Bearer ai-two-secret"},
        json={
            "summary": "Build",
            "design": "Layered",
            "implementation_steps": ["Implement"],
            "tests": ["Unit test"],
            "risks": ["Timeout"],
        },
    )
    assert allowed.status_code == 200
    assert allowed.json()["improvement"]["status"] == "no_structural_issue_detected"



def test_research_endpoint_is_ai3_authenticated_and_audited(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    payload = {
        "objective": "Compare two submitted energy studies",
        "sources": [{
            "title": "Study A",
            "url": "https://example.org/study",
            "publisher": "Example Lab",
            "published_at": "2026-01-01",
            "excerpt": "Submitted text, not verified.",
            "claims": {"capacity": 100},
        }],
    }
    denied = client.post("/internal/research/analyze", json=payload)
    assert denied.status_code == 401
    accepted = client.post(
        "/internal/research/analyze",
        headers={"Authorization": "Bearer ai-three-secret"},
        json=payload,
    )
    assert accepted.status_code == 200
    body = accepted.json()
    assert body["execution"] == "metadata_analysis_only"
    assert body["report"]["source_count"] == 1
    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert any(event["event_type"] == "research.evidence_map_created" for event in events)


def test_research_endpoint_limits_source_count(client):
    response = client.post(
        "/internal/research/analyze",
        headers=auth(),
        json={"objective": "Too many sources", "sources": [{"url": "https://example.org"}] * 31},
    )
    assert response.status_code == 422



def test_research_source_policy_requires_ai3_auth_and_explicit_allowlist(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    payload = {"url": "https://research.example.org/paper"}
    denied = client.post("/internal/research/source-policy", json=payload)
    assert denied.status_code == 401

    accepted = client.post(
        "/internal/research/source-policy",
        headers={"Authorization": "Bearer ai-three-secret"},
        json=payload,
    )
    assert accepted.status_code == 200
    assert accepted.json()["policy"]["allowed_by_policy"] is True
    assert accepted.json()["policy"]["network_request_made"] is False

    blocked = client.post(
        "/internal/research/source-policy",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={"url": "https://unlisted.example.org/paper"},
    )
    assert blocked.json()["policy"]["reason"] == "host_not_allowlisted"



def test_research_dns_preflight_endpoint_is_ai3_authenticated(client, monkeypatch):
    from app import research_dns

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    monkeypatch.setattr(
        research_dns,
        "check_public_dns",
        lambda url, allowed_hosts: {
            "allowed_by_policy": True,
            "reason": "allowlisted_host_resolves_only_to_public_addresses",
            "dns_checked": True,
            "resolved_address_count": 1,
            "network_request_made": False,
        },
    )
    payload = {"url": "https://research.example.org/paper"}
    denied = client.post("/internal/research/source-dns-check", json=payload)
    assert denied.status_code == 401
    accepted = client.post(
        "/internal/research/source-dns-check",
        headers={"Authorization": "Bearer ai-three-secret"},
        json=payload,
    )
    assert accepted.status_code == 200
    assert accepted.json()["dns_check"]["allowed_by_policy"] is True


def test_research_html_extraction_is_ai3_authenticated_and_does_not_fetch(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    payload = {
        "url": "https://research.example.org/report",
        "html_content": "<title>Report</title><h1>Results</h1><script>bad()</script><p>Visible text</p>",
    }
    denied = client.post("/internal/research/extract-html", json=payload)
    assert denied.status_code == 401
    response = client.post(
        "/internal/research/extract-html",
        headers={"Authorization": "Bearer ai-three-secret"},
        json=payload,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["execution"] == "local_extraction_only"
    assert body["content_origin"] == "caller_supplied_html_not_fetched"
    assert body["extraction"]["title"] == "Report"
    assert "Visible text" in body["extraction"]["text"]
    assert "bad()" not in body["extraction"]["text"]
    assert body["extraction"]["network_request_made"] is False


def test_research_html_extraction_rejects_unapproved_url(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    response = client.post(
        "/internal/research/extract-html",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={
            "url": "https://unlisted.example.org/report",
            "html_content": "<p>Not allowed</p>",
        },
    )
    assert response.status_code == 403


def test_research_fetch_endpoint_is_ai3_authenticated_and_extracts_without_exposing_html(client, monkeypatch):
    from app import research_fetch

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    monkeypatch.setattr(
        research_fetch,
        "fetch_html",
        lambda url, allowed_hosts: {
            "url": url,
            "resolved_address": "8.8.8.8",
            "status_code": 200,
            "content_type": "text/html",
            "downloaded_bytes": 40,
            "html_content": "<title>Live report</title><p>Fetched evidence</p>",
            "redirects_followed": 0,
            "network_request_made": True,
            "tls_hostname_verified": True,
            "address_pinned_for_connection": True,
        },
    )
    payload = {"url": "https://research.example.org/report"}
    denied = client.post("/internal/research/fetch", json=payload)
    assert denied.status_code == 401

    response = client.post(
        "/internal/research/fetch",
        headers={"Authorization": "Bearer ai-three-secret"},
        json=payload,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["execution"] == "bounded_https_fetch_and_local_extraction"
    assert body["source"]["address_pinned_for_connection"] is True
    assert body["extraction"]["title"] == "Live report"
    assert "Fetched evidence" in body["extraction"]["text"]
    assert "html_content" not in body["source"]


def test_research_fetch_endpoint_maps_oversized_response(client, monkeypatch):
    from app import research_fetch

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")

    def too_large(url, allowed_hosts):
        raise research_fetch.ResearchFetchError("response_too_large")

    monkeypatch.setattr(research_fetch, "fetch_html", too_large)
    response = client.post(
        "/internal/research/fetch",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={"url": "https://research.example.org/report"},
    )
    assert response.status_code == 413


def test_research_fetch_and_store_persists_and_deduplicates_evidence(client, monkeypatch):
    from app import research_fetch

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    monkeypatch.setattr(
        research_fetch,
        "fetch_html",
        lambda url, allowed_hosts: {
            "url": url,
            "resolved_address": "8.8.8.8",
            "status_code": 200,
            "content_type": "text/html",
            "downloaded_bytes": 55,
            "html_content": "<title>Battery study</title><p>Capacity data.</p>",
            "redirects_followed": 0,
            "network_request_made": True,
            "tls_hostname_verified": True,
            "address_pinned_for_connection": True,
        },
    )
    payload = {
        "url": "https://research.example.org/study?tracking=secret",
        "publisher": "Energy Lab",
        "published_at": "2026-12-01",
        "claims": {"capacity": 42},
    }
    denied = client.post("/internal/research/fetch-and-store", json=payload)
    assert denied.status_code == 401

    headers = {"Authorization": "Bearer ai-three-secret"}
    first = client.post("/internal/research/fetch-and-store", headers=headers, json=payload)
    second = client.post("/internal/research/fetch-and-store", headers=headers, json=payload)
    assert first.status_code == 200
    assert second.status_code == 200
    first_evidence = first.json()["evidence"]
    second_evidence = second.json()["evidence"]
    assert first_evidence["evidence_id"] == second_evidence["evidence_id"]
    assert second_evidence["duplicate"] is True
    assert "tracking=secret" not in first_evidence["url"]

    listed = client.get("/internal/research/evidence", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["evidence"]) == 1


def test_research_claim_comparison_reports_conflict_without_verifying_truth(client, monkeypatch):
    from app import research_fetch

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    htmls = {
        "https://research.example.org/a": "<title>Study A</title><p>Evidence A</p>",
        "https://research.example.org/b": "<title>Study B</title><p>Evidence B</p>",
    }

    def fake_fetch(url, allowed_hosts):
        return {
            "url": url,
            "resolved_address": "8.8.8.8",
            "status_code": 200,
            "content_type": "text/html",
            "downloaded_bytes": 30,
            "html_content": htmls[url],
            "redirects_followed": 0,
            "network_request_made": True,
            "tls_hostname_verified": True,
            "address_pinned_for_connection": True,
        }

    monkeypatch.setattr(research_fetch, "fetch_html", fake_fetch)
    headers = {"Authorization": "Bearer ai-three-secret"}
    for url, value in [
        ("https://research.example.org/a", 42),
        ("https://research.example.org/b", 39),
    ]:
        response = client.post(
            "/internal/research/fetch-and-store",
            headers=headers,
            json={"url": url, "claims": {"capacity": value}},
        )
        assert response.status_code == 200

    comparison = client.get(
        "/internal/research/claims/capacity",
        headers=headers,
    )
    assert comparison.status_code == 200
    body = comparison.json()["comparison"]
    assert body["status"] == "conflicting_submitted_values"
    assert body["evidence_count"] == 2
    assert body["verified"] is False


def test_research_evidence_endpoints_require_ai3_auth(client):
    assert client.get("/internal/research/evidence").status_code == 401
    assert client.get("/internal/research/claims/capacity").status_code == 401


def test_research_claim_assessment_api_links_claim_to_stored_source(client, monkeypatch):
    from app import research_fetch

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setenv("CEZEL_RESEARCH_ALLOWED_HOSTS", "research.example.org")
    monkeypatch.setattr(
        research_fetch,
        "fetch_html",
        lambda url, allowed_hosts: {
            "url": url,
            "resolved_address": "8.8.8.8",
            "status_code": 200,
            "content_type": "text/html",
            "downloaded_bytes": 70,
            "html_content": "<title>Capacity</title><p>Measured capacity reached 42 GWh in 2026.</p>",
            "redirects_followed": 0,
            "network_request_made": True,
            "tls_hostname_verified": True,
            "address_pinned_for_connection": True,
        },
    )
    headers = {"Authorization": "Bearer ai-three-secret"}
    stored = client.post(
        "/internal/research/fetch-and-store",
        headers=headers,
        json={"url": "https://research.example.org/capacity", "claims": {"capacity": 42}},
    )
    assert stored.status_code == 200
    evidence_id = stored.json()["evidence"]["evidence_id"]

    denied = client.post(
        f"/internal/research/evidence/{evidence_id}/assess-claim",
        json={"claim_key": "capacity", "excerpt": "Measured capacity reached 42 GWh in 2026."},
    )
    assert denied.status_code == 401

    response = client.post(
        f"/internal/research/evidence/{evidence_id}/assess-claim",
        headers=headers,
        json={"claim_key": "capacity", "excerpt": "Measured capacity reached 42 GWh in 2026."},
    )
    assert response.status_code == 200
    assessment = response.json()["assessment"]
    assert assessment["support_status"] == "textual_value_match"
    assert assessment["verified"] is False

    detail = client.get(
        f"/internal/research/evidence/{evidence_id}",
        headers=headers,
    )
    assert detail.status_code == 200
    assert detail.json()["evidence"]["claim_evidence"][0]["support_status"] == "textual_value_match"

    wrong = client.post(
        f"/internal/research/evidence/{evidence_id}/assess-claim",
        headers=headers,
        json={"claim_key": "capacity", "excerpt": "Capacity reached 39 GWh."},
    )
    assert wrong.status_code == 200
    assert wrong.json()["assessment"]["support_status"] == "excerpt_not_found"


def test_contextual_claim_analysis_uses_configured_model_and_validates_output(client, monkeypatch):
    import json
    from app import inference, storage

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setattr(storage, "compare_research_claims", lambda key: {
        "claim_key": key,
        "evidence_count": 1,
        "entries": [{
            "evidence_id": "ev-1",
            "url": "https://research.example.org/report",
            "title": "Report",
            "publisher": "Research Org",
            "published_at": "2026-12-20",
            "value": 42,
            "support_status": "textual_value_match",
            "evidence_excerpt": "Capacity reached 42 units.",
        }],
    })
    model_result = {
        "summary": "The excerpt literally supports the submitted value.",
        "agreements": ["The reported value is 42."],
        "disagreements": [],
        "caveats": ["Only one source is available."],
        "confidence": "medium",
        "verified": False,
    }
    monkeypatch.setattr(
        inference, "generate",
        lambda core, message: {"response": json.dumps(model_result), "metadata": {"backend": "test"}},
    )
    response = client.post(
        "/internal/research/claims/capacity/contextual-analysis",
        headers={"Authorization": "Bearer ai-three-secret"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["analysis"] == model_result
    assert body["execution"] == "model_backend_called"
    assert body["verified"] is False


def test_contextual_claim_analysis_requires_ai3_auth(client):
    response = client.post("/internal/research/claims/capacity/contextual-analysis")
    assert response.status_code == 401


def test_research_handoff_sends_bounded_packet_to_ai1_inbox(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    captured = {}
    monkeypatch.setattr(storage, "compare_research_claims", lambda key: {
        "claim_key": key, "evidence_count": 1,
        "entries": [{
            "evidence_id": "ev-42", "url": "https://research.example.org/report",
            "title": "Capacity report", "publisher": "Research Org",
            "published_at": "2026-12-20", "content_sha256": "a" * 64,
            "value": 42, "support_status": "textual_value_match",
            "evidence_excerpt": "Capacity reached 42 units.",
        }],
    })

    def fake_create_core_message(**kwargs):
        captured.update(kwargs)
        return {"message_id": kwargs["message_id"],
                "sender_core": kwargs["sender_core"],
                "recipient_core": kwargs["recipient_core"],
                "payload": kwargs["payload"], "status": "pending"}

    monkeypatch.setattr(storage, "create_core_message", fake_create_core_message)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    response = client.post(
        "/internal/research/claims/capacity/handoff-to-ai1",
        headers={"Authorization": "Bearer ai-three-secret"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["delivery"] == "pending_acknowledgement"
    assert body["execution"] == "not_started"
    assert body["verified"] is False
    assert captured["sender_core"] == "AI-3"
    assert captured["recipient_core"] == "AI-1"
    packet = captured["payload"]
    assert packet["message_type"] == "research_independent_review_request"
    assert packet["review_contract"]["must_not_assume_ai3_is_correct"] is True
    assert packet["evidence"][0]["evidence_id"] == "ev-42"


def test_research_handoff_requires_ai3_auth(client):
    response = client.post("/internal/research/claims/capacity/handoff-to-ai1")
    assert response.status_code == 401



def test_ai1_can_submit_one_review_only_after_acknowledging_handoff(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    message = {
        "message_id": "handoff-123",
        "sender_core": "AI-3",
        "recipient_core": "AI-1",
        "status": "acknowledged",
        "payload": {
            "message_type": "research_independent_review_request",
            "claim_key": "capacity",
            "evidence": [{"evidence_id": "ev-1"}],
        },
    }
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: message)
    saved = {}
    def fake_create_research_review(**kwargs):
        saved.update(kwargs)
        return {"message_id": kwargs["message_id"], "claim_key": kwargs["claim_key"],
                "reviewer_core": "AI-1", "review": kwargs["review"]}
    monkeypatch.setattr(storage, "create_research_review", fake_create_research_review)
    monkeypatch.setattr(storage, "get_research_review", lambda message_id: None)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)

    response = client.post(
        "/internal/research/reviews/handoff-123",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={
            "summary": "The submitted value is supported by the supplied excerpt.",
            "agreements": ["The excerpt contains the stated value."],
            "evidence_ids": ["ev-1"],
            "confidence": 0.7,
            "verified": False,
        },
    )
    assert response.status_code == 200
    assert response.json()["verified"] is False
    assert saved["claim_key"] == "capacity"
    assert saved["review"]["verified"] is False


def test_ai1_review_rejects_unacknowledged_handoff_and_unknown_evidence(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    message = {
        "message_id": "handoff-123", "sender_core": "AI-3", "recipient_core": "AI-1",
        "status": "pending",
        "payload": {"message_type": "research_independent_review_request",
                    "claim_key": "capacity", "evidence": [{"evidence_id": "ev-1"}]},
    }
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: message)
    headers = {"Authorization": "Bearer ai-one-secret"}
    payload = {"summary": "Review", "confidence": 0.5, "verified": False}
    response = client.post("/internal/research/reviews/handoff-123", headers=headers, json=payload)
    assert response.status_code == 409

    message["status"] = "acknowledged"
    payload["evidence_ids"] = ["not-in-handoff"]
    response = client.post("/internal/research/reviews/handoff-123", headers=headers, json=payload)
    assert response.status_code == 422


def test_ai1_review_requires_ai1_auth(client):
    response = client.post(
        "/internal/research/reviews/handoff-123",
        json={"summary": "Review", "confidence": 0.5, "verified": False},
    )
    assert response.status_code == 503 or response.status_code == 401


def test_ai1_can_return_review_to_ai3_once(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    review = {
        "message_id": "handoff-return-1",
        "claim_key": "capacity",
        "review": {"summary": "Conflicting values need context.", "verified": False},
    }
    original = {
        "sender_core": "AI-3",
        "recipient_core": "AI-1",
        "status": "acknowledged",
        "payload": {"message_type": "research_independent_review_request"},
    }
    monkeypatch.setattr(storage, "get_research_review", lambda message_id: review)
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: original)
    saved = {}
    def fake_return(message_id, outbound_message_id, payload):
        saved.update({"message_id": message_id, "outbound_message_id": outbound_message_id, "payload": payload})
        return {"message_id": outbound_message_id, "sender_core": "AI-1", "recipient_core": "AI-3",
                "status": "pending", "payload": payload}
    monkeypatch.setattr(storage, "create_research_review_return", fake_return)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)

    response = client.post(
        "/internal/research/reviews/handoff-return-1/return-to-ai3",
        headers={"Authorization": "Bearer ai-one-secret"},
    )
    assert response.status_code == 200
    assert response.json()["message"]["recipient_core"] == "AI-3"
    assert response.json()["verified"] is False
    assert saved["payload"]["message_type"] == "research_independent_review_result"


def test_ai1_review_return_rejects_duplicate_and_requires_ai1_auth(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setattr(storage, "get_research_review", lambda message_id: {
        "message_id": message_id, "claim_key": "capacity", "review": {"verified": False}
    })
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: {
        "sender_core": "AI-3", "recipient_core": "AI-1", "status": "acknowledged",
        "payload": {"message_type": "research_independent_review_request"},
    })
    monkeypatch.setattr(storage, "create_research_review_return", lambda *args: None)
    response = client.post("/internal/research/reviews/handoff-1/return-to-ai3",
                           headers={"Authorization": "Bearer ai-one-secret"})
    assert response.status_code == 409
    response = client.post("/internal/research/reviews/handoff-1/return-to-ai3")
    assert response.status_code in (401, 503)


def test_ai3_synthesizes_report_from_acknowledged_ai1_reviews(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    returned = {
        "message_id": "review-return-1",
        "sender_core": "AI-1",
        "recipient_core": "AI-3",
        "status": "acknowledged",
        "payload": {
            "message_type": "research_independent_review_result",
            "claim_key": "capacity",
            "original_message_id": "handoff-1",
            "review": {
                "summary": "More context is needed.",
                "agreements": ["The value appears in one excerpt."],
                "disagreements": ["Sources use different units."],
                "unsupported_conclusions": ["The value is treated as universal."],
                "missing_context": ["Measurement date."],
                "caveats": ["Only one source was reviewed."],
                "verified": False,
            },
        },
    }
    original = {
        "sender_core": "AI-3", "recipient_core": "AI-1",
        "payload": {"message_type": "research_independent_review_request"},
    }
    monkeypatch.setattr(storage, "compare_research_claims", lambda key: {
        "claim_key": "capacity", "evidence_count": 1, "entries": [{"value": 12, "url": "https://example.com"}]
    })
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: (
        returned if message_id == "review-return-1" else original if message_id == "handoff-1" else None
    ))
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)

    response = client.post(
        "/internal/research/claims/capacity/synthesize-reviewed-report",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={"review_message_ids": ["review-return-1"]},
    )
    assert response.status_code == 200
    report = response.json()["report"]
    assert report["review_count"] == 1
    assert report["synthesis"]["disagreements"] == ["Sources use different units."]
    assert report["verified"] is False


def test_ai3_report_synthesis_rejects_unacknowledged_review(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    monkeypatch.setattr(storage, "compare_research_claims", lambda key: {
        "claim_key": key, "evidence_count": 1, "entries": [{"value": 12, "url": "https://example.com"}]
    })
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: {
        "sender_core": "AI-1", "recipient_core": "AI-3", "status": "pending",
        "payload": {"message_type": "research_independent_review_result", "claim_key": "capacity",
                    "original_message_id": "handoff-1"},
    })
    response = client.post(
        "/internal/research/claims/capacity/synthesize-reviewed-report",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={"review_message_ids": ["review-return-1"]},
    )
    assert response.status_code == 409



def test_ai2_technical_review_accepts_structurally_valid_report(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    from app import storage
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    report = {
        "claim_key": "capacity", "evidence_count": 2, "review_count": 1,
        "verified": False,
        "independent_reviews": [{"review": {
            "verified": False, "agreements": ["A"], "disagreements": [],
            "unsupported_conclusions": [], "missing_context": [], "caveats": [],
        }}],
        "synthesis": {key: [] for key in (
            "agreements", "disagreements", "unsupported_conclusions", "missing_context", "caveats"
        )},
        "source_independence": {"organizational_independence_verified": False},
        "contradiction_analysis": {"verified": False, "winner": None, "semantic_analysis_performed": False},
        "evidence_quality": {"factual_accuracy_verified": False},
    }
    response = client.post(
        "/internal/research/claims/capacity/technical-review",
        headers={"Authorization": "Bearer ai-two-secret"}, json={"report": report},
    )
    assert response.status_code == 200
    result = response.json()["technical_review"]
    assert result["status"] == "passed"
    assert result["factual_accuracy_assessed"] is False
    assert result["verified"] is False


def test_ai2_technical_review_rejects_verification_claims_and_bad_review_types(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    report = {
        "claim_key": "capacity", "evidence_count": 1, "review_count": 1,
        "verified": True,
        "independent_reviews": [{"review": {"verified": True, "agreements": "not-a-list"}}],
        "synthesis": {key: [] for key in (
            "agreements", "disagreements", "unsupported_conclusions", "missing_context", "caveats"
        )},
        "source_independence": {"organizational_independence_verified": True},
        "contradiction_analysis": {"verified": True, "winner": "value", "semantic_analysis_performed": True},
        "evidence_quality": {"factual_accuracy_verified": True},
    }
    response = client.post(
        "/internal/research/claims/capacity/technical-review",
        headers={"Authorization": "Bearer ai-two-secret"}, json={"report": report},
    )
    assert response.status_code == 200
    result = response.json()["technical_review"]
    assert result["status"] == "rejected"
    assert "report_must_remain_unverified" in result["errors"]
    assert "review_0_agreements_invalid" in result["errors"]


def test_ai2_technical_review_requires_ai2_auth(client):
    response = client.post(
        "/internal/research/claims/capacity/technical-review", json={"report": {}}
    )
    assert response.status_code in (401, 503)



def test_ai2_returns_technical_review_to_ai3_idempotently(client, monkeypatch):
    from app import storage
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    report = {
        "claim_key": "capacity", "evidence_count": 1, "review_count": 1, "verified": False,
        "independent_reviews": [{"review": {"verified": False, "agreements": [], "disagreements": [],
            "unsupported_conclusions": [], "missing_context": [], "caveats": []}}],
        "synthesis": {key: [] for key in ("agreements", "disagreements", "unsupported_conclusions", "missing_context", "caveats")},
        "source_independence": {"organizational_independence_verified": False},
        "contradiction_analysis": {"verified": False, "winner": None, "semantic_analysis_performed": False},
        "evidence_quality": {"factual_accuracy_verified": False},
    }
    saved = {}
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    def fake_get(message_id):
        return saved.get(message_id)
    def fake_create(**kwargs):
        saved[kwargs["message_id"]] = {
            "message_id": kwargs["message_id"], "sender_core": kwargs["sender_core"],
            "recipient_core": kwargs["recipient_core"], "status": "pending", "payload": kwargs["payload"],
        }
        return saved[kwargs["message_id"]]
    monkeypatch.setattr(storage, "get_core_message", fake_get)
    monkeypatch.setattr(storage, "create_core_message", fake_create)
    headers = {"Authorization": "Bearer ai-two-secret"}
    url = "/internal/research/claims/capacity/technical-review/return-to-ai3"
    first = client.post(url, headers=headers, json={"report": report})
    second = client.post(url, headers=headers, json={"report": report})
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["message"]["recipient_core"] == "AI-3"
    assert first.json()["message"]["payload"]["message_type"] == "research_ai2_technical_review_result"
    assert second.json()["idempotent"] is True
    assert first.json()["verified"] is False


def test_ai2_review_return_rejects_claim_mismatch(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    response = client.post(
        "/internal/research/claims/other/technical-review/return-to-ai3",
        headers={"Authorization": "Bearer ai-two-secret"},
        json={"report": {"claim_key": "capacity", "verified": False}},
    )
    assert response.status_code == 200
    result = response.json()["technical_review"]
    assert result["status"] == "rejected"
    assert "claim_key_mismatch" in result["errors"]



def test_ai3_finalizes_report_after_acknowledged_ai2_review(client, monkeypatch):
    import hashlib
    import json
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    report = {
        "claim_key": "capacity", "evidence_count": 1, "review_count": 1, "verified": False,
        "independent_reviews": [{"review": {"verified": False, "agreements": [], "disagreements": [],
            "unsupported_conclusions": [], "missing_context": [], "caveats": []}}],
        "synthesis": {key: [] for key in ("agreements", "disagreements", "unsupported_conclusions", "missing_context", "caveats")},
        "source_independence": {"organizational_independence_verified": False},
        "contradiction_analysis": {"verified": False, "winner": None, "semantic_analysis_performed": False},
        "evidence_quality": {"factual_accuracy_verified": False},
    }
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    message = {
        "sender_core": "AI-2", "recipient_core": "AI-3", "status": "acknowledged",
        "payload": {"message_type": "research_ai2_technical_review_result", "claim_key": "capacity",
            "report_sha256": digest, "verified": False,
            "technical_review": {"status": "passed", "errors": [], "verified": False}},
    }
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: message if message_id == "ai2-review-1" else None)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    response = client.post(
        "/internal/research/claims/capacity/finalize-reviewed-report",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={"report": report, "technical_review_message_ids": ["ai2-review-1"]},
    )
    assert response.status_code == 200
    final = response.json()["final_report"]
    assert final["overall_status"] == "ready_for_human_review"
    assert final["verified"] is False
    assert final["factual_accuracy_verified"] is False


def test_ai3_finalization_rejects_unacknowledged_or_wrong_report_review(client, monkeypatch):
    import hashlib
    import json
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-secret")
    report = {"claim_key": "capacity", "verified": False}
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    message = {"sender_core": "AI-2", "recipient_core": "AI-3", "status": "pending",
        "payload": {"message_type": "research_ai2_technical_review_result", "claim_key": "capacity",
            "report_sha256": digest, "verified": False,
            "technical_review": {"status": "passed", "verified": False}}}
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: message)
    response = client.post(
        "/internal/research/claims/capacity/finalize-reviewed-report",
        headers={"Authorization": "Bearer ai-three-secret"},
        json={"report": report, "technical_review_message_ids": ["ai2-review-1"]},
    )
    assert response.status_code == 422



def test_consensus_requires_majority_and_reports_exact_decision_only():
    from app.consensus import evaluate_ballots
    result = evaluate_ballots([
        {"core": "AI-1", "decision": "APPROVE"},
        {"core": "AI-2", "decision": "approve"},
        {"core": "AI-3", "decision": "reject"},
    ])
    assert result["status"] == "consensus"
    assert result["decision"] == "APPROVE"
    assert result["votes_for_decision"] == 2
    assert result["semantic_agreement_assessed"] is False
    tie = evaluate_ballots([
        {"core": "AI-1", "decision": "approve"},
        {"core": "AI-2", "decision": "reject"},
    ])
    assert tie["status"] == "no_consensus"
    assert tie["decision"] is None


def test_consensus_rejects_duplicate_core_ballots():
    from app.consensus import evaluate_ballots
    import pytest
    with pytest.raises(ValueError):
        evaluate_ballots([
            {"core": "AI-1", "decision": "yes"},
            {"core": "AI-1", "decision": "no"},
        ])


def test_core_can_submit_idempotent_consensus_ballot(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    saved = {}
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: saved.get(message_id))
    def create(**kwargs):
        item = {"message_id": kwargs["message_id"], "sender_core": kwargs["sender_core"],
                "recipient_core": kwargs["recipient_core"], "payload": kwargs["payload"], "status": "pending"}
        saved[kwargs["message_id"]] = item
        return item
    monkeypatch.setattr(storage, "create_core_message", create)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    headers = {"Authorization": "Bearer ai-two-secret"}
    url = "/internal/consensus/release-42/ballots"
    first = client.post(url, headers=headers, json={"decision": "approve", "rationale": "Tests pass"})
    second = client.post(url, headers=headers, json={"decision": "approve", "rationale": "Tests pass"})
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["message"]["recipient_core"] == "AI-1"
    assert second.json()["idempotent"] is True


def test_consensus_evaluation_requires_acknowledged_ballots(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: {
        "sender_core": "AI-2", "recipient_core": "AI-1", "status": "pending",
        "payload": {"message_type": "consensus_ballot", "decision_id": "release-42",
                    "decision": "approve", "verified": False},
    })
    response = client.post(
        "/internal/consensus/release-42/evaluate",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"ballot_message_ids": ["ballot-1", "ballot-2"]},
    )
    assert response.status_code == 409



def test_consensus_evaluation_is_persisted_and_idempotent(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    messages = {
        "ballot-a": {"sender_core": "AI-1", "recipient_core": "AI-2", "status": "acknowledged",
            "payload": {"message_type": "consensus_ballot", "decision_id": "release-99",
                        "decision": "approve", "verified": False}},
        "ballot-b": {"sender_core": "AI-2", "recipient_core": "AI-1", "status": "acknowledged",
            "payload": {"message_type": "consensus_ballot", "decision_id": "release-99",
                        "decision": "APPROVE", "verified": False}},
    }
    monkeypatch.setattr(storage, "get_core_message", lambda message_id: messages.get(message_id))
    saved = {}
    def persist(evaluation_id, decision_id, ballot_message_ids, result):
        item = saved.get(evaluation_id)
        created = item is None
        if created:
            item = {"evaluation_id": evaluation_id, "decision_id": decision_id,
                    "ballot_message_ids": ballot_message_ids, "consensus": result,
                    "created_at": "2026-12-24T00:00:00Z"}
            saved[evaluation_id] = item
        return item, created
    monkeypatch.setattr(storage, "save_consensus_evaluation", persist)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    response = client.post(
        "/internal/consensus/release-99/evaluate",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"ballot_message_ids": ["ballot-a", "ballot-b"]},
    )
    again = client.post(
        "/internal/consensus/release-99/evaluate",
        headers={"Authorization": "Bearer ai-one-secret"},
        json={"ballot_message_ids": ["ballot-b", "ballot-a"]},
    )
    assert response.status_code == 200
    assert again.status_code == 200
    assert response.json()["evaluation_id"] == again.json()["evaluation_id"]
    assert again.json()["idempotent"] is True


def test_decision_outcome_review_requires_admin_and_known_evaluation(client, monkeypatch):
    monkeypatch.setenv("CEZEL_API_TOKEN", "admin-secret")
    monkeypatch.setattr(storage, "list_consensus_evaluations", lambda decision_id, limit=50: [
        {"evaluation_id": "eval-1"}
    ])
    saved = {}
    def create(review_id, evaluation_id, outcome, summary, reviewer_scope):
        saved.update(review_id=review_id, evaluation_id=evaluation_id, outcome=outcome,
                     summary=summary, reviewer_scope=reviewer_scope)
        return dict(saved)
    monkeypatch.setattr(storage, "create_decision_review", create)
    monkeypatch.setattr(storage, "record_audit_event", lambda *args: None)
    denied = client.post(
        "/internal/consensus/decision-1/history/eval-1/reviews",
        json={"outcome": "successful", "summary": "Outcome confirmed."},
    )
    assert denied.status_code == 401
    response = client.post(
        "/internal/consensus/decision-1/history/eval-1/reviews",
        headers={"Authorization": "Bearer admin-secret"},
        json={"outcome": "successful", "summary": "Outcome confirmed."},
    )
    assert response.status_code == 200
    assert response.json()["review"]["outcome"] == "successful"
    assert response.json()["factual_accuracy_verified"] is False


def test_decision_outcome_review_rejects_unknown_evaluation(client, monkeypatch):
    monkeypatch.setenv("CEZEL_API_TOKEN", "admin-secret")
    monkeypatch.setattr(storage, "list_consensus_evaluations", lambda *args: [])
    response = client.post(
        "/internal/consensus/decision-1/history/missing/reviews",
        headers={"Authorization": "Bearer admin-secret"},
        json={"outcome": "successful", "summary": "Outcome confirmed."},
    )
    assert response.status_code == 404



def test_decision_outcome_summary_counts_human_reviews(client, monkeypatch):
    monkeypatch.setenv("CEZEL_API_TOKEN", "admin-secret")
    monkeypatch.setattr(storage, "list_consensus_evaluations", lambda *args: [
        {"evaluation_id": "eval-1"}, {"evaluation_id": "eval-2"}
    ])
    def reviews(evaluation_id):
        if evaluation_id == "eval-1":
            return [{"outcome": "successful"}, {"outcome": "mixed"}]
        return [{"outcome": "unknown"}]
    monkeypatch.setattr(storage, "list_decision_reviews", reviews)
    response = client.get(
        "/internal/consensus/decision-1/outcome-summary",
        headers={"Authorization": "Bearer admin-secret"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["evaluation_count"] == 2
    assert body["reviewed_evaluation_count"] == 2
    assert body["review_count"] == 3
    assert body["outcome_counts"] == {
        "successful": 1, "unsuccessful": 0, "mixed": 1, "unknown": 1
    }
    assert body["factual_accuracy_verified"] is False


def test_decision_outcome_summary_requires_admin(client, monkeypatch):
    monkeypatch.setenv("CEZEL_API_TOKEN", "admin-secret")
    response = client.get("/internal/consensus/decision-1/outcome-summary")
    assert response.status_code == 401


def test_knowledge_graph_creates_nodes_edges_and_reads_one_hop(client):
    a=client.post("/internal/knowledge/nodes",headers=auth(),json={
        "node_type":"decision","label":"Release decision","external_ref":"release-7"})
    b=client.post("/internal/knowledge/nodes",headers=auth(),json={
        "node_type":"evidence","label":"Evidence record","external_ref":"evidence-9"})
    assert a.status_code==200 and b.status_code==200
    source=a.json()["node"]["node_id"]; target=b.json()["node"]["node_id"]
    edge=client.post("/internal/knowledge/edges",headers=auth(),json={
        "source_node_id":source,"target_node_id":target,"relation_type":"references"})
    assert edge.status_code==200
    graph=client.get(f"/internal/knowledge/nodes/{source}/neighborhood",headers=auth())
    assert graph.status_code==200
    assert graph.json()["outgoing"][0]["node"]["node_id"]==target
    assert graph.json()["traversal_depth"]==1


def test_knowledge_graph_rejects_duplicates_self_edges_and_unauthorized_access(client):
    payload={"node_type":"decision","label":"Decision","external_ref":"same-ref"}
    created=client.post("/internal/knowledge/nodes",headers=auth(),json=payload)
    duplicate=client.post("/internal/knowledge/nodes",headers=auth(),json=payload)
    assert created.status_code==200 and duplicate.status_code==409
    node_id=created.json()["node"]["node_id"]
    self_edge=client.post("/internal/knowledge/edges",headers=auth(),json={
        "source_node_id":node_id,"target_node_id":node_id,"relation_type":"references"})
    denied=client.get(f"/internal/knowledge/nodes/{node_id}/neighborhood")
    assert self_edge.status_code==422 and denied.status_code==401


def test_knowledge_graph_rejects_missing_nodes_and_oversized_metadata(client):
    missing=client.post("/internal/knowledge/edges",headers=auth(),json={
        "source_node_id":"missing-a","target_node_id":"missing-b","relation_type":"supports"})
    oversized=client.post("/internal/knowledge/nodes",headers=auth(),json={
        "node_type":"evidence","label":"Large metadata","metadata":{"blob":"x"*9000}})
    assert missing.status_code==404
    assert oversized.status_code==413


def test_knowledge_sync_research_evidence_is_idempotent(client, monkeypatch):
    evidence = {
        "evidence_id": "ev-sync-1", "title": "Example source", "publisher": "Publisher",
        "canonical_url": "https://example.com/a", "content_sha256": "a" * 64,
        "claim_evidence": [
            {"claim_key": "claim one", "support_status": "textual_value_match"},
            {"claim_key": "claim two", "support_status": "unassessed"},
        ],
    }
    monkeypatch.setattr(storage, "get_research_evidence", lambda _id: evidence)
    first = client.post("/internal/knowledge/sync/research-evidence/ev-sync-1", headers=auth())
    second = client.post("/internal/knowledge/sync/research-evidence/ev-sync-1", headers=auth())
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["created_nodes"] == 3
    assert first.json()["created_edges"] == 2
    assert second.json()["idempotent"] is True
    graph = client.get(f"/internal/knowledge/nodes/{first.json()['evidence_node_id']}/neighborhood", headers=auth())
    assert len(graph.json()["outgoing"]) == 2


def test_knowledge_sync_consensus_history_is_idempotent(client, monkeypatch):
    evaluations = [
        {"evaluation_id": "eval-sync-1", "consensus": {"status": "consensus", "votes": 3}},
        {"evaluation_id": "eval-sync-2", "consensus": {"status": "no_consensus", "votes": 2}},
    ]
    monkeypatch.setattr(storage, "list_consensus_evaluations", lambda _id, _limit: evaluations)
    first = client.post("/internal/knowledge/sync/consensus/decision-1", headers=auth())
    second = client.post("/internal/knowledge/sync/consensus/decision-1", headers=auth())
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["created_nodes"] == 3
    assert first.json()["created_edges"] == 2
    assert second.json()["idempotent"] is True


def test_knowledge_sync_rejects_missing_research_evidence(client, monkeypatch):
    monkeypatch.setattr(storage, "get_research_evidence", lambda _id: None)
    response = client.post("/internal/knowledge/sync/research-evidence/not-found", headers=auth())
    assert response.status_code == 404


def test_knowledge_graph_multi_hop_traversal(client):
    nodes = []
    for kind, ref in [("decision", "walk-decision"), ("consensus_evaluation", "walk-eval"),
                      ("evidence", "walk-evidence"), ("research_claim", "walk-claim")]:
        response = client.post("/internal/knowledge/nodes", headers=auth(),
                               json={"node_type": kind, "label": ref, "external_ref": ref})
        assert response.status_code == 200
        nodes.append(response.json()["node"]["node_id"])
    for source, target, relation in [
        (nodes[0], nodes[1], "produced"),
        (nodes[1], nodes[2], "references"),
        (nodes[2], nodes[3], "supports"),
    ]:
        response = client.post("/internal/knowledge/edges", headers=auth(),
                               json={"source_node_id": source, "target_node_id": target,
                                     "relation_type": relation})
        assert response.status_code == 200
    result = client.get(f"/internal/knowledge/nodes/{nodes[0]}/traverse?depth=2", headers=auth())
    assert result.status_code == 200
    body = result.json()
    assert len(body["nodes"]) == 3
    assert len(body["edges"]) == 2
    assert [node["depth"] for node in body["nodes"]] == [0, 1, 2]
    assert body["truncated"] is False


def test_knowledge_graph_traversal_bounds_and_missing_node(client):
    invalid = client.get("/internal/knowledge/nodes/missing/traverse?depth=6", headers=auth())
    assert invalid.status_code == 422
    missing = client.get("/internal/knowledge/nodes/missing/traverse", headers=auth())
    assert missing.status_code == 404


def test_knowledge_graph_finds_shortest_path(client):
    ids = []
    for kind, ref in [("decision", "path-start"), ("evidence", "path-middle"),
                      ("research_claim", "path-target"), ("task", "path-detour")]:
        response = client.post("/internal/knowledge/nodes", headers=auth(),
                               json={"node_type": kind, "label": ref, "external_ref": ref})
        assert response.status_code == 200
        ids.append(response.json()["node"]["node_id"])
    for source, target, relation in [
        (ids[0], ids[1], "references"), (ids[1], ids[2], "supports"),
        (ids[0], ids[3], "references"), (ids[3], ids[2], "references"),
    ]:
        response = client.post("/internal/knowledge/edges", headers=auth(),
                               json={"source_node_id": source, "target_node_id": target,
                                     "relation_type": relation})
        assert response.status_code == 200
    response = client.get(f"/internal/knowledge/path?start_node_id={ids[0]}&target_node_id={ids[2]}",
                          headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["found"] is True
    assert body["path_length"] == 2
    path_ids = [node["node_id"] for node in body["nodes"]]
    assert path_ids[0] == ids[0]
    assert path_ids[-1] == ids[2]
    assert path_ids[1] in {ids[1], ids[3]}
    assert len(body["edges"]) == 2
    for index, edge in enumerate(body["edges"]):
        assert {edge["source_node_id"], edge["target_node_id"]} == {
            path_ids[index], path_ids[index + 1]
        }



def test_knowledge_graph_conflict_summary_reports_recorded_relations(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Test claim", "external_ref": "conflict-claim"
    }).json()["node"]["node_id"]
    evidence_ids = []
    for ref in ("conflict-support", "conflict-contradiction"):
        evidence_ids.append(client.post("/internal/knowledge/nodes", headers=auth(), json={
            "node_type": "evidence", "label": ref, "external_ref": ref
        }).json()["node"]["node_id"])
    for evidence_id, relation in zip(evidence_ids, ("supports", "contradicts")):
        response = client.post("/internal/knowledge/edges", headers=auth(), json={
            "source_node_id": evidence_id, "target_node_id": claim, "relation_type": relation
        })
        assert response.status_code == 200
    response = client.get(f"/internal/knowledge/nodes/{claim}/conflict-summary", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recorded_conflict"
    assert body["support_count"] == 1
    assert body["contradiction_count"] == 1
    assert body["supporting_edges"][0]["related_node"]["node_id"] == evidence_ids[0]
    assert body["contradicting_edges"][0]["related_node"]["node_id"] == evidence_ids[1]
    assert body["semantic_analysis_performed"] is False
    assert body["factual_accuracy_verified"] is False


def test_knowledge_graph_conflict_summary_limits_and_node_type(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Empty claim", "external_ref": "empty-conflict-claim"
    }).json()["node"]["node_id"]
    decision = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "decision", "label": "Not a claim", "external_ref": "not-a-claim"
    }).json()["node"]["node_id"]
    assert client.get(f"/internal/knowledge/nodes/{claim}/conflict-summary?limit=101",
                      headers=auth()).status_code == 422
    assert client.get(f"/internal/knowledge/nodes/{decision}/conflict-summary",
                      headers=auth()).status_code == 422
    assert client.get("/internal/knowledge/nodes/missing/conflict-summary",
                      headers=auth()).status_code == 404


def test_knowledge_conflict_review_dispatch_and_core_inboxes(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-review")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-review")
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "ai-three-review")
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Reviewable claim", "external_ref": "reviewable-claim"
    }).json()["node"]["node_id"]
    sources = []
    for ref in ("review-source-a", "review-source-b"):
        sources.append(client.post("/internal/knowledge/nodes", headers=auth(), json={
            "node_type": "evidence", "label": ref, "external_ref": ref
        }).json()["node"]["node_id"])
    for source, relation in zip(sources, ("supports", "contradicts")):
        assert client.post("/internal/knowledge/edges", headers=auth(), json={
            "source_node_id": source, "target_node_id": claim, "relation_type": relation
        }).status_code == 200
    dispatched = client.post(f"/internal/knowledge/nodes/{claim}/review-requests", headers=auth())
    assert dispatched.status_code == 200
    body = dispatched.json()
    assert body["request_count"] == 3 and body["created_count"] == 3
    assert body["model_called"] is False
    assert {r["assigned_core"] for r in body["requests"]} == {"AI-1", "AI-2", "AI-3"}
    repeated = client.post(f"/internal/knowledge/nodes/{claim}/review-requests", headers=auth())
    assert repeated.status_code == 200 and repeated.json()["created_count"] == 0
    assert client.get("/internal/knowledge/review-inbox/AI-1").status_code == 401
    inbox = client.get("/internal/knowledge/review-inbox/AI-1",
                       headers={"Authorization": "Bearer ai-one-review"})
    assert inbox.status_code == 200 and inbox.json()["count"] == 1
    request_id = inbox.json()["requests"][0]["request_id"]
    ack = client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/ack",
                      headers={"Authorization": "Bearer ai-one-review"})
    assert ack.status_code == 200 and ack.json()["acknowledged"] is True
    empty = client.get("/internal/knowledge/review-inbox/AI-1",
                       headers={"Authorization": "Bearer ai-one-review"})
    assert empty.json()["count"] == 0


def test_knowledge_conflict_review_dispatch_requires_recorded_conflict(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "No conflict", "external_ref": "no-conflict-claim"
    }).json()["node"]["node_id"]
    assert client.post(f"/internal/knowledge/nodes/{claim}/review-requests",
                       headers=auth()).status_code == 409

def test_knowledge_graph_path_unreachable_and_validation(client):
    first = client.post("/internal/knowledge/nodes", headers=auth(),
                        json={"node_type": "decision", "label": "isolated A", "external_ref": "isolated-a"})
    second = client.post("/internal/knowledge/nodes", headers=auth(),
                         json={"node_type": "task", "label": "isolated B", "external_ref": "isolated-b"})
    a, b = first.json()["node"]["node_id"], second.json()["node"]["node_id"]
    response = client.get(f"/internal/knowledge/path?start_node_id={a}&target_node_id={b}", headers=auth())
    assert response.status_code == 200 and response.json()["found"] is False
    invalid = client.get(f"/internal/knowledge/path?start_node_id={a}&target_node_id={b}&max_depth=11",
                         headers=auth())
    assert invalid.status_code == 422



def test_knowledge_review_results_require_ack_and_are_core_scoped(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-review")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-review")
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Review result claim", "external_ref": "review-result-claim"
    }).json()["node"]["node_id"]
    sources = []
    for ref in ("result-source-a", "result-source-b"):
        sources.append(client.post("/internal/knowledge/nodes", headers=auth(), json={
            "node_type": "evidence", "label": ref, "external_ref": ref
        }).json()["node"]["node_id"])
    for source, relation in zip(sources, ("supports", "contradicts")):
        client.post("/internal/knowledge/edges", headers=auth(), json={
            "source_node_id": source, "target_node_id": claim, "relation_type": relation
        })
    dispatch = client.post(f"/internal/knowledge/nodes/{claim}/review-requests", headers=auth())
    request_id = next(x["request_id"] for x in dispatch.json()["requests"] if x["assigned_core"] == "AI-1")
    headers = {"Authorization": "Bearer ai-one-review"}
    payload = {"summary": "Structure appears consistent.", "agreements": ["Scope identified"],
               "disagreements": [], "missing_context": ["Publication date"],
               "caveats": ["No factual verification"], "confidence": 0.7,
               "factual_accuracy_verified": False}
    early = client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/result", headers=headers, json=payload)
    assert early.status_code == 409
    ack = client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/ack", headers=headers)
    assert ack.status_code == 200
    submitted = client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/result", headers=headers, json=payload)
    assert submitted.status_code == 200 and submitted.json()["created"] is True
    repeated = client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/result", headers=headers, json=payload)
    assert repeated.status_code == 200 and repeated.json()["idempotent"] is True
    wrong = client.post(f"/internal/knowledge/review-inbox/AI-2/{request_id}/result",
                        headers={"Authorization": "Bearer ai-two-review"}, json=payload)
    assert wrong.status_code == 409
    report = client.get(f"/internal/knowledge/nodes/{claim}/review-results", headers=auth())
    assert report.status_code == 200 and report.json()["result_count"] == 1
    assert report.json()["all_cores_submitted"] is False
    assert report.json()["factual_accuracy_verified"] is False



def test_knowledge_review_synthesis_groups_exact_feedback_and_reports_coverage(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "synth-ai1")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "synth-ai2")
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "synth-ai3")
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Synthesis claim", "external_ref": "synthesis-claim"
    }).json()["node"]["node_id"]
    source_ids = []
    for ref, relation in (("synth-source-a", "supports"), ("synth-source-b", "contradicts")):
        source = client.post("/internal/knowledge/nodes", headers=auth(), json={
            "node_type": "evidence", "label": ref, "external_ref": ref
        }).json()["node"]["node_id"]
        source_ids.append(source)
        client.post("/internal/knowledge/edges", headers=auth(), json={
            "source_node_id": source, "target_node_id": claim, "relation_type": relation
        })
    dispatch = client.post(f"/internal/knowledge/nodes/{claim}/review-requests", headers=auth())
    for core in ("AI-1", "AI-2", "AI-3"):
        token = f"synth-{core.lower().replace('-', '')}"
        headers = {"Authorization": f"Bearer {token}"}
        request_id = next(x["request_id"] for x in dispatch.json()["requests"] if x["assigned_core"] == core)
        assert client.post(f"/internal/knowledge/review-inbox/{core}/{request_id}/ack", headers=headers).status_code == 200
        payload = {
            "summary": f"{core} review", "agreements": ["Claim scope is unclear"],
            "disagreements": ["Sources conflict"] if core != "AI-2" else [],
            "missing_context": ["Publication date"], "caveats": ["No truth verification"],
            "confidence": 0.6, "factual_accuracy_verified": False
        }
        assert client.post(f"/internal/knowledge/review-inbox/{core}/{request_id}/result",
                           headers=headers, json=payload).status_code == 200
    response = client.get(f"/internal/knowledge/nodes/{claim}/review-synthesis", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["review_count"] == 3
    assert body["core_coverage"] == ["AI-1", "AI-2", "AI-3"]
    assert body["all_cores_submitted"] is True
    assert body["agreements"][0]["text"] == "Claim scope is unclear"
    assert body["agreements"][0]["count"] == 3
    assert body["disagreements"][0]["count"] == 2
    assert body["average_confidence"] == 0.6
    assert body["semantic_consensus_assessed"] is False
    assert body["factual_accuracy_verified"] is False


def test_knowledge_review_synthesis_returns_partial_when_reviews_missing(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Partial synthesis", "external_ref": "partial-synthesis"
    }).json()["node"]["node_id"]
    response = client.get(f"/internal/knowledge/nodes/{claim}/review-synthesis", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["review_count"] == 0
    assert body["all_cores_submitted"] is False
    assert body["status"] == "awaiting_reviews"



def test_knowledge_review_synthesis_snapshots_are_immutable_and_idempotent(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "snap-ai1")
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Snapshot claim", "external_ref": "snapshot-claim"
    }).json()["node"]["node_id"]
    source = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "evidence", "label": "Snapshot evidence", "external_ref": "snapshot-evidence"
    }).json()["node"]["node_id"]
    client.post("/internal/knowledge/edges", headers=auth(), json={
        "source_node_id": source, "target_node_id": claim, "relation_type": "supports"
    })
    contradicting_source = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "evidence", "label": "Contradicting evidence", "external_ref": "snapshot-contradicting-evidence"
    }).json()["node"]["node_id"]
    client.post("/internal/knowledge/edges", headers=auth(), json={
        "source_node_id": contradicting_source, "target_node_id": claim, "relation_type": "contradicts"
    })
    dispatch = client.post(f"/internal/knowledge/nodes/{claim}/review-requests", headers=auth())
    request_id = next(x["request_id"] for x in dispatch.json()["requests"] if x["assigned_core"] == "AI-1")
    headers = {"Authorization": "Bearer snap-ai1"}
    assert client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/ack", headers=headers).status_code == 200
    payload = {"summary": "Review one", "agreements": ["Evidence is traceable"],
               "disagreements": [], "missing_context": [], "caveats": [],
               "confidence": 0.5, "factual_accuracy_verified": False}
    assert client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/result",
                       headers=headers, json=payload).status_code == 200
    url = f"/internal/knowledge/nodes/{claim}/review-synthesis/snapshots"
    first = client.post(url, headers=auth())
    second = client.post(url, headers=auth())
    assert first.status_code == 200 and first.json()["created"] is True
    assert second.status_code == 200 and second.json()["idempotent"] is True
    first_id = first.json()["snapshot"]["snapshot_id"]
    payload["summary"] = "Updated review is not allowed"
    rejected = client.post(f"/internal/knowledge/review-inbox/AI-1/{request_id}/result",
                           headers=headers, json=payload)
    assert rejected.status_code == 409
    history = client.get(f"/internal/knowledge/nodes/{claim}/review-synthesis/history", headers=auth())
    assert history.status_code == 200
    assert history.json()["count"] == 1
    assert history.json()["snapshots"][0]["snapshot_id"] == first_id


def test_knowledge_review_synthesis_snapshot_history_validates_limit(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Snapshot limit", "external_ref": "snapshot-limit"
    }).json()["node"]["node_id"]
    response = client.get(
        f"/internal/knowledge/nodes/{claim}/review-synthesis/history?limit=101", headers=auth()
    )
    assert response.status_code == 422



def test_knowledge_review_snapshot_compare_endpoint(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Comparison claim", "external_ref": "comparison-claim"
    }).json()["node"]["node_id"]
    base = {
        "node_id": claim, "status": "awaiting_reviews", "review_count": 1,
        "core_coverage": ["AI-1"], "missing_cores": ["AI-2", "AI-3"],
        "all_cores_submitted": False, "agreements": [{"text": "A", "count": 1}],
        "disagreements": [], "missing_context": [], "caveats": [],
        "average_confidence": 0.5, "semantic_consensus_assessed": False,
        "factual_accuracy_verified": False,
    }
    newer = {**base, "review_count": 2, "core_coverage": ["AI-1", "AI-2"],
             "agreements": [{"text": "A", "count": 2}, {"text": "B", "count": 1}],
             "average_confidence": 0.7}
    storage.save_knowledge_review_synthesis("snapshot-before", claim, "fingerprint-before", base)
    storage.save_knowledge_review_synthesis("snapshot-after", claim, "fingerprint-after", newer)

    response = client.get(
        f"/internal/knowledge/nodes/{claim}/review-synthesis/compare",
        params={"before_snapshot_id": "snapshot-before", "after_snapshot_id": "snapshot-after"},
        headers=auth(),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["review_count"]["delta"] == 1
    assert body["core_coverage"]["added"] == ["AI-2"]
    assert body["feedback"]["agreements"]["added"] == [{"text": "B", "count": 1}]
    assert body["feedback"]["agreements"]["count_changed"] == [
        {"text": "A", "before": 1, "after": 2}
    ]
    missing = client.get(
        f"/internal/knowledge/nodes/{claim}/review-synthesis/compare",
        params={"before_snapshot_id": "missing", "after_snapshot_id": "snapshot-after"},
        headers=auth(),
    )
    assert missing.status_code == 404

def test_knowledge_review_snapshot_trend_endpoint(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Trend claim", "external_ref": "trend-claim"
    }).json()["node"]["node_id"]
    first = {
        "node_id": claim, "status": "awaiting_reviews", "review_count": 1,
        "core_coverage": ["AI-1"], "missing_cores": ["AI-2", "AI-3"],
        "all_cores_submitted": False, "agreements": [], "disagreements": [],
        "missing_context": [], "caveats": [], "average_confidence": 0.4,
        "semantic_consensus_assessed": False, "factual_accuracy_verified": False,
    }
    second = {**first, "review_count": 2, "core_coverage": ["AI-1", "AI-2"],
              "average_confidence": 0.7, "agreements": [{"text": "A", "count": 1}]}
    storage.save_knowledge_review_synthesis("a-trend-old", claim, "trend-fp-old", first)
    storage.save_knowledge_review_synthesis("z-trend-new", claim, "trend-fp-new", second)
    response = client.get(
        f"/internal/knowledge/nodes/{claim}/review-synthesis/trend",
        headers=auth(),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert body["chronological"] is True
    assert body["points"][-1]["review_count"] == 2
    assert body["points"][-1]["agreement_items"] == 1
    assert body["points"][0]["change_from_previous"] is None
    change = body["points"][-1]["change_from_previous"]
    assert change["metric_deltas"]["review_count"] == 1
    assert change["core_coverage_added"] == ["AI-2"]
    assert change["average_confidence_delta"] == pytest.approx(0.3)
    assert body["change_analysis"] == "adjacent_snapshot_structural_deltas"
    assert body["factual_accuracy_verified"] is False
    invalid = client.get(
        f"/internal/knowledge/nodes/{claim}/review-synthesis/trend?limit=1",
        headers=auth(),
    )
    assert invalid.status_code == 422



def test_knowledge_review_snapshot_integrity_detects_content_changes(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Integrity claim", "external_ref": "integrity-claim"
    }).json()["node"]["node_id"]
    result = {
        "node_id": claim, "status": "awaiting_reviews", "review_count": 1,
        "core_coverage": ["AI-1"], "missing_cores": ["AI-2", "AI-3"],
        "all_cores_submitted": False, "agreements": [{"text": "A", "count": 1}],
        "disagreements": [], "missing_context": [], "caveats": [],
        "average_confidence": 0.5, "semantic_consensus_assessed": False,
        "factual_accuracy_verified": False,
    }
    snapshot_id = "integrity-snapshot-id"
    storage.save_knowledge_review_synthesis(snapshot_id, claim, "integrity-source-fingerprint", result)
    url = f"/internal/knowledge/nodes/{claim}/review-synthesis/snapshots/{snapshot_id}/integrity"
    response = client.get(url, headers=auth())
    assert response.status_code == 200
    assert response.json()["content_intact"] is True
    assert response.json()["integrity_status"] == "modified"
    assert response.json()["snapshot_identity_intact"] is False

    with storage.connect() as db:
        storage._execute(
            db,
            "UPDATE knowledge_review_syntheses SET result_json = ? WHERE snapshot_id = ?",
            ('{"tampered":true}', snapshot_id),
        )
    changed = client.get(url, headers=auth())
    assert changed.status_code == 200
    assert changed.json()["content_intact"] is False
    assert changed.json()["integrity_verified"] is False
    assert changed.json()["integrity_status"] == "modified"
    assert changed.json()["factual_accuracy_verified"] is False



def test_knowledge_review_integrity_chain_checkpoint_detects_changes(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Chain claim", "external_ref": "chain-claim"
    }).json()["node"]["node_id"]
    first_result = {
        "node_id": claim, "status": "awaiting_reviews", "review_count": 1,
        "core_coverage": ["AI-1"], "missing_cores": ["AI-2", "AI-3"],
        "all_cores_submitted": False, "agreements": [{"text": "A", "count": 1}],
        "disagreements": [], "missing_context": [], "caveats": [],
        "average_confidence": 0.5, "semantic_consensus_assessed": False,
        "factual_accuracy_verified": False,
    }
    second_result = {**first_result, "review_count": 2, "core_coverage": ["AI-1", "AI-2"]}
    storage.save_knowledge_review_synthesis(
        str(uuid.uuid5(uuid.NAMESPACE_URL, f"cezel-review-snapshot:{claim}:source-one")),
        claim, "source-one", first_result,
    )
    storage.save_knowledge_review_synthesis(
        str(uuid.uuid5(uuid.NAMESPACE_URL, f"cezel-review-snapshot:{claim}:source-two")),
        claim, "source-two", second_result,
    )
    url = f"/internal/knowledge/nodes/{claim}/review-synthesis/integrity-chain"
    response = client.get(url, headers=auth())
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 2
    assert payload["chain_status"] == "intact"
    assert payload["integrity_verified"] is True
    assert payload["checkpoint_status"] == "not_provided"
    assert len(payload["chain_root"]) == 64

    checkpoint = payload["chain_root"]
    verified = client.get(url, headers=auth(), params={"expected_root": checkpoint})
    assert verified.json()["checkpoint_matches"] is True
    assert verified.json()["checkpoint_status"] == "matches"

    with storage.connect() as db:
        storage._execute(
            db,
            "UPDATE knowledge_review_syntheses SET result_json = ? WHERE node_id = ? AND source_fingerprint = ?",
            ('{"changed":true}', claim, "source-one"),
        )
    changed = client.get(url, headers=auth(), params={"expected_root": checkpoint})
    assert changed.status_code == 200
    assert changed.json()["chain_status"] == "modified"
    assert changed.json()["integrity_verified"] is False
    assert changed.json()["checkpoint_matches"] is False
    assert changed.json()["checkpoint_status"] == "mismatch"
    assert changed.json()["factual_accuracy_verified"] is False


def test_knowledge_review_integrity_chain_validates_parameters(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Chain validation", "external_ref": "chain-validation"
    }).json()["node"]["node_id"]
    url = f"/internal/knowledge/nodes/{claim}/review-synthesis/integrity-chain"
    assert client.get(url, headers=auth(), params={"limit": 101}).status_code == 422
    assert client.get(url, headers=auth(), params={"expected_root": "not-a-hash"}).status_code == 422



def test_knowledge_review_integrity_report_exports_verifiable_snapshot(client):
    claim = client.post("/internal/knowledge/nodes", headers=auth(), json={
        "node_type": "research_claim", "label": "Export claim", "external_ref": "export-claim"
    }).json()["node"]["node_id"]
    result = {
        "node_id": claim, "status": "awaiting_reviews", "review_count": 1,
        "core_coverage": ["AI-1"], "missing_cores": ["AI-2", "AI-3"],
        "all_cores_submitted": False, "agreements": [{"text": "A", "count": 1}],
        "disagreements": [], "missing_context": [], "caveats": [],
        "average_confidence": 0.5, "semantic_consensus_assessed": False,
        "factual_accuracy_verified": False,
    }
    snapshot_id = str(uuid.uuid5(
        uuid.NAMESPACE_URL, f"cezel-review-snapshot:{claim}:export-source"
    ))
    storage.save_knowledge_review_synthesis(
        snapshot_id, claim, "export-source", result
    )
    url = f"/internal/knowledge/nodes/{claim}/review-synthesis/integrity-report"
    response = client.get(url, headers=auth())
    assert response.status_code == 200
    report = response.json()
    assert report["report_schema"] == "cezel.knowledge_review_integrity_report.v1"
    assert report["count"] == 1
    assert report["integrity_verified"] is True
    assert report["records"][0]["result"] == result
    assert len(report["report_fingerprint"]) == 64
    assert client.get(url, headers=auth(), params={"expected_root": report["chain_root"]}).json()["checkpoint_matches"] is True
    assert client.get(url, headers=auth(), params={"limit": 101}).status_code == 422


def test_core_specific_inference_backend_overrides_global_backend(client, monkeypatch):
    import sys
    import types

    global_module = types.ModuleType("test_cezel_global_backend")
    global_module.generate = lambda core, message: {
        "response": f"global:{core}:{message}", "metadata": {"route": "global"}
    }
    core_module = types.ModuleType("test_cezel_ai1_backend")
    core_module.generate = lambda core, message: {
        "response": f"dedicated:{core}:{message}", "metadata": {"route": "dedicated"}
    }
    monkeypatch.setitem(sys.modules, "test_cezel_global_backend", global_module)
    monkeypatch.setitem(sys.modules, "test_cezel_ai1_backend", core_module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_global_backend:generate")
    monkeypatch.setenv("CEZEL_AI_1_INFERENCE_BACKEND", "test_cezel_ai1_backend:generate")

    ai1 = client.post("/internal/chat", headers=auth(), json={"core": "AI-1", "message": "hello"})
    ai2 = client.post("/internal/chat", headers=auth(), json={"core": "AI-2", "message": "hello"})
    assert ai1.status_code == 200
    assert ai1.json()["response"] == "dedicated:AI-1:hello"
    assert ai1.json()["metadata"]["route"] == "dedicated"
    assert ai2.status_code == 200
    assert ai2.json()["response"] == "global:AI-2:hello"
    assert ai2.json()["metadata"]["route"] == "global"


def test_models_reports_inference_readiness_for_each_core(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_ai2_only_backend")
    module.generate = lambda core, message: {"response": "ok"}
    monkeypatch.setitem(sys.modules, "test_cezel_ai2_only_backend", module)
    monkeypatch.setenv("CEZEL_AI_2_INFERENCE_BACKEND", "test_cezel_ai2_only_backend:generate")

    response = client.get("/internal/models", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["inference_by_core"]["AI-1"]["ready"] is False
    assert body["inference_by_core"]["AI-2"]["ready"] is True
    assert body["inference_by_core"]["AI-2"]["source"] == "core_specific"
    assert body["inference_by_core"]["AI-3"]["ready"] is False
    assert body["inference_ready"] is True


def test_inference_unavailable_is_audited_without_message_content(client):
    response = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-3", "message": "private prompt must not enter audit"},
    )
    assert response.status_code == 503
    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert events[0]["event_type"] == "inference.unavailable"
    assert events[0]["core"] == "AI-3"
    assert events[0]["resource_key"]
    assert "private prompt" not in str(events)


def test_core_token_can_only_invoke_its_own_inference_backend(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_core_token_backend")
    module.generate = lambda core, message: {
        "response": f"{core}:{message}", "metadata": {}
    }
    monkeypatch.setitem(sys.modules, "test_cezel_core_token_backend", module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_core_token_backend:generate")
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")

    ai1 = {"Authorization": "Bearer ai-one-secret"}
    own = client.post(
        "/internal/chat", headers=ai1,
        json={"core": "AI-1", "message": "private task"},
    )
    cross_core = client.post(
        "/internal/chat", headers=ai1,
        json={"core": "AI-2", "message": "must be blocked"},
    )
    assert own.status_code == 200
    assert own.json()["response"] == "AI-1:private task"
    assert cross_core.status_code == 401

    events = client.get("/internal/audit", headers=auth()).json()["events"]
    assert events[0]["event_type"] == "inference.completed"
    assert events[0]["actor_scope"] == "AI-1"
    assert events[0]["core"] == "AI-1"
    assert "private task" not in str(events)



def test_core_can_disable_global_inference_fallback(client, monkeypatch):
    import sys
    import types

    module = types.ModuleType("test_cezel_fallback_backend")
    module.generate = lambda core, message: {"response": f"shared:{core}:{message}"}
    monkeypatch.setitem(sys.modules, "test_cezel_fallback_backend", module)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_fallback_backend:generate")
    monkeypatch.setenv("CEZEL_AI_1_ALLOW_GLOBAL_FALLBACK", "false")

    ai1 = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-1", "message": "Hello"},
    )
    ai2 = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-2", "message": "Hello"},
    )

    assert ai1.status_code == 503
    assert ai2.status_code == 200
    statuses = client.get("/internal/models", headers=auth()).json()["inference_by_core"]
    assert statuses["AI-1"]["ready"] is False
    assert statuses["AI-1"]["global_fallback_allowed"] is False
    assert statuses["AI-2"]["ready"] is True
    assert statuses["AI-2"]["source"] == "global_fallback"


def test_core_specific_backend_works_when_global_fallback_is_disabled(client, monkeypatch):
    import sys
    import types

    shared = types.ModuleType("test_cezel_shared_backend")
    shared.generate = lambda core, message: {"response": "shared"}
    dedicated = types.ModuleType("test_cezel_ai1_backend")
    dedicated.generate = lambda core, message: {"response": "dedicated"}
    monkeypatch.setitem(sys.modules, "test_cezel_shared_backend", shared)
    monkeypatch.setitem(sys.modules, "test_cezel_ai1_backend", dedicated)
    monkeypatch.setenv("CEZEL_INFERENCE_BACKEND", "test_cezel_shared_backend:generate")
    monkeypatch.setenv("CEZEL_AI_1_INFERENCE_BACKEND", "test_cezel_ai1_backend:generate")
    monkeypatch.setenv("CEZEL_AI_1_ALLOW_GLOBAL_FALLBACK", "false")

    response = client.post(
        "/internal/chat",
        headers=auth(),
        json={"core": "AI-1", "message": "Hello"},
    )
    assert response.status_code == 200
    assert response.json()["response"] == "dedicated"



def test_models_exposes_backend_fingerprint_without_module_path(client, monkeypatch):
    import hashlib
    import sys
    import types

    spec = "private_backend_module:generate"
    module = types.ModuleType("private_backend_module")
    module.generate = lambda core, message: {"response": "ok"}
    monkeypatch.setitem(sys.modules, "private_backend_module", module)
    monkeypatch.setenv("CEZEL_AI_2_INFERENCE_BACKEND", spec)

    response = client.get("/internal/models", headers=auth())
    assert response.status_code == 200
    status = response.json()["inference_by_core"]["AI-2"]
    assert status["ready"] is True
    assert status["source"] == "core_specific"
    assert status["backend_fingerprint"] == hashlib.sha256(spec.encode()).hexdigest()[:16]
    assert spec not in response.text


def test_orchestrator_dispatch_queues_roots_and_auto_queues_dependents(client):
    planned = client.post(
        "/internal/orchestrator/plan",
        headers=auth(),
        json={"mode": "sequential_review", "objective": "Review a new system design"},
    )
    assert planned.status_code == 200
    body = planned.json()
    plan_id = body["plan_id"]
    tasks = body["tasks"]
    assert len(tasks) >= 2

    dispatched = client.post(
        f"/internal/orchestrator/plans/{plan_id}/dispatch",
        headers=auth(),
    )
    assert dispatched.status_code == 200
    queued_ids = dispatched.json()["queued_task_ids"]
    assert queued_ids == [tasks[0]["task_id"]]
    assert dispatched.json()["tasks"][0]["status"] == "queued_waiting_for_worker"
    assert dispatched.json()["tasks"][1]["status"] == "planned_not_dispatched"

    claim = client.post(
        "/internal/worker/claim",
        headers={"Authorization": "Bearer test-worker-secret"},
        json={"worker_id": "worker-v20"},
    )
    assert claim.status_code == 200
    first_task = claim.json()["task"]
    assert first_task["task_id"] == tasks[0]["task_id"]

    completed = client.post(
        f"/internal/worker/{first_task['task_id']}/complete",
        headers={"Authorization": "Bearer test-worker-secret"},
        json={"worker_id": "worker-v20", "result": {"summary": "done"}},
    )
    assert completed.status_code == 200
    assert tasks[1]["task_id"] in completed.json()["auto_queued_task_ids"]
    refreshed = client.get(
        f"/internal/orchestrator/plans/{plan_id}/result",
        headers=auth(),
    )
    assert refreshed.status_code == 200


def test_orchestrator_dispatch_rejects_unknown_plan(client):
    response = client.post(
        "/internal/orchestrator/plans/not-a-plan/dispatch",
        headers=auth(),
    )
    assert response.status_code == 404


def test_evaluation_history_persists_reports_without_submitted_output(client):
    payload = {
        "summary": "Reviewed calculation",
        "assumptions": ["SI units"],
        "reasoning_steps": ["Convert units", "Apply formula"],
        "claims": {"answer": 42},
        "open_questions": ["Confirm tolerance"],
    }
    created = client.post(
        "/internal/self-evaluation/AI-1/result",
        headers=auth(),
        json=payload,
    )
    assert created.status_code == 200
    body = created.json()
    assert body["evaluation_id"]
    assert body["score"] == 100

    history = client.get("/internal/evaluations/AI-1", headers=auth())
    assert history.status_code == 200
    assert history.json()["count"] == 1
    saved = history.json()["evaluations"][0]
    assert saved["evaluation_id"] == body["evaluation_id"]
    assert saved["evaluation_type"] == "self_evaluation"
    assert saved["score"] == 100
    assert "summary" not in saved["report"]
    assert saved["report"]["score"] == 100

    detail = client.get(
        f"/internal/evaluations/AI-1/{body['evaluation_id']}", headers=auth()
    )
    assert detail.status_code == 200
    assert detail.json()["evaluation"]["evaluation_id"] == body["evaluation_id"]


def test_evaluation_history_is_core_scoped_and_limit_is_bounded(client, monkeypatch):
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "ai-one-secret")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "ai-two-secret")
    denied = client.get("/internal/evaluations/AI-1")
    assert denied.status_code == 401

    wrong_core = client.get(
        "/internal/evaluations/AI-1",
        headers={"Authorization": "Bearer ai-two-secret"},
    )
    # A token belonging to another core is invalid for this route.
    assert wrong_core.status_code == 401

    invalid_limit = client.get(
        "/internal/evaluations/AI-1?limit=101",
        headers={"Authorization": "Bearer ai-one-secret"},
    )
    assert invalid_limit.status_code == 422


def test_adaptive_improvement_is_saved_in_evaluation_history(client):
    payload = {
        "summary": "Incomplete output",
        "assumptions": ["Assumption"],
        "reasoning_steps": ["Step"],
        "claims": {},
        "open_questions": [],
    }
    created = client.post(
        "/internal/adaptive-improvement/AI-1/result",
        headers=auth(),
        json=payload,
    )
    assert created.status_code == 200
    evaluation_id = created.json()["evaluation_id"]
    history = client.get("/internal/evaluations/AI-1", headers=auth())
    assert history.status_code == 200
    assert any(
        item["evaluation_id"] == evaluation_id
        and item["evaluation_type"] == "adaptive_improvement"
        for item in history.json()["evaluations"]
    )

def test_database_migration_status_is_admin_only_and_reports_health(client):
    denied = client.get("/internal/database/migrations")
    assert denied.status_code == 401

    response = client.get("/internal/database/migrations", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["healthy"] is True
    assert body["history_available"] is True
    assert body["current_version"] == 22
    assert body["missing_versions"] == []
    assert body["unexpected_versions"] == []





def test_admin_message_log_shows_pending_and_acknowledged_messages(client):
    pending = client.post(
        "/internal/cores/AI-2/messages",
        headers=auth(),
        json={"sender_core": "AI-1", "task_id": "task-123", "payload": {"message_type": "handoff"}},
    )
    assert pending.status_code == 200
    pending_id = pending.json()["message"]["message_id"]
    acknowledged = client.post(
        f"/internal/cores/AI-2/messages/{pending_id}/ack",
        headers=auth(),
    )
    assert acknowledged.status_code == 200

    second = client.post(
        "/internal/cores/AI-3/messages",
        headers=auth(),
        json={"sender_core": "AI-2", "payload": {"message_type": "review"}},
    )
    assert second.status_code == 200

    response = client.get("/internal/operations/messages?limit=20", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert {message["status"] for message in body["messages"]} == {"pending", "acknowledged"}
    assert {message["message_id"] for message in body["messages"]} == {
        pending_id, second.json()["message"]["message_id"]
    }


def test_admin_message_log_requires_auth_and_bounds_limit(client):
    assert client.get("/internal/operations/messages").status_code == 401
    response = client.get("/internal/operations/messages?limit=201", headers=auth())
    assert response.status_code == 422


def test_retryable_worker_failures_are_requeued_with_a_hard_attempt_limit(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200

    for attempt in range(1, 4):
        claimed = client.post(
            "/internal/worker/claim",
            headers=worker_auth(),
            json={"worker_id": f"retry-worker-{attempt}"},
        )
        assert claimed.status_code == 200
        assert claimed.json()["task"]["task_id"] == task_id
        failed = client.post(
            f"/internal/worker/{task_id}/fail",
            headers=worker_auth(),
            json={
                "worker_id": f"retry-worker-{attempt}",
                "error_message": f"temporary failure {attempt}",
                "retryable": True,
            },
        )
        assert failed.status_code == 200
        expected_status = "queued_waiting_for_worker" if attempt < 3 else "failed"
        assert failed.json()["task"]["status"] == expected_status
        assert failed.json()["retry_scheduled"] is (attempt < 3)

    history = client.get(
        f"/internal/operations/tasks/{task_id}/attempts", headers=auth()
    ).json()["attempts"]
    assert len(history) == 3
    assert [item["outcome"] for item in history] == ["failed", "failed", "failed"]
    assert all(item["finished_at"] for item in history)
    assert client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "retry-worker-extra"},
    ).json()["task"] is None


def test_task_attempt_history_records_worker_failure_and_requires_admin_auth(client):
    task_id = _create_analysis_task(client)
    assert client.post(f"/internal/tasks/{task_id}/queue", headers=auth()).status_code == 200

    claimed = client.post(
        "/internal/worker/claim",
        headers=worker_auth(),
        json={"worker_id": "worker-history"},
    )
    assert claimed.status_code == 200
    failed = client.post(
        f"/internal/worker/{task_id}/fail",
        headers=worker_auth(),
        json={"worker_id": "worker-history", "error_message": "temporary test failure"},
    )
    assert failed.status_code == 200

    url = f"/internal/operations/tasks/{task_id}/attempts"
    assert client.get(url).status_code == 401
    response = client.get(url, headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    attempt = body["attempts"][0]
    assert attempt["attempt_number"] == 1
    assert attempt["worker_id"] == "worker-history"
    assert attempt["outcome"] == "failed"
    assert attempt["error_message"] == "temporary test failure"
    assert attempt["started_at"]
    assert attempt["finished_at"]



def test_core_message_send_is_idempotent_for_client_message_id(client):
    payload = {
        "sender_core": "AI-1",
        "message_id": "client-message-retry-001",
        "task_id": "task-retry-001",
        "payload": {"message_type": "handoff", "value": 7},
    }
    first = client.post(
        "/internal/cores/AI-2/messages", headers=auth(), json=payload
    )
    assert first.status_code == 200
    assert first.json()["replayed"] is False
    message_id = first.json()["message"]["message_id"]

    replay = client.post(
        "/internal/cores/AI-2/messages", headers=auth(), json=payload
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["message"]["message_id"] == message_id

    inbox = client.get(
        "/internal/cores/AI-2/messages",
        headers=auth(),
    )
    assert inbox.status_code == 200
    assert [item["message_id"] for item in inbox.json()["messages"]].count(message_id) == 1


def test_core_message_id_cannot_be_reused_with_different_content(client):
    first = client.post(
        "/internal/cores/AI-2/messages",
        headers=auth(),
        json={
            "sender_core": "AI-1",
            "message_id": "client-message-conflict-001",
            "payload": {"value": "original"},
        },
    )
    assert first.status_code == 200

    conflict = client.post(
        "/internal/cores/AI-2/messages",
        headers=auth(),
        json={
            "sender_core": "AI-1",
            "message_id": "client-message-conflict-001",
            "payload": {"value": "changed"},
        },
    )
    assert conflict.status_code == 409


def test_expired_worker_lease_stops_after_maximum_attempts(client):
    task_id = "lease-limit-" + uuid.uuid4().hex
    storage.create_task(
        task_id, "analysis", "AI-1", "Stop endlessly expired worker leases", [],
        status="queued_waiting_for_worker",
    )

    for attempt in range(1, 4):
        claimed = storage.claim_next_task(f"lease-worker-{attempt}")
        assert claimed is not None and claimed["task_id"] == task_id
        assert claimed["attempt_count"] == attempt
        with storage.connect() as db:
            storage._execute(
                db,
                "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
                ("2000-01-01T00:00:00+00:00", task_id),
            )

    assert storage.claim_next_task("lease-worker-final") is None
    task = storage.get_task(task_id)
    assert task is not None
    assert task["status"] == "failed"
    assert task["finished_at"] is not None
    assert task["lease_expires_at"] is None
    assert task["error_message"] == "Worker lease expired after maximum attempts"

    attempts = storage.list_task_attempts(task_id)
    assert len(attempts) == 3
    assert all(item["outcome"] == "lease_expired" for item in attempts)
    assert all(item["finished_at"] is not None for item in attempts)
