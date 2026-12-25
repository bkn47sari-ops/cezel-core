"""Pluggable inference boundary for CEZEL Core.

A backend is configured as CEZEL_INFERENCE_BACKEND=package.module:function.
It receives (core, message) and returns {"response": "...", "metadata": {...}}.
No provider or model is bundled here.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
from typing import Any, Callable

Backend = Callable[[str, str], dict[str, Any]]


class InferenceConfigurationError(RuntimeError):
    pass


def load_backend(core: str | None = None) -> Backend:
    core_spec = os.getenv(f"CEZEL_{core.replace('-', '_')}_INFERENCE_BACKEND", "").strip() if core else ""
    fallback_allowed = os.getenv(f"CEZEL_{core.replace('-', '_')}_ALLOW_GLOBAL_FALLBACK", "true").strip().lower() not in {"0", "false", "no", "off"} if core else True
    global_spec = os.getenv("CEZEL_INFERENCE_BACKEND", "").strip()
    spec = core_spec or (global_spec if fallback_allowed else "")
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


def backend_status(core: str | None = None) -> dict[str, object]:
    core_spec = os.getenv(f"CEZEL_{core.replace('-', '_')}_INFERENCE_BACKEND", "").strip() if core else ""
    global_spec = os.getenv("CEZEL_INFERENCE_BACKEND", "").strip()
    fallback_allowed = os.getenv(f"CEZEL_{core.replace('-', '_')}_ALLOW_GLOBAL_FALLBACK", "true").strip().lower() not in {"0", "false", "no", "off"} if core else True
    effective_global_spec = global_spec if fallback_allowed else ""
    if not core_spec and not effective_global_spec:
        return {"configured": False, "ready": False, "status": "not_configured", "scope": core or "global", "global_fallback_allowed": fallback_allowed}
    try:
        load_backend(core)
    except InferenceConfigurationError:
        return {"configured": True, "ready": False, "status": "invalid_configuration", "scope": core or "global", "global_fallback_allowed": fallback_allowed}
    selected_spec = core_spec or effective_global_spec
    fingerprint = hashlib.sha256(selected_spec.encode("utf-8")).hexdigest()[:16]
    return {"configured": True, "ready": True, "status": "backend_loaded", "scope": core or "global", "source": "core_specific" if core_spec else "global_fallback", "global_fallback_allowed": fallback_allowed, "backend_fingerprint": fingerprint}


def generate(core: str, message: str) -> dict[str, Any]:
    backend = load_backend(core)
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
