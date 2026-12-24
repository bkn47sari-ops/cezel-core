# CEZEL Core Protocol v1

## Status
This document defines the operating contract for the three CEZEL cores. The API now supports authenticated workflow planning and task persistence. It still does not execute core-to-core messages or provide a trained model.

## Core identities and responsibilities

| Core | Primary responsibility | Expected outputs |
|---|---|---|
| AI-1 | Analysis, logic, mathematics, planning | Problem decomposition, calculations, plans, decision rationale |
| AI-2 | Software, coding, engineering | Designs, code proposals, tests, technical reviews |
| AI-3 | Research, creativity, strategy | Research briefs, alternatives, risk analysis, strategic proposals |

A core may contribute outside its primary domain when explicitly assigned, but its identity and authorization scope do not change.

## Operating contract

Every future core task must carry:
- `task_id`: unique identifier.
- `requested_by`: authenticated principal or orchestrator identity.
- `assigned_core`: AI-1, AI-2, or AI-3.
- `objective`: bounded task statement.
- `input_refs`: explicit references to data the core is allowed to use.
- `constraints`: limits, exclusions, and required output format.
- `created_at` and `deadline`: timestamps where applicable.

Every result must carry:
- `task_id` and `core`.
- `status`: completed, blocked, or failed.
- `summary`: concise result.
- `artifacts`: explicit output references, never implicit file access.
- `assumptions` and `limitations`.
- `validation`: checks performed and their outcomes.

This contract remains the target result schema. The current task registry stores task objectives, constraints, status, worker lease data, and completion payloads; it does not yet enforce this full result contract.

## Isolation and delegation

1. Each core receives only the input references explicitly granted to its task.
2. A core must not read, write, or delete another core's private memory using its own credential.
3. Cross-core delegation must pass through a future authenticated orchestrator. Direct core-to-core credentials or unrestricted database access are prohibited.
4. Delegation must specify the minimum necessary context. Private memory is not automatically copied to another core.
5. The receiving core returns a result to the orchestrator; the orchestrator decides whether to share it with the requester.
6. Inter-core messages use the authenticated message inbox. The sender's core token is required, the recipient's core token is required to read or acknowledge, and message payloads are limited to 16 KiB.
6. Admin credentials remain administrative and must never be embedded in a core runtime.

## Authority and safety boundaries

- Cores may analyze, draft, test, and propose.
- Cores may not deploy code, change production configuration, rotate credentials, grant permissions, or alter another core's memory.
- Any production change requires isolated execution, automated tests, security review, explicit human approval, versioned release, and rollback plan.
- A proposal marked approved records a human decision only. It is not an execution command.
- Missing inference, storage, or authorization dependencies must fail closed. The system must not invent model output or claim a task succeeded without evidence.

## Future implementation sequence

1. Define and validate task/result schemas.
2. Implement an authenticated orchestrator with a narrow delegation API.
3. Add per-task authorization and audit events.
4. Add isolated execution queues and timeouts.
5. Add integration tests for cross-core access denial, delegated context boundaries, replay protection, and failure handling.
6. Only then connect approved inference runtimes.

## Non-goals for v1

- No autonomous production changes.
- No shared unrestricted memory.
- No direct core-to-core database connections.
- No assumption that the three core identities represent three separately trained models.


## Current orchestrator implementation

`POST /internal/orchestrator/plan` accepts one of three workflow modes:
`parallel_review`, `sequential_review`, or
`analysis_then_engineering`. It creates persisted task records for the
selected cores, assigns a plan identifier, and records predecessor task IDs
for sequential stages. Every task remains `planned_not_dispatched` until manually queued.
The endpoint does not queue tasks. Dependencies are stored in a normalized
relation table. Queue requests are rejected until every predecessor is
completed, and worker claims independently filter out tasks whose predecessors
are incomplete. The authenticated result endpoint combines completed outputs
and detects disagreements only when cores provide different values for the
same key in a structured `claims` object. It does not infer semantic
disagreement from free text or call a model.


## Inter-core message inbox v1

Cores can send JSON messages using `POST /internal/cores/{recipient_core}/messages`.
The request must identify the sender core, and authentication is checked against
that sender's configured token. The sender and recipient must differ. Payloads
are limited to 16 KiB.

