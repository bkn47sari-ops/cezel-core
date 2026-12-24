# CEZEL Core Architecture

## Purpose
CEZEL Core is the foundation for an independently operated AI ecosystem and its first-party API boundary.

## Core roles
- **AI-1:** analysis, logic, mathematics, and planning.
- **AI-2:** software development, coding, and engineering.
- **AI-3:** research, creativity, and strategy.

These names describe planned responsibilities. They do not imply that trained models or inference services are currently available.

## Evolution workflow
1. A core proposes a change.
2. The change is applied in an isolated development branch or test environment.
3. Automated tests and security checks run.
4. A human reviews and approves the change.
5. A versioned release is deployed with a rollback path.

No AI core may silently modify production code, credentials, access controls, or another core's memory.

## API principles
- Keep internal endpoints authenticated.
- Internal administrative and evolution endpoints use the administrator bearer token.
- Memory endpoints accept a distinct bearer token for each core (`CEZEL_AI_1_TOKEN`, `CEZEL_AI_2_TOKEN`, `CEZEL_AI_3_TOKEN`). The administrator token can override core scopes. If a core-specific token is not configured, that core falls back to administrator-token authentication.
- Store all tokens as encrypted environment variables. Rotate them independently and never commit their values.
- Never commit secrets, tokens, private keys, or personal data.
- Do not return fabricated model output when no inference backend is configured.
- Log security-relevant actions without storing unnecessary sensitive content.

## Testing
- Run `pip install -r requirements.txt`.
- Run `pytest -q` from the repository root.
- Tests cover public health, bearer-token enforcement, per-core memory data separation, proposal review behavior, and fail-closed chat behavior.

## Current implementation status
This document records the intended architecture. It is not evidence that model training, inference, persistent memory, or production deployment has been completed.

## Core operating protocol

The intended task, delegation, result, and authority boundaries are specified in [CEZEL Core Protocol v1](CORE_PROTOCOL.md). The orchestrator now persists task plans through `POST /internal/tasks/plan`; administrators can list them with `GET /internal/tasks` and retrieve one with `GET /internal/tasks/{task_id}`. Migration 3 adds the task registry. Tasks remain `planned_not_dispatched`: no worker dispatch or model invocation occurs until an inference runtime is configured.


## Inference boundary v1

The API accepts an explicitly installed Python backend through
`CEZEL_INFERENCE_BACKEND=package.module:function`. The callable receives
`(core, message)` and returns an object containing a non-empty string
`response` and optional object `metadata`. The API validates this shape and
does not expose backend exception details to clients. Missing or unloadable
backends fail closed. This is an integration contract, not a bundled model,
training system, or claim of independent AI cores. A backend must be reviewed
for licensing, privacy, resource limits, and network access before deployment.
