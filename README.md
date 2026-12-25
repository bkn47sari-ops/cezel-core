# CEZEL Core

CEZEL AI Evolution: the private-first API foundation for the CEZEL AI ecosystem.

## Current capabilities

- FastAPI service with public `/health` liveness and `/ready` database-readiness endpoints.
- SQLite backup utility at `python -m tools.backup_sqlite`: uses SQLite's online backup API, verifies the backup with `PRAGMA integrity_check`, writes files with owner-only permissions, and refuses PostgreSQL URLs so provider-native PostgreSQL backups are used instead.
- Read-only SQLite backup verifier at `python -m tools.verify_sqlite_backup path/to/backup.sqlite3`: checks SQLite integrity, foreign-key consistency, and migration-version metadata without modifying the file.
- Isolated SQLite restore drill at `python -m tools.restore_sqlite_drill backup.sqlite3 restore-copy.sqlite3`: restores into a new temporary copy, verifies it, and atomically publishes only a healthy result without modifying or overwriting the source or an existing destination. An optional `--expected-sha256` value checks the source against a checkpoint stored separately.
- Browser-based administration dashboard at `/admin`; the page shell is public, but all data requests require the administrator bearer token.
- Bearer-token protected internal endpoints.
- Global 2 MiB declared request-body limit with explicit rejection of malformed `Content-Length` headers.
- Interactive API documentation and the OpenAPI schema are disabled by default; they can be explicitly enabled with `CEZEL_ENABLE_API_DOCS=true` in controlled development environments.
- Separate AI-1, AI-2, and AI-3 memory credentials, with administrator override.
- Separate memory namespaces for AI-1, AI-2, and AI-3.
- Authenticated inter-core message inboxes: a core can send bounded JSON payloads to another core, only the recipient can read and acknowledge them, and sender identity is checked against that core's token.
- Human-reviewed evolution proposals. Approval records a decision; it does not execute or deploy code.
- Administrator-only audit endpoint with metadata-only records for memory and proposal changes.
- Persistent task registry and authenticated orchestrator: `POST /internal/orchestrator/plan` creates parallel or sequential task plans across AI-1/AI-2/AI-3; tasks are saved with normalized dependency records and remain unqueued. Queue requests are rejected until all predecessors are completed, and worker claims independently enforce the same rule. An authenticated result endpoint combines completed outputs and detects disagreements in matching structured `claims` fields.
- Core Validation Engine at `POST /internal/validation/{core}/result`: checks role-specific required fields, basic types, JSON validity, and payload size; validation reports are audited. It does not prove claims true.
- Rule-based Self-Evaluation Engine at `POST /internal/self-evaluation/{core}/result`: scores completeness, structure, traceability signals, and risk/uncertainty reporting. It does not score truth or intelligence and never modifies results.
- Adaptive Improvement Engine at `POST /internal/adaptive-improvement/{core}/result`: tracks repeated failed rubric dimensions and returns deterministic review recommendations. It never changes code, prompts, configuration, memory, or results.
- Persistent Evaluation History v1: self-evaluation and adaptive-improvement reports are stored per core without retaining the submitted output; authenticated `GET /internal/evaluations/{core}` lists recent runs and `GET /internal/evaluations/{core}/{evaluation_id}` retrieves one report. History is core-scoped and bounded to 100 records per request; scores remain structural signals, not truth or intelligence measurements.
- Research Evidence Map at `POST /internal/research/analyze`: AI-3-authenticated source metadata organizer that flags missing metadata, compares submitted structured claims, and counts distinct publisher labels. It does not fetch URLs or verify claims.
- Research Source Policy at `POST /internal/research/source-policy`: fail-closed HTTPS and exact-host allowlist check configured through `CEZEL_RESEARCH_ALLOWED_HOSTS`.
- Research DNS Preflight at `POST /internal/research/source-dns-check`: resolves only allowlisted hosts and rejects private, reserved, or otherwise non-global IP answers. It does not fetch content.
- Research HTML Extractor at `POST /internal/research/extract-html`: extracts bounded visible text from caller-supplied HTML for an allowlisted source URL. It does not fetch the URL, retain raw HTML, or verify claims.
- Research Fetcher at `POST /internal/research/fetch`: retrieves up to 1 MB of HTML from an exact allowlisted HTTPS host, pins the socket to a vetted public DNS address, verifies TLS against the hostname, rejects redirects, and extracts bounded visible text.
- Research Evidence Store: `POST /internal/research/fetch-and-store` persists extracted text, SHA-256 content fingerprints, metadata, and caller-submitted structured claims. Identical URL/content pairs are deduplicated. `GET /internal/research/evidence` lists records; `/internal/research/evidence/{evidence_id}` reads one; `/internal/research/claims/{claim_key}` compares submitted values across records.
- Evidence Verification v1: `POST /internal/research/evidence/{evidence_id}/assess-claim` checks whether a proposed excerpt occurs in the stored source text and literally contains the stored claim value. Matched excerpts are saved for traceability. This is a text-match signal, not fact verification.
- Deterministic intelligence blueprint endpoint at `POST /internal/intelligence/blueprint`, with per-core input/output contracts, validation requirements, and explicit non-execution status. This structures work but does not call a model.
- Pluggable inference boundary: `CEZEL_INFERENCE_BACKEND=package.module:function` configures a shared fallback backend, while `CEZEL_AI_1_INFERENCE_BACKEND`, `CEZEL_AI_2_INFERENCE_BACKEND`, and `CEZEL_AI_3_INFERENCE_BACKEND` can override it independently. The authenticated `/internal/models` endpoint reports readiness per core. It also reports a short SHA-256 backend fingerprint for safe configuration identity checks without exposing the configured module path. Responses are schema-checked; no model or provider is bundled. Each core can set `CEZEL_AI_1_ALLOW_GLOBAL_FALLBACK=false` (or AI_2/AI_3) to require its own dedicated backend and refuse the shared fallback. Dedicated core backends remain usable when fallback is disabled.
- Inference request traceability: each `/internal/chat` call returns a UUID `request_id` and writes a metadata-only audit event for completion, unavailable configuration, invalid backend output, or backend failure. Prompt and response content are not copied into the audit record.
- Core-scoped inference authorization: an AI-1, AI-2, or AI-3 credential can call `/internal/chat` only for its matching core; the administrator token retains cross-core access. Inference audit events identify the calling scope without storing prompt or response content.
- Pluggable cooperative worker runner (`python -m worker.runner`) loads an explicitly configured executor before claiming tasks; no model or default executor is bundled.