The recipient reads pending messages through
`GET /internal/cores/{core}/messages` and acknowledges a message through
`POST /internal/cores/{core}/messages/{message_id}/ack`. Only the recipient's
core credential can read or acknowledge that inbox. Messages are stored
separately from core memories; this does not grant direct access to another
core's private memory. Message send and acknowledgement metadata are audited.
The administrator token can perform administrative access, but core credentials
cannot impersonate another core.


## Intelligence blueprint v1

The authenticated endpoint `POST /internal/intelligence/blueprint` creates a
deterministic task blueprint for the supported workflows. Each stage receives
a bounded input contract, a role-specific output contract, validation checks,
and a narrow handoff policy. The blueprint explicitly forbids assuming access
to another core's private memory and requires uncertainty to be reported.

This is a task-structuring and validation scaffold, not model reasoning.
It does not dispatch tasks, execute code, prove claims, or guarantee results.
Actual model inference remains unavailable until an explicit backend is
configured and tested.


## Core Validation Engine v1

Each core can submit a structured result to
`POST /internal/validation/{core}/result`. The matching core credential (or
administrator credential) is required. The validator checks required fields
from that core's output contract, selected field types, finite JSON values,
and a 64 KiB payload limit. It returns accepted/rejected status, errors, and
warnings. Validation metadata is audited.

An accepted result means only that the checked structure passed these rules.
It does not establish factual accuracy, source authenticity, mathematical
correctness, or sound reasoning. Consequential outputs still require review.



## Self-Evaluation Engine v1

The authenticated endpoint `POST /internal/self-evaluation/{core}/result`
applies a deterministic 100-point rubric to a core's structured output:
completeness (40), schema structure (30), traceability signals (20), and
risk/uncertainty reporting (10). The report includes dimension-level outcomes
and concrete structural improvement suggestions.

The score is not a measure of intelligence, truth, source quality, or reasoning
quality. A perfect score does not approve deployment or consequential use.
The endpoint does not call a model, alter the submitted result, or dispatch work.


## Adaptive Improvement Engine v1

The core-authenticated endpoint `POST /internal/adaptive-improvement/{core}/result`
runs the structural self-evaluation rubric, increments per-core counters for
failed dimensions, and flags a pattern as recurring after three or more
submissions. Only dimension names and counters are stored, not submitted
result content. Recommendations are deterministic review guidance.

This is not autonomous learning. Counts are observations of endpoint
submissions, not independently verified failures. The engine does not modify
prompts, code, configuration, memory, or results. Any proposed change must
enter the existing human-reviewed evolution process and be tested separately.


## Research Evidence Map v1

AI-3 can submit a bounded source list to `POST /internal/research/analyze`.
The endpoint checks reference URL shape and metadata completeness, groups
matching structured claim keys, flags differing submitted values, and counts
distinct publisher labels. It stores no source excerpts or claim contents in
the audit event.

The endpoint does not fetch URLs, crawl the web, authenticate publishers,
verify publication dates, or establish that claims are true. Metadata scores
measure completeness only. Different publisher labels are not proof of
independence. The output is an evidence map for later human review, not a
research conclusion.


## Research Source Policy v1

AI-3 can submit a URL to `POST /internal/research/source-policy`.
The endpoint permits only HTTPS URLs on exact hostnames listed in
`CEZEL_RESEARCH_ALLOWED_HOSTS`. An empty allowlist denies every host.
IP literals, local hostnames, userinfo, and nonstandard ports are blocked.

This is a policy gate only. It does not resolve DNS, fetch content, or
guarantee the destination IP is public. It must not be treated as a secure
fetcher. Before any network retrieval is implemented, the fetcher must
validate DNS answers, reject private/reserved destinations, pin the vetted
address, enforce response-size and timeout limits, and disable redirects.


## Research DNS Preflight v1

AI-3 can call `POST /internal/research/source-dns-check` after the source
hostname policy check. DNS resolution is attempted only for an exact
allowlisted HTTPS hostname. Every returned address must be globally routable;
a mixed public/private answer is rejected.

This is still not an HTTP fetcher. DNS answers can change after preflight.
A future downloader must pin a vetted address for the connection, retain
hostname-based TLS verification, re-check every redirect (or disable
redirects), and enforce strict time, response-size, and content-type limits.


## Research HTML Extraction v1

AI-3 can submit HTML to `POST /internal/research/extract-html` for bounded
visible-text extraction. The URL must pass the exact HTTPS hostname allowlist.
Scripts, styles, embedded SVG, templates, and embedded objects are excluded.
Input HTML is capped at 1 MB and extracted text at 20,000 characters.
Audit records contain the extracted character count, not the submitted content.

