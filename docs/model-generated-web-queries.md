# Model-generated web queries

The web fallback now generates search expressions from unresolved teaching
components with the existing Knowledge model route. This replaces the former
reviewed-topic dictionary and fixed suffixes; local lexical aliases are unchanged.

## Execution contract

- Local-first assessment supplies the union of still-missing and conflicting
  component IDs to `WebRetriever.retrieve(plan, focus, component_ids=...)`.
- Strict material scope, missing web authorization or an unconfigured supplier
  returns before query generation. No new HTTP API, database or DSL fields.
- Only focused goal descriptions and selected component IDs, roles and questions
  enter the model prompt. Original queries, full user requests, documents and
  project/account metadata are not supplied. Recognizable email/phone/URL/path,
  document filename, UUID and credential/token patterns are redacted in input.
- One structured model attempt, temperature zero, max 1024 output tokens,
  Knowledge routing. Input JSON is bounded to 6000 characters, never silently
  truncated. Up to two queries of 2–500 characters must reference only the
  supplied components. Invalid/sensitive output rejects the entire response.
- Validated queries are normalized and deduplicated with component bindings
  merged. They automatically proceed to the existing Tavily search, extraction,
  snapshot, local reranking and source-bound fact review.
- A per-instance lock shares the cache, deadline and counters across concurrent
  calls. Cache keys bind sanitized goal/component input, prompt version and query
  limit. At most two generation calls, four searches and two extraction batches;
  every batch still has at most five URLs. Query generation uses the existing
  model budget, not supplier search credits. Unknown supplier charges stay reserved.

## Failure and audit

Empty output is `no_evidence / no_public_query`. Invalid input/output is
`unavailable / web_query_rejected`; model failure is
`unavailable / web_query_generation_failed`; exhausted budget remains
`budget_exceeded`. Failures latch for the instance, with no automatic retry or
old-rule fallback. Local evidence is retained, and failure is not relabeled as a
missing course fact.

Generation receipts include version, input digest, cache hit, calls, elapsed
time and accepted query-to-component mappings. Rejected model text is not added
to these receipts: only a reason/type and, when available, a response digest.

**This is risk reduction, not proof of anonymity.** Arbitrary private names may
not match the patterns. The previous guarantee that only pre-reviewed vocabulary
leaves the application no longer applies. The model is instructed to preserve
scope; structural validation cannot certify semantic relevance or privacy.

## Smoke and validation

Offline smoke proposal generation never calls a model. The query is marked
pending; the envelope includes one query-generation call with a conservative
32768 input-token and 1024 output-token reservation bound. This bounds that step,
not a guarantee that all other smoke model calls fit the remaining run allowance.
Production permits two queries; the existing two-credit smoke requires at most
one, binds its validated output before supplier I/O, and retains all original
execution, authorization and per-request ledger guards.

Unit/integration tests use simulated model responses and HTTP suppliers. No new
paid model/search acceptance is authorized. Passing offline contracts does not
establish improved search quality or absolute privacy.

Final offline regression: **2414 passed, 21 skipped, 9 deselected** in 87.84s,
recorded in `tmp/web-query-final.log`. This excludes real paid-provider and
render acceptance; environment-dependent integration skips remain explicit.
