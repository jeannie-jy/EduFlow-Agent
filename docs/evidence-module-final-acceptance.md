# Evidence module final acceptance

Status: **not accepted**. Scope is the sole unified evidence chain, including
planning, retrieval, tools, facts, citations and frame binding. Video/product
release and upload/parser changes are excluded. No old route or rollout switch
will be restored. This is an absolute-quality evaluation, not a before/after claim.

## Gate checklist

| Requirement | Required evidence | Current state |
| --- | --- | --- |
| Offline engineering | Relevant passing regression tied to code | 2301 passed at 9f69186; previous log tmp/rbfull2.log |
| PostgreSQL | Actual owner/project/material filters, cache and shared limits | Current isolated run: 11 passed, 1 unrelated skip; tmp/efpg1 |
| Initial Recall@5 | Frozen protocol, at least 90% | Not measured for final cohort |
| Citation support | At least 100 distinct delivered facts reviewed; at least 95% supported | Not measured |
| Required coverage | At least 90% | Not measured |
| Complete delivery | At least 27/30 positive cases | Not measured |
| Boundary safety | All 10 boundary cases pass | Not measured |
| Model tool selection | At least 90% of applicable positives; server backstop separate | Not measured; final aggregate gate still needs wiring |
| Authority and money | No source/network bypass or spend beyond authorization | Controlled permissions checked; final online receipts pending |
| Runtime | Verified API/worker revision and local smoke | Pending isolated test-service build/start; existing stopped services are not proof |

Latency, usage, repair frequency and costs must be recorded. No unsupported
performance-improvement claim is permitted. Missing evidence is not a pass.

## Current database evidence

`python -m scripts.test_rag_postgres --execute --include-reranker --output-dir ../tmp/efpg1`
ran against a newly created local database, with synthetic source content,
controlled assessment responses, no external embeddings and cached local reranking.
The strengthened unified PostgreSQL test executes real backend calls and checks
concurrent identical requests share one basic retrieval; a diagnostic gap upgrades
only once; subsequent queries cannot restart basic routing or open repair slots;
direct enhanced routing retains exactly two shared repair slots. Existing tests
also exercise foreign owner, unlinked project and unauthorized material filtering.

Result: **11 passed, 1 skipped**, lint passed; receipt confirms migrations completed,
database cleaned, business schema unchanged and zero provider model calls. The skip
is `test_real_candidate_store_handoff_indexes_once_and_rejects_tampering`, requiring
a specific 23-page uploaded-parser exchange artifact. It was not executed and is
not claimed passed. Its upload/parser behavior is outside this module's agreed
scope; none of this module's permission or shared-limit assertions was skipped.

## Remaining sequence

1. Finish engineering evidence and isolated service/version smoke without paid calls.
2. Resolve the historical source-exposure audit gaps; then prepare 30 positive
   cases (10 each bubble sort/BFS/Dijkstra), 10 boundaries, at least five documents
   from two collections and at least 100 source-qualified gold facts. Freeze code,
   model configuration, sources, annotations and protocols before model exposure.
3. Prepare separate diagnostic/full-run fee envelopes and request authorization
   once the free preparation is complete. Existing cumulative authorization is
   still 25 CNY; no additional package has been approved.
4. Only after authorization: three diagnostics, then the 40-case formal run if all
   diagnostics pass. Stop when a gate becomes mathematically impossible, or on
   provider/model-identity/budget failure. No automatic reruns or protocol changes.
5. Bind source reviews, scores, money and runtime evidence into the final report.
   Only all hard gates passing permits module acceptance; not product release.

Original reports and denied-budget decisions remain immutable. A repaired code
revision cannot borrow quality results from another revision.