This endpoint does not download the URL. The caller supplies the HTML, and the
returned text is unverified evidence. A future network fetcher remains disabled
until it can pin vetted DNS addresses during the connection, preserve TLS
hostname verification, disable redirects, and enforce streaming size/time limits.


## Research Fetcher v1

AI-3 can request `POST /internal/research/fetch` for an allowlisted HTTPS URL.
The fetcher resolves the hostname, rejects every non-global address, and opens
the socket to a vetted IP literal. TLS SNI and certificate verification use
the original hostname. This prevents a second DNS lookup from silently
changing the connection destination between preflight and connect.

Redirects are rejected. Only HTTP 200 responses with HTML or XHTML content
types are accepted. The response is read with a 1 MB cap and bounded timeout.
The HTML is converted to visible text; raw HTML is not returned by the API or
stored in audit records. The endpoint requires AI-3 authentication.

This is a narrow retrieval primitive, not a general browser. It does not
execute JavaScript, fetch subresources, parse PDF files, or verify the truth
or credibility of retrieved claims. Network tests should use controlled
mocked transports; production rollout still requires deployment-level
egress controls and monitoring.


## Research Evidence Store v1

Migration 10 adds `research_evidence` and `research_claims`. AI-3 can call
`POST /internal/research/fetch-and-store` to fetch an allowlisted HTML source
through the DNS-pinned fetcher, extract visible text, calculate a SHA-256
fingerprint, and persist the evidence. Identical canonical URL and content
fingerprint pairs return the existing evidence record rather than duplicating it.

The stored record includes the extracted text, title, optional publisher/date,
content hash, and structured claims supplied by the caller. Claim values are
not inferred by a model. `GET /internal/research/evidence` lists records,
`GET /internal/research/evidence/{evidence_id}` reads a record, and
`GET /internal/research/claims/{claim_key}` compares submitted values across
evidence records. A conflict means values differ; it does not establish which
value is correct. Every endpoint requires AI-3 authentication.

For privacy, stored canonical references omit URL query parameters and
fragments. Raw HTML is not stored. Extracted text and submitted claims are
research material and must still be treated as untrusted input.


## Evidence Verification v1

Migration 11 adds an optional matched excerpt and a support status to each
stored claim. AI-3 calls
`POST /internal/research/evidence/{evidence_id}/assess-claim` with the claim
key and a proposed excerpt. The system checks whether the normalized excerpt
occurs in the stored extracted text and whether the stored claim value appears
literally inside that excerpt.

Possible statuses are `textual_value_match`, `excerpt_found_value_not_found`,
and `excerpt_not_found`. Matching excerpts are stored for traceability and
are returned by evidence detail and claim comparison endpoints.

This is not fact verification. It does not understand negation, units, context,
tables, paraphrases, source reliability, or whether the source itself is
truthful. A literal match is only a traceable textual support signal and never
sets `verified=true`.


## Research Intelligence v2

The claim comparison endpoint adds a source-independence summary based on exact
URL hostnames. Multiple pages on one hostname count as one host. Distinct
hostnames are reported as source diversity, not proof of separate ownership or
editorial independence. The analysis does not determine source credibility or
which conflicting submitted value is correct. It is deterministic metadata
analysis and does not call an AI model.


## Evidence Metadata Quality v1

The research claim comparison endpoint includes an evidence_quality summary with a deterministic score for each evidence record. The 100-point rubric checks HTTPS URL shape (20), title (20), publisher label (15), parseable publication date (15), a valid SHA-256 content fingerprint (15), and a stored excerpt whose status is textual_value_match (15).

This score measures metadata completeness and traceability only. It does not measure publisher reputation, organizational independence, semantic support, or factual accuracy. Publisher and date fields remain caller-supplied metadata.


## Claim Contradiction Analysis v1

The AI-3 claim comparison endpoint adds deterministic contradiction analysis. It groups submitted structured values, counts evidence records and distinct hostnames for each value, and summarizes stored excerpt statuses. Multiple structured values are reported as conflicting submissions; the engine never chooses a winner.

The analysis does not detect paraphrases, negation, contextual disagreement, or semantic contradictions. A literal text match is not proof of support or truth, and different hostnames do not prove organizational independence. The response always sets winner to null, verified to false, and semantic_analysis_performed to false.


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

