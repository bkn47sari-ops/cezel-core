# CEZEL Core

CEZEL AI Evolution: the private-first API foundation for the CEZEL AI ecosystem.

## Current capabilities

- FastAPI service with a public `/health` endpoint.
- Bearer-token protected internal endpoints.
- Separate memory namespaces for AI-1, AI-2, and AI-3.
- Human-reviewed evolution proposals. Approval records a decision; it does not execute or deploy code.
- Chat endpoint fails closed with HTTP 503 until an inference backend is explicitly configured.

## Local development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export CEZEL_API_TOKEN="replace-with-a-long-random-secret"
uvicorn app.main:app --reload
```

On Windows, activate the environment with `.venv\\Scripts\\activate`.

## Tests

```bash
pytest -q
```

GitHub Actions runs the test suite on pushes and pull requests targeting `main`.

## Deployment status

**Not production-ready and not currently deployed.** The storage adapter now supports SQLite for local development and PostgreSQL through `CEZEL_DATABASE_URL`. Set the full PostgreSQL connection URL as a hosting-provider secret. SQLite remains the fallback when that variable is empty. PostgreSQL support has been added to the code but still requires a successful CI run and a live database integration test before production use.

A deployment manifest remains intentionally absent until durable database support is verified. Do not add real API tokens, passwords, database URLs, or other secrets to this public repository. Configure them as encrypted environment variables at the hosting provider.

## Planned production work

1. Add versioned database migrations and backup/restore procedures for PostgreSQL.
2. Add separate scoped credentials/roles for administrators and each AI core.
3. Add a protected web administration panel.
4. Complete CI verification and a live PostgreSQL deployment test.
5. Connect an approved inference backend only after security and privacy review.

The project does not claim to contain or train its own foundation model yet.