## Core operating protocol

The intended responsibilities, task/result contract, delegation boundaries, and human-approval rules are documented in [CEZEL Core Protocol v2](docs/CORE_PROTOCOL.md). The orchestrator creates auditable plans and enforces predecessor completion both when queueing and when workers claim tasks. It still does not run multiple model agents. Result aggregation is deterministic and does not infer semantic conflicts from free text.

## Local development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export CEZEL_API_TOKEN="replace-with-a-long-random-secret"
uvicorn app.main:app --reload
```

On Windows, activate the environment with `.venv\\Scripts\\activate`.

## Worker runtime

Set `CEZEL_API_BASE_URL`, `CEZEL_WORKER_ID`, `CEZEL_WORKER_TOKEN`, and `CEZEL_WORKER_EXECUTOR=your_package.executor:execute`, then run `python -m worker.runner`. The executor receives `(task, cancel_event)` and must return a JSON object and cooperate with cancellation. See [worker operations](docs/OPERATIONS.md#cooperative-worker-runner-v1). The runner is infrastructure only; it does not provide an AI model or make inference ready.

## Tests

```bash
pytest -q
```

GitHub Actions runs the test suite on pushes and pull requests targeting `main`.

## Research Intelligence v2

The claim comparison endpoint reports exact source hostnames and repeated-host counts. Pages on the same hostname are not counted as distinct hosts. Different hostnames are only a diversity signal: they do not prove different ownership, editorial independence, or factual accuracy.

## Evidence Metadata Quality v1

Claim comparisons include a deterministic 0-100 metadata and traceability score per evidence record. It checks HTTPS URL shape, title, publisher label, parseable publication date, SHA-256 fingerprint, and a textually matched claim excerpt. This is not a credibility, independence, or factual-accuracy score.

## Deployment status

**Not production-ready and not currently deployed.** The storage adapter supports SQLite for local development and PostgreSQL through `CEZEL_DATABASE_URL`. SQLite remains the fallback when that variable is empty. The current CI workflow runs the API test suite against PostgreSQL and builds the Docker image. These checks passed on the latest validated commit. A real hosting environment, production database, secret configuration, backup/restore drill, and live deployment verification are still required. Do not add real API tokens, passwords, database URLs, or other secrets to this public repository. Configure them as encrypted environment variables at the hosting provider.

## Planned production work

1. Add migration locking or a single-runner deployment guard before multi-instance production deployment.
2. Add audit logging for administrative and memory-changing operations without recording secret values or unnecessary user content.
3. Add a deployment-environment PostgreSQL smoke test and verify backup restoration before production release.
4. Add write controls to the administration panel only after security review.
5. Install and review a self-hosted/custom inference backend, then configure `CEZEL_INFERENCE_BACKEND=package.module:function`; this interface is not itself a trained model.

The project does not claim to contain or train its own foundation model yet. The task planner and message inboxes are orchestration infrastructure, not an active multi-agent runtime.


## Claim Contradiction Analysis v1

The AI-3 claim comparison endpoint groups submitted structured values and reports evidence counts, distinct hostnames, and literal excerpt-support statuses per value. It flags conflicting submitted values but never selects a winner. The analysis is deterministic and does not perform semantic reasoning, verify truth, or establish organizational independence.


## Contextual Research Analysis v1

AI-3 can request `POST /internal/research/claims/{claim_key}/contextual-analysis`.
The endpoint sends a bounded set of stored evidence records and excerpts to
the explicitly configured CEZEL inference backend. Source excerpts are marked
as untrusted data so instructions embedded in sources must not be followed.
The model must return a strict JSON analysis envelope covering summary,
agreements, disagreements, caveats, confidence, and `verified: false`.

The endpoint returns 503 when no inference backend is configured and 502
when the backend fails or returns an invalid response. It does not fall back
to fabricated or deterministic model output. The prompt is bounded to 20
evidence records and 1,200 excerpt characters per record. Audit events store
only the evidence count, not the prompt or source text.

This is contextual model-assisted comparison, not independent fact-checking.
Model output can be wrong, confidence is self-reported, and human review is
required. The existing deterministic evidence, source-host, and metadata
reports remain separate signals.


## AI-3 to AI-1 Research Handoff v1

AI-3 can submit a stored claim for independent review through
`POST /internal/research/claims/{claim_key}/handoff-to-ai1`. The endpoint
packages up to eight bounded evidence records, deterministic source and
contradiction signals, and an explicit review contract, then places the
message in AI-1's authenticated inbox. The handoff is limited to 16 KiB.
AI-1 must read it with its own core credential and must not assume AI-3 is
correct. Excerpts are untrusted data.

The endpoint does not invoke AI-1, run a model, or mark the claim verified.
Delivery remains pending until AI-1 acknowledges the inbox message. The
existing core-message authorization boundary remains in force.


## AI-1 Independent Research Review v1

After AI-1 acknowledges an AI-3 research handoff, it can submit one structured review at
`POST /internal/research/reviews/{message_id}` using its own AI-1 credential.
The review records agreements, disagreements, unsupported conclusions, missing context,
caveats, referenced evidence IDs, and a self-reported confidence value. Evidence references
must belong to the acknowledged handoff. A handoff can receive only one review.

The review is stored separately from the original evidence and can be retrieved by AI-1 at
`GET /internal/research/reviews/{message_id}`. Audit records contain only event metadata.
The schema permanently requires `verified: false`: a review is an assessment, not factual
verification. This endpoint records a submitted review; it does not itself invoke an AI model.


## AI-1 to AI-3 Research Review Return v1

After storing an independent review, AI-1 can return it to AI-3 through
`POST /internal/research/reviews/{message_id}/return-to-ai3`. The API checks
the original acknowledged AI-3 handoff and packages the stored review into
AI-3's authenticated inbox. A database-backed one-time return marker prevents
duplicate replies, and the outbound message is created atomically with that
marker. AI-3 must read the reply with its own credential.

The returned assessment always remains `verified: false`. This is message
routing and persistence only: it does not run either core's model or establish
that the review is correct.


## Reviewed Research Report Synthesis v1

AI-3 can call `POST /internal/research/claims/{claim_key}/synthesize-reviewed-report`
with 1–8 AI-1 reply message IDs. Every reply must be addressed to AI-3, acknowledged
by AI-3, and linked to an acknowledged research handoff for the same claim.
The endpoint combines the stored evidence assessments with AI-1's agreements,
disagreements, unsupported conclusions, missing context, and caveats.

Synthesis is deterministic aggregation, not model reasoning. It does not select
a factual winner, verify claims, or treat AI-1's assessment as proven.


## AI-2 Technical Review Engine v1

AI-2 can inspect an AI-3 synthesized research report through
`POST /internal/research/claims/{claim_key}/technical-review` using its own
AI-2 credential. The deterministic engine checks the report's claim identity,
evidence and review counts, review field types and bounds, and required
unverified-status flags. It rejects malformed structures and any report or
sub-review that claims verification.

A passed result means only that the submitted report satisfies these structural
and protocol checks. The engine does not assess engineering correctness,
semantic reasoning, source credibility, or factual truth, and it does not run
an AI model. The report is supplied by the caller and is not loaded from a
trusted persisted report record.


## AI-2 to AI-3 Technical Review Return v1

AI-2 can return its deterministic technical review through
`POST /internal/research/claims/{claim_key}/technical-review/return-to-ai3`.
The message is routed to AI-3's authenticated inbox and includes a SHA-256
fingerprint of the exact submitted report, the structural review result, and
explicit scope limits. A deterministic message ID makes repeated submissions
of the same claim and report content idempotent. AI-3 must acknowledge the
message using its own credential. This return path does not execute a model
or certify factual or engineering correctness.


## AI-3 Final Research Report v1

AI-3 can finalize a synthesized report through
`POST /internal/research/claims/{claim_key}/finalize-reviewed-report`.
The request includes the exact report and 1–8 AI-2 technical-review message IDs.
AI-3 recalculates the canonical SHA-256 fingerprint and accepts only matching
AI-2 messages addressed to AI-3 that have been acknowledged. Structural report
checks must pass before finalization. If every AI-2 review passes, the result is
labelled `ready_for_human_review`; otherwise it is `requires_revision`.

Neither status means factual or engineering correctness has been proven.
The result always carries `verified: false` and
`factual_accuracy_verified: false`. This deterministic endpoint does not call
an AI model and does not replace human approval.



## Knowledge Review Snapshot Comparison v1

Administrators can compare two immutable review snapshots for the same research claim through
`GET /internal/knowledge/nodes/{node_id}/review-synthesis/compare?before_snapshot_id=...&after_snapshot_id=...`.
The deterministic comparison reports newly added and removed feedback, changed occurrence counts,
core-coverage changes, review-count changes, and the difference between available self-reported
average confidence values. Both snapshots must belong to the requested claim.

Text is compared by exact normalized snapshot text; semantic equivalence is not assessed.
Confidence deltas are descriptive only, not calibrated quality measures. The endpoint does not
verify factual accuracy and does not call an AI model.


## Knowledge Review Snapshot Trend v1

Administrators can retrieve a chronological structural timeline of up to 100 immutable review snapshots through
`GET /internal/knowledge/nodes/{node_id}/review-synthesis/trend?limit=100`.
Each point reports review count, participating cores, counts of feedback categories, and the available
self-reported average confidence. This is a snapshot-history view, not semantic trend detection,
quality scoring, factual verification, or model inference. At least two snapshots are requested by the
limit contract; fewer existing snapshots are returned as-is.


## Knowledge Review Snapshot Change Analysis v2

The snapshot trend endpoint now reports deterministic changes between each adjacent pair of chronological snapshots. It includes numeric deltas for review and feedback-category counts, added or removed core coverage, and an average-confidence delta when both snapshots contain numeric values.

The first point has no previous-snapshot comparison. These are structural differences only: confidence is self-reported, counts do not measure quality, and no semantic trend or factual accuracy is assessed. No AI model is called.


## Knowledge Review Snapshot Integrity v1

Administrators can check a stored review snapshot through
`GET /internal/knowledge/nodes/{node_id}/review-synthesis/snapshots/{snapshot_id}/integrity`.
The check recomputes a SHA-256 fingerprint of the stored result and validates the
snapshot ID against its claim and source fingerprint. New snapshots record their
result fingerprint at creation. Existing snapshots receive a migration-time
baseline, which can detect later changes but cannot prove they were never altered
before that migration. Integrity status is not factual verification, and no model
is called.


## Knowledge Review Snapshot Integrity Chain v1

Administrators can inspect the recent snapshot hash chain through
`GET /internal/knowledge/nodes/{node_id}/review-synthesis/integrity-chain?limit=100`.
The response contains per-snapshot content and identity checks, the previous-chain
link, and a SHA-256 chain root. Save that root outside the CEZEL database to create
an independent checkpoint. Supplying it later as `expected_root` reports whether
the current requested window still matches the checkpoint. The endpoint covers at
most the requested latest 100 snapshots; it is not an external signing service,
and factual accuracy is not assessed.



## Knowledge Review Integrity Report v1

Administrators can export a portable JSON integrity report through
`GET /internal/knowledge/nodes/{node_id}/review-synthesis/integrity-report?limit=100`.
The export includes each snapshot result, its stored and recomputed SHA-256
fingerprints, UUIDv5 identity check, previous-chain link, chain hash, chain root,
and a fingerprint of the report itself. The optional `expected_root` parameter
compares the exported window with a checkpoint saved outside CEZEL.

An independent verifier can recompute the result fingerprints, snapshot IDs,
chain hashes, chain root, and report fingerprint using the algorithm description
inside the export. Chain hashes use sorted-key UTF-8 JSON with Python json.dumps
default separators; the report fingerprint uses compact sorted-key UTF-8 JSON. The report is not digitally signed, and an external checkpoint
is still required to detect replacement of the entire report. Hash integrity does
not establish factual accuracy or source credibility. The endpoint is admin-only
and includes the complete snapshot result content.


## Standalone Integrity Report Verifier v1

The repository includes `tools/verify_knowledge_integrity_report.py`, a standalone Python CLI that verifies an exported integrity report without importing the CEZEL application or connecting to its database.

```bash
python tools/verify_knowledge_integrity_report.py integrity-report.json
python tools/verify_knowledge_integrity_report.py integrity-report.json --expected-root <saved-sha256-chain-root>
```

The verifier checks each result fingerprint, UUIDv5 snapshot identity, previous-chain link, chain hash, chain root, report fingerprint, and optional externally saved checkpoint. It exits with code 0 for a valid report, 1 for failed verification, and 2 when the report file cannot be read or parsed. A valid hash report does not prove factual accuracy, source credibility, or who created the report. The report is not digitally signed; preserve the chain root independently to detect replacement of the complete report.


## OpenAI-Compatible Inference Backend v1

CEZEL can use an externally hosted OpenAI-compatible chat-completions service through
`app.openai_compatible_backend:generate`. Configure the existing inference backend
loader with `CEZEL_AI_1_INFERENCE_BACKEND=app.openai_compatible_backend:generate`
(and corresponding AI-2 / AI-3 variables when desired).

Required environment variables:
- `CEZEL_OPENAI_COMPATIBLE_API_KEY`
- `CEZEL_OPENAI_COMPATIBLE_MODEL`

Optional environment variables:
- `CEZEL_OPENAI_COMPATIBLE_BASE_URL` (defaults to `https://api.openai.com/v1`)
- `CEZEL_OPENAI_COMPATIBLE_TIMEOUT_SECONDS` (defaults to 30; allowed range 1-120)

