"""Pluggable inference boundary for CEZEL Core.

A backend is configured as CEZEL_INFERENCE_BACKEND=package.module:function.
It receives (core, message) and returns {"response": "...", "metadata": {...}}.
No provider or model is bundled here.
"""
from __future__ import annotations

import importlib
import json
import os
from typing import Any, Callable

Backend = Callable[[str, str], dict[str, Any]]


class InferenceConfigurationError(RuntimeError):
    pass


def load_backend() -> Backend:
    spec = os.getenv("CEZEL_INFERENCE_BACKEND", "").strip()
    if not spec:
        raise InferenceConfigurationError("No inference model is configured")
    if ":" not in spec:
        raise InferenceConfigurationError("CEZEL_INFERENCE_BACKEND must use module:function format")
    module_name, function_name = spec.split(":", 1)
    if not module_name or not function_name:
        raise InferenceConfigurationError("CEZEL_INFERENCE_BACKEND must use module:function format")
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:
        raise InferenceConfigurationError("Configured inference backend cannot be loaded") from exc
    backend = getattr(module, function_name, None)
    if not callable(backend):
        raise InferenceConfigurationError("Configured inference backend is not callable")
    return backend


def backend_status() -> dict[str, object]:
    if not os.getenv("CEZEL_INFERENCE_BACKEND", "").strip():
        return {"configured": False, "ready": False, "status": "not_configured"}
    try:
        load_backend()
    except InferenceConfigurationError:
        return {"configured": True, "ready": False, "status": "invalid_configuration"}
    return {"configured": True, "ready": True, "status": "backend_loaded"}


def generate(core: str, message: str) -> dict[str, Any]:
    backend = load_backend()
    result = backend(core, message)
    if not isinstance(result, dict):
        raise TypeError("Inference backend must return an object")
    response = result.get("response")
    if not isinstance(response, str) or not response.strip():
        raise ValueError("Inference backend response must be a non-empty string")
    if len(response) > 100_000:
        raise ValueError("Inference backend response exceeds the size limit")
    metadata = result.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("Inference backend metadata must be an object")
    try:
        encoded_metadata = json.dumps(metadata, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Inference backend metadata must be JSON serializable") from exc
    if len(encoded_metadata.encode("utf-8")) > 32_000:
        raise ValueError("Inference backend metadata exceeds the size limit")
    return {"core": core, "response": response, "metadata": metadata}
