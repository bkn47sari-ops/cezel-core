"""CEZEL Core cooperative worker runner.

The runner does not include a model. It loads an explicitly configured executor
(module:function) before claiming any task. The executor must accept
(execution_task: dict, cancel_event: threading.Event) and return a JSON object.
"""
from __future__ import annotations

import importlib
import logging
import os
import signal
import threading
import time
from typing import Any, Callable

import httpx

LOG = logging.getLogger("cezel.worker")


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable is missing: {name}")
    return value


def load_executor(spec: str) -> Callable[[dict[str, Any], threading.Event], dict[str, Any]]:
    if ":" not in spec:
        raise RuntimeError("CEZEL_WORKER_EXECUTOR must use module:function format")
    module_name, function_name = spec.split(":", 1)
    if not module_name or not function_name:
        raise RuntimeError("CEZEL_WORKER_EXECUTOR must use module:function format")
    module = importlib.import_module(module_name)
    executor = getattr(module, function_name, None)
    if not callable(executor):
        raise RuntimeError("Configured worker executor is not callable")
    return executor


class Worker:
    def __init__(
        self,
        base_url: str,
        worker_id: str,
        token: str,
        executor: Callable[[dict[str, Any], threading.Event], dict[str, Any]],
        poll_seconds: float = 5.0,
        heartbeat_seconds: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        if poll_seconds <= 0 or heartbeat_seconds <= 0 or heartbeat_seconds >= 120:
            raise ValueError("Poll must be positive and heartbeat must be below the 120s lease")
        self.worker_id = worker_id
        self.executor = executor
        self.poll_seconds = poll_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.client = client or httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(15.0),
        )
        self._owns_client = client is None
        self._stop = threading.Event()

    def close(self) -> None:
        self._stop.set()
        if self._owns_client:
            self.client.close()

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.client.post(path, json=payload)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise RuntimeError("Worker API returned an invalid response")
        return data

    def claim(self) -> dict[str, Any] | None:
        data = self._post("/internal/worker/claim", {"worker_id": self.worker_id})
        return data.get("task")

    def _heartbeat_loop(
        self,
        task_id: str,
        cancel_event: threading.Event,
        heartbeat_failed: threading.Event,
        heartbeat_done: threading.Event,
    ) -> None:
        while not self._stop.is_set() and not heartbeat_done.wait(self.heartbeat_seconds):
            try:
                data = self._post(
                    f"/internal/worker/{task_id}/heartbeat",
                    {"worker_id": self.worker_id},
                )
                if data.get("cancel_requested"):
                    cancel_event.set()
                    return
            except Exception:
                LOG.exception("Heartbeat failed; executor should stop safely")
                heartbeat_failed.set()
                cancel_event.set()
                return

    def process(self, task: dict[str, Any]) -> None:
        task_id = str(task["task_id"])
        cancel_event = threading.Event()
        heartbeat_failed = threading.Event()
        heartbeat_done = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat_loop,
            args=(task_id, cancel_event, heartbeat_failed, heartbeat_done),
            name=f"cezel-heartbeat-{task_id[:8]}",
            daemon=True,
        )
        heartbeat.start()
        try:
            result = self.executor(task, cancel_event)
            if heartbeat_failed.is_set():
                raise RuntimeError("Worker lease heartbeat failed; refusing to submit a result")
            if cancel_event.is_set():
                self._post(
                    f"/internal/worker/{task_id}/cancelled",
                    {"worker_id": self.worker_id},
                )
                LOG.info("Task %s cancellation acknowledged", task_id)
                return
            if not isinstance(result, dict):
                raise TypeError("Worker executor must return a JSON object")
            self._post(
                f"/internal/worker/{task_id}/complete",
                {"worker_id": self.worker_id, "result": result},
            )
            LOG.info("Task %s completed", task_id)
        except Exception as exc:
            if cancel_event.is_set() and not heartbeat_failed.is_set():
                try:
                    self._post(
                        f"/internal/worker/{task_id}/cancelled",
                        {"worker_id": self.worker_id},
                    )
                    LOG.info("Task %s cancellation acknowledged after executor stopped", task_id)
                    return
                except Exception:
                    LOG.exception("Could not acknowledge task cancellation")
            if not heartbeat_failed.is_set():
                try:
                    self._post(
                        f"/internal/worker/{task_id}/fail",
                        {
                            "worker_id": self.worker_id,
                            "error_message": str(exc)[:4000] or exc.__class__.__name__,
                            "retryable": isinstance(
                                exc,
                                (
                                    httpx.TimeoutException,
                                    httpx.ConnectError,
                                    httpx.ReadError,
                                    httpx.RemoteProtocolError,
                                ),
                            ),
                        },
                    )
                except Exception:
                    LOG.exception("Could not report task failure")
            LOG.exception("Task %s did not complete", task_id)
        finally:
            self._stop_heartbeat(heartbeat, heartbeat_done)

    @staticmethod
    def _stop_heartbeat(heartbeat: threading.Thread, heartbeat_done: threading.Event) -> None:
        heartbeat_done.set()
        heartbeat.join(timeout=2.0)

    def run(self, once: bool = False) -> None:
        while not self._stop.is_set():
            try:
                task = self.claim()
                if task is not None:
                    self.process(task)
                elif once:
                    return
            except Exception:
                LOG.exception("Worker polling failed")
                if once:
                    raise
            if once:
                return
            self._stop.wait(self.poll_seconds)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("CEZEL_WORKER_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    base_url = _required("CEZEL_API_BASE_URL")
    worker_id = _required("CEZEL_WORKER_ID")
    token = _required("CEZEL_WORKER_TOKEN")
    executor = load_executor(_required("CEZEL_WORKER_EXECUTOR"))
    poll_seconds = float(os.getenv("CEZEL_WORKER_POLL_SECONDS", "5"))
    heartbeat_seconds = float(os.getenv("CEZEL_WORKER_HEARTBEAT_SECONDS", "30"))
    worker = Worker(
        base_url,
        worker_id,
        token,
        executor,
        poll_seconds=poll_seconds,
        heartbeat_seconds=heartbeat_seconds,
    )

    def request_stop(signum: int, frame: Any) -> None:
        LOG.info("Shutdown requested")
        worker.close()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    try:
        worker.run(once=os.getenv("CEZEL_WORKER_ONCE", "false").lower() == "true")
    finally:
        worker.close()


if __name__ == "__main__":
    main()
