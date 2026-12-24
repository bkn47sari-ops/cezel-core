import json

import httpx
import pytest

from worker.runner import Worker, load_executor


def test_executor_spec_must_be_module_function():
    with pytest.raises(RuntimeError, match="module:function"):
        load_executor("not-a-valid-spec")


def test_worker_claims_and_completes_task_with_executor_result():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, json.loads(request.content or b"{}")))
        if request.url.path == "/internal/worker/claim":
            return httpx.Response(200, json={"task": {"task_id": "task-1", "objective": "test"}})
        if request.url.path.endswith("/complete"):
            return httpx.Response(200, json={"task": {"task_id": "task-1", "status": "completed"}})
        return httpx.Response(200, json={"task": {"task_id": "task-1"}})

    client = httpx.Client(
        base_url="https://cezel.invalid",
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer test-token"},
    )
    worker = Worker(
        "https://cezel.invalid",
        "test-worker",
        "test-token",
        lambda task, cancel_event: {"answer": task["objective"]},
        heartbeat_seconds=60,
        client=client,
    )
    try:
        task = worker.claim()
        assert task["task_id"] == "task-1"
        worker.process(task)
    finally:
        worker.close()
        client.close()

    assert [path for _, path, _ in calls] == [
        "/internal/worker/claim",
        "/internal/worker/task-1/complete",
    ]
    assert calls[-1][2]["result"] == {"answer": "test"}


def test_worker_rejects_non_object_executor_result():
    responses = []

    def handler(request):
        responses.append(request.url.path)
        if request.url.path.endswith("/complete"):
            return httpx.Response(200, json={})
        if request.url.path.endswith("/fail"):
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})

    client = httpx.Client(base_url="https://cezel.invalid", transport=httpx.MockTransport(handler))
    worker = Worker(
        "https://cezel.invalid",
        "test-worker",
        "test-token",
        lambda task, cancel_event: "not-json-object",
        heartbeat_seconds=60,
        client=client,
    )
    try:
        worker.process({"task_id": "task-2"})
    finally:
        worker.close()
        client.close()

    assert responses == [
        "/internal/worker/task-2/fail",
    ]