AI-1 may submit one structured review for an acknowledged AI-3 research handoff through
`POST /internal/research/reviews/{message_id}`. The endpoint requires AI-1 authentication,
checks the handoff sender, recipient, type, acknowledgement state, and every referenced
evidence ID, then stores the review separately. Duplicate submissions are rejected.
AI-1 can retrieve the stored review through the matching GET endpoint.

The review schema requires `verified: false` and captures summary, agreements,
disagreements, unsupported conclusions, missing context, caveats, evidence references,
and self-reported confidence. The record does not establish factual accuracy or prove
that an AI model performed the assessment. Audit events store metadata only.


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


## Three-Core Consensus v1

Each core may submit one or more explicitly identified ballots through
`POST /internal/consensus/{decision_id}/ballots`. A valid AI-1, AI-2, or AI-3
core credential determines the sender identity; ballots are delivered to AI-1
and must be acknowledged before counting. AI-1 evaluates 2–3 acknowledged
ballot message IDs through `POST /internal/consensus/{decision_id}/evaluate`.

The deterministic rule is a strict majority over exact case-insensitive decision
strings. A tie returns `no_consensus`. Only one ballot per core is accepted in
an evaluation. The mechanism does not infer semantic equivalence, apply weights,
verify facts, or grant automatic approval. Ballot submission is idempotent for
identical content and decision IDs.


## Consensus evaluation history

Consensus evaluations are stored in the `consensus_evaluations` table. The evaluation identity is a SHA-256 digest of the decision ID and sorted ballot message IDs, so submitting the same set of acknowledged ballots again returns the same stored evaluation rather than creating a duplicate. AI-1 can inspect saved evaluations with `GET /internal/consensus/{decision_id}/history`; this endpoint requires the admin bearer token. History is an audit record of the deterministic vote, not proof that the selected decision is correct. A different set of ballots creates a separate evaluation.


## Decision Memory v1

Migration 15 adds append-only human outcome reviews linked to a specific saved
consensus evaluation. Administrators can record an outcome
(`successful`, `unsuccessful`, `mixed`, or `unknown`) and a bounded summary
through `POST /internal/consensus/{decision_id}/history/{evaluation_id}/reviews`.
Reviews can be read through the matching GET endpoint. The original vote and
evaluation remain unchanged; multiple reviews preserve the chronology of later
assessments.

These records are decision-history context, not automatic training data.
An outcome label is a human-entered assessment and does not prove factual
correctness, causation, or that the original consensus was sound. The system
does not automatically modify models, prompts, code, or future decisions.


## Decision outcome summary

Administrators can retrieve a bounded summary of up to 100 consensus evaluations for a decision through `GET /internal/consensus/{decision_id}/outcome-summary`. The response counts human-recorded review outcomes (successful, unsuccessful, mixed, unknown). These counts describe recorded assessments only; they do not establish factual accuracy, model quality, or causal impact.


## CEZEL Knowledge Graph v1

Migration 16 adds normalized `knowledge_nodes` and `knowledge_edges` tables.
Administrators create typed nodes through `POST /internal/knowledge/nodes`,
connect existing nodes through `POST /internal/knowledge/edges`, and inspect
a bounded one-hop neighborhood through
`GET /internal/knowledge/nodes/{node_id}/neighborhood`.

Node types: core, decision, research_claim, evidence, task, and
consensus_evaluation. Relation types: supports, contradicts, reviewed_by,
produced, depends_on, participates_in, and references. Duplicate external
identities and duplicate edges are rejected. Metadata is capped at 8 KiB per
node or edge; neighborhood limits are capped at 100 incoming and 100 outgoing
edges. Writes are audited and all routes require administrator authentication.

This is a structured relationship store, not a semantic reasoning engine.
It does not extract entities, infer relationships, traverse multiple hops,
resolve contradictions, or verify facts. Metadata should contain compact
attributes and references, never credentials or raw source documents.


### Knowledge Graph v2: source synchronization

Administrators can synchronize a stored research record with
`POST /internal/knowledge/sync/research-evidence/{evidence_id}`. The endpoint
creates or reuses a stable evidence node, creates or reuses claim nodes, and
connects them. A `supports` relation is emitted only when the stored textual
assessment is `textual_value_match`; all other claim states use `references`.
This is a record of the existing textual assessment, not a truth judgment.