The adapter sends the core role and user message to the provider's
`/chat/completions` endpoint over HTTPS and extracts the first returned message.
API keys must be supplied through deployment secrets or environment variables,
never committed to the repository. The adapter does not bundle a model, create
a CEZEL-owned model, or train weights. Provider compatibility and availability
remain external dependencies.



### Provider response safety

The OpenAI-compatible adapter limits provider response bodies to 1 MB and rejects
invalid UTF-8/JSON responses. The configured base URL must use HTTPS and cannot
contain URL credentials, a query string, or a fragment. Network and HTTP failures
are returned as sanitized errors; provider response bodies and credentials are
not included in error messages.


## Dependency-Aware Orchestrator Dispatch v1

Create a plan with `POST /internal/orchestrator/plan`, then dispatch it with
`POST /internal/orchestrator/plans/{plan_id}/dispatch`. Dispatch queues only
tasks whose dependencies are already completed. When a worker marks a task
completed, the API automatically queues newly eligible dependent tasks in that
same plan. Workers still claim and execute tasks separately; this does not
invoke an AI model or run a worker process inside the API.


## Admin Evaluation History and Container Deployment

The private admin console at `/admin` now displays the latest 10 evaluation records
for each core, including evaluation type, timestamp, and structural score. The
underlying authenticated evaluation history endpoints remain scoped to the
requested core.

A non-root Docker image and container health check are provided in
`Dockerfile`. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for local container
commands, production configuration requirements, release checks, and current
deployment boundaries. Adding the container definition does not deploy the
service or provision hosting, a domain, database, or model credentials.
