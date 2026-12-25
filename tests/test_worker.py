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


def test_worker_marks_network_timeouts_as_retryable():
    payloads = []

    def handler(request):
        payloads.append((request.url.path, json.loads(request.content or b"{}")))
        if request.url.path.endswith("/fail"):
            return httpx.Response(200, json={"task": {"status": "queued_waiting_for_worker"}})
        return httpx.Response(200, json={})

    client = httpx.Client(
        base_url="https://cezel.invalid",
        transport=httpx.MockTransport(handler),
    )

    def executor(task, cancel_event):
        raise httpx.ReadTimeout("temporary upstream timeout")

    worker = Worker(
        "https://cezel.invalid",
        "timeout-worker",
        "test-token",
        executor,
        heartbeat_seconds=60,
        client=client,
    )
    try:
        worker.process({"task_id": "task-timeout"})
    finally:
        worker.close()
        client.close()

    failure = next(body for path, body in payloads if path.endswith("/fail"))
    assert failure["retryable"] is True


def test_worker_marks_programming_errors_as_not_retryable():
    payloads = []

    def handler(request):
        payloads.append((request.url.path, json.loads(request.content or b"{}")))
        if request.url.path.endswith("/fail"):
            return httpx.Response(200, json={"task": {"status": "failed"}})
        return httpx.Response(200, json={})

    client = httpx.Client(
        base_url="https://cezel.invalid",
        transport=httpx.MockTransport(handler),
    )
    worker = Worker(
        "https://cezel.invalid",
        "bug-worker",
        "test-token",
        lambda task, cancel_event: (_ for _ in ()).throw(TypeError("invalid output")),
        heartbeat_seconds=60,
        client=client,
    )
    try:
        worker.process({"task_id": "task-bug"})
    finally:
        worker.close()
        client.close()

    failure = next(body for path, body in payloads if path.endswith("/fail"))
    assert failure["retryable"] is False


def test_worker_acknowledges_cancellation_from_heartbeat():
    import threading

    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json={"cancel_requested": True})
        if request.url.path.endswith("/cancelled"):
            return httpx.Response(200, json={"task": {"status": "cancelled"}})
        return httpx.Response(200, json={})

    client = httpx.Client(base_url="https://cezel.invalid", transport=httpx.MockTransport(handler))
    executor_stopped = threading.Event()

    def executor(task, cancel_event):
        assert cancel_event.wait(1.0)
        executor_stopped.set()
        return {"should_not_be_submitted": True}

    worker = Worker(
        "https://cezel.invalid",
        "test-worker",
        "test-token",
        executor,
        heartbeat_seconds=0.01,
        client=client,
    )
    try:
        worker.process({"task_id": "task-cancel"})
    finally:
        worker.close()
        client.close()

    assert executor_stopped.is_set()
    assert "/internal/worker/task-cancel/cancelled" in paths
    assert "/internal/worker/task-cancel/complete" not in paths
