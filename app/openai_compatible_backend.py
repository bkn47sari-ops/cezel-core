"""OpenAI-compatible chat-completions inference backend.

Configure with CEZEL_OPENAI_COMPATIBLE_API_KEY and optionally
CEZEL_OPENAI_COMPATIBLE_BASE_URL, CEZEL_OPENAI_COMPATIBLE_MODEL,
and CEZEL_OPENAI_COMPATIBLE_TIMEOUT_SECONDS.
"""
from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def generate(core: str, message: str) -> dict[str, object]:
    api_key = os.getenv("CEZEL_OPENAI_COMPATIBLE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OpenAI-compatible backend API key is not configured")

    base_url = os.getenv(
        "CEZEL_OPENAI_COMPATIBLE_BASE_URL",
        "https://api.openai.com/v1",
    ).strip().rstrip("/")
    parsed = urlsplit(base_url)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise ValueError("OpenAI-compatible base URL must be a valid HTTPS URL")

    model = os.getenv("CEZEL_OPENAI_COMPATIBLE_MODEL", "").strip()
    if not model:
        raise RuntimeError("OpenAI-compatible backend model is not configured")

    try:
        timeout = float(os.getenv("CEZEL_OPENAI_COMPATIBLE_TIMEOUT_SECONDS", "30"))
    except ValueError as exc:
        raise ValueError("Inference timeout must be a number") from exc
    if not 1 <= timeout <= 120:
        raise ValueError("Inference timeout must be between 1 and 120 seconds")

    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": f"You are CEZEL {core}."},
            {"role": "user", "content": message},
        ],
    }).encode("utf-8")
    request = Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError("Inference provider returned an unsuccessful status")
            raw_response = response.read(1_000_001)
            if len(raw_response) > 1_000_000:
                raise ValueError("Inference provider response exceeds the 1 MB limit")
            try:
                result = json.loads(raw_response.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Inference provider returned invalid JSON") from exc
    except HTTPError as exc:
        raise RuntimeError(f"Inference provider returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Inference provider connection failed") from exc

    if not isinstance(result, dict):
        raise ValueError("Inference provider response must be an object")
    choices = result.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("Inference provider response has no choices")
    choice_message = choices[0].get("message")
    if not isinstance(choice_message, dict):
        raise ValueError("Inference provider response has no message")
    content = choice_message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Inference provider response content is empty")
    return {
        "response": content,
        "metadata": {
            "provider_protocol": "openai_chat_completions",
            "model": model,
        },
    }