Consensus history can be synchronized through
`POST /internal/knowledge/sync/consensus/{decision_id}`. It creates or reuses
a decision node and evaluation nodes and connects them with `produced` edges.
Both synchronization operations use deterministic identifiers and can be
repeated without duplicating nodes or edges. They require administrator
authentication, are audited, and do not call a model.


### Knowledge Graph v3: bounded multi-hop traversal

Administrators can traverse a graph from a starting node with
`GET /internal/knowledge/nodes/{node_id}/traverse?depth=2&max_nodes=100`.
Traversal is breadth-first and undirected across stored edges. Each returned
node includes its shortest discovered depth; edges are returned once.
Depth is limited to 1–5 and the node budget to 1–200. If the budget is
exhausted, `truncated` is true. This is structural path discovery only:
it does not infer meaning, rank evidence, resolve contradictions, or verify
the facts represented by nodes and edges.


### Knowledge Graph v4: shortest-path queries

Administrators can request a shortest path between two known nodes with
`GET /internal/knowledge/path?start_node_id=...&target_node_id=...&max_depth=5`.
The search is breadth-first, undirected, and bounded to 1–10 edges. A found
path returns ordered nodes and edges; an unreachable pair returns
`found: false`; an unknown endpoint returns 404. The path is a structural
connection, not proof that the nodes are semantically or factually related.


### Knowledge Graph v5: recorded conflict summaries

Administrators can inspect recorded support and contradiction relationships for
a research-claim node with
`GET /internal/knowledge/nodes/{node_id}/conflict-summary?limit=100`.
The result distinguishes recorded_conflict, support_only, contradiction_only,
and no_recorded_evidence. Related nodes and edge metadata are included within
the bounded result limit. This is a structural summary of explicitly stored
`supports` and `contradicts` edges only. It does not create edges, infer
contradictions from text, perform semantic analysis, or verify factual accuracy.


### Knowledge Graph v6: three-core review dispatch

Administrators can create one persistent review request per core for a claim
with recorded support and contradiction edges using
`POST /internal/knowledge/nodes/{node_id}/review-requests`.
The requests are assigned distinct roles: AI-1 reviews logical consistency,
AI-2 reviews graph structure and traceability, and AI-3 reviews research
context and source metadata. Each core reads its own pending queue at
`GET /internal/knowledge/review-inbox/{core}` and acknowledges a request at
`POST /internal/knowledge/review-inbox/{core}/{request_id}/ack`.
Requests are idempotent per claim/core. Acknowledgement records receipt only;
it does not mean a model ran or that a review was completed. This release
does not invoke inference and does not verify factual accuracy.


## Knowledge Graph v7: Core review result submissions

Each assigned core may submit one structured result to
`POST /internal/knowledge/review-inbox/{core}/{request_id}/result` after acknowledging
its own request. Results are scoped to the assigned core and persisted append-only.
The request accepts a summary, agreements, disagreements, missing context, caveats,
and a confidence value. Repeating the identical submission is idempotent; a different
second submission is rejected. Administrators retrieve collected results through
`GET /internal/knowledge/nodes/{node_id}/review-results`.
This stores submitted content but does not execute a model or establish factual accuracy.


## Knowledge Graph v8: deterministic three-core review synthesis

Administrators can retrieve a deterministic synthesis of submitted core reviews at
`GET /internal/knowledge/nodes/{node_id}/review-synthesis`. The endpoint groups
exactly matching feedback strings, reports which cores submitted, and calculates
the arithmetic mean of submitted confidence values. It does not use an LLM,
infer semantic agreement, rank reviewer correctness, or verify factual claims.
A partial result is returned while reviews are missing. Treat grouped text as
reviewer-submitted observations, not established facts.


## Knowledge Graph v9: immutable review synthesis snapshots

Administrators can save a deterministic synthesis snapshot through
`POST /internal/knowledge/nodes/{node_id}/review-synthesis/snapshots`
and inspect prior snapshots through
`GET /internal/knowledge/nodes/{node_id}/review-synthesis/history`.
Each snapshot is keyed by a SHA-256 fingerprint of the exact submitted review
set. Repeating a snapshot request for unchanged reviews is idempotent; a new
review set creates a separate immutable snapshot. Snapshot history is bounded
to 100 records per request and is audited on creation. Snapshots preserve
submitted review state; they do not imply model execution or factual verification.
