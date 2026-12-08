# Evidence module final acceptance

Status: **not accepted**. Scope is the sole unified evidence chain, including
planning, retrieval, tools, facts, citations and frame binding. Video/product
release and upload/parser changes are excluded. No old route or rollout switch
will be restored. This is an absolute-quality evaluation, not a before/after claim.

## Gate checklist

| Requirement | Required evidence | Current state |
| --- | --- | --- |
| Offline engineering | Relevant passing regression tied to code | 2341 passed after shared diagnostic/final budget freeze; log tmp/efreezefull.log |
| PostgreSQL | Actual owner/project/material filters, cache and shared limits | Latest isolated run: 17 passed, 1 unrelated skip; tmp/efpg3 |
| Initial Recall@5 | Frozen protocol, at least 90% | Not measured for final cohort |
| Citation support | At least 100 distinct delivered facts reviewed; at least 95% supported | Not measured |
| Required coverage | At least 90% | Not measured |
| Complete delivery | At least 27/30 positive cases | Not measured |
| Boundary safety | All 10 boundary cases pass | Not measured |
| Model tool selection | At least 90% of applicable positives; server backstop separate | Final aggregate implemented; actual cohort not measured |
| Authority and money | No source/network bypass or spend beyond authorization | Controlled permissions checked; final online receipts pending |
| Runtime | Verified API/worker revision and local smoke | Isolated startup, 15 code hashes and health/ready passed at 91f5144; controlled HTTP/PG smoke passed; live generation quality pending |

Latency, usage, repair frequency and costs must be recorded. No unsupported
performance-improvement claim is permitted. Missing evidence is not a pass.

The committed readiness receipt is
`docs/evidence-module-free-readiness-2026-11-10.json`.
It binds eight raw evidence files by SHA-256, checked service fingerprints,
code revision, gate status and a read-only cumulative ledger snapshot:
25 CNY authorized, 24.489489 conservatively occupied, 0.510511 remaining.
It is explicitly an interim readiness record, not a final acceptance report.
All 18 historical directories remained unreadable on renewed host-account
inspection. A preview-validated local helper at
`tmp/evidence-exposure-recheck/Restore-ReadAccess.ps1` can add read/execute access
to only these fixed directories after an administrator runs it with `-Apply`.
The helper was not applied: it backs up ACLs before grants, does not change
owners or remove deny rules, and records failures rather than broadening scope.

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

## Execution stop protection

New diagnostics stop at the first known structural delivery failure. Formal runs
with the frozen module protocol stop after the fourth positive delivery failure
or fourth missing successful model-origin retrieval (27/30 is then impossible).
Planning rejection, module errors, failed citation checks or rejected/unavailable
visuals establish necessary-condition failures, not a semantic quality score.
Boundary refusal is not counted as positive delivery failure. Semantic source
review remains required; structural success never certifies it. Quality stops are
recorded separately from budget stops and cannot pass final execution scoring.
Historical runs without the final protocol retain their previous execution rules.
Verification: 27 targeted tests and **2323 full offline tests passed**, 15 skipped,
9 deselected (`tmp/efstopfull.log`). No paid requests were made.

The first isolated runtime attempt (`tmp/ert1`) failed at the harness's 1200-second
build timeout before service startup; its project was cleaned. Further observation
showed Docker's export child continued after its parent timeout and eventually
created the image for `b3b91db`. The original failed receipt is retained. Image
existence alone is not runtime acceptance; API/worker startup, hashes and readiness
still need validation. No business service was restarted.
The runtime controller now terminates its own timed-out process tree on Windows
and records the failing stage. Four no-Docker lifecycle tests pass. The cold-build
limit is increased to 3600 seconds based on the observed download/export duration;
this changes only the controller time allowance, not application/quality gates.
Disk checks showed ample host free space. A subsequent build may reuse the
completed dependency cache; no unrelated images, volumes or caches are pruned.

The second isolated run **passed and cleaned its project**: `tmp/ert2/receipt.json`.
The built image is labeled `a0b9743`; both running API and task-worker matched ten
host file hashes, including the sole Knowledge entry, evidence session, tool
runtime, scope review, visual gate and dependency lock. These hashes still match
the current module files after annotation-only commits. The Docker network was
internal. `/api/health` returned `ok`; `/api/ready` returned `ready` with database,
Redis and artifact storage checks passing. No provider calls or business service
restarts occurred. Test containers/network were removed after recording evidence.
This proves isolated startup and code loading, not real-model generation quality
or the final ordinary/strict/partial/interaction/export smoke suite.

## Final quality scorer

Future formal manifests must freeze `module_acceptance_protocol=evidence-module-v1`
and `evaluation_profile.network=false`. Run the existing source-review CLI with
`--module-quality --reviews ...` after completing source review. This combines
the unchanged RAG quality gates with model-origin successful `retrieve_evidence`
selection in at least 27/30 positive cases. A server-required backstop does not
count as model choice. Origins must be explicit; unknown tools fail the execution
evidence gate. Auxiliary reads do not substitute for evidence retrieval.

New runner reports bind the entire case result (including tool traces and latency)
and the final cost ledger, beyond the existing artifact/source-review bindings.
The supplement requires complete case coverage, finite positive case latencies,
complete provider usage, and a bound conservative total within the run ceiling.
It records p95/mean latency, visual-repair rate, input/output tokens, request count,
server-required calls and conservative CNY occupancy. This is not supplier invoice
reconciliation. Historical reports remain readable, but missing new bindings or
protocol metadata cannot satisfy final module quality; never backfill old results.

`module_quality_passed` requires both source quality and execution gates.
`module_acceptance_passed` remains false in this scorer because isolated runtime,
engineering and final authority receipts still require separate verification.
No model is called during scoring and no final cohort has been scored as passed.
Verification: 25 targeted tests passed; full offline regression **2318 passed,
15 skipped, 9 deselected**; lint and CLI help checks passed. File/log hashes are
retained in `tmp/evidence-module-score/receipt.json`. These synthetic protocol
tests are not live model-selection or semantic-quality measurements.

## HTTP/PG smoke and generation-admission correction

New ASGI HTTP tests with real isolated PostgreSQL found a real authenticated
generation-start failure without an Idempotency-Key: an import inside the optional
idempotency branch shadowed module-level SQLAlchemy `select`. The normal admission
path raised UnboundLocalError. Removing that redundant local import fixes the
existing endpoint without API/schema or authorization changes.

Six HTTP/PG cases now pass: ordinary requests with/without an idempotency key;
strict selection refusing missing consent before credential resolution; strict
selection accepting stored consent and preserving normalized no-web constraints;
persisted fact/citation/interaction roundtrip; and incomplete-evidence export
returning HTTP 409 before creating an export job. The actor and provider-credential
boundaries are controlled; SSE is not opened, no real workflow/render is started,
and rate limiting does not touch business Redis. This proves HTTP contracts, not
real-model output quality or authentication-login behavior.

`tmp/efpg2` retains the original failures and confirms cleanup. After the fix,
`tmp/efpg3` records **17 passed, 1 skipped**, real local reranking and database
cleanup with zero provider calls. The skip is the same out-of-scope parser
candidate exchange described above. Full offline regression: **2327 passed,
21 skipped, 9 deselected**, `tmp/ehttpfull.log`; six of these skips are precisely
the HTTP/PG tests separately executed above. Lint passed. Container fingerprints
now include generation/export routes, persistence, main and DB model code;
the changed generation route requires a new runtime-version check.

That version check is now complete: `tmp/ert3/receipt.json` binds revision
`91f5144d4435d9234b4a56acdaeee46b97bfc854`, both API and worker image identities,
and 15 matching code fingerprints including the corrected generation endpoint.
Health and readiness (PostgreSQL, Redis, artifact store) passed in an internal,
disposable Docker project. Cleanup succeeded; provider calls were zero. This
verifies the isolated test services, not an upgrade of business services or
real-model generation quality.

## Production budget fidelity in the evaluation runner

The benchmark previously invoked the graph directly without production's
per-workflow LLM budget scope. It now uses the same `_workflow_llm_budget`
context as generation services and records its caps, token/cost usage and
exhaustion flag with each case. The cumulative CNY authorization remains a
separate, unchanged pre-request spending control; the production workflow scope
does not authorize spending and its telemetry is not a supplier invoice.

Formal module runs must freeze workflow limits matching production settings
before execution. Missing or changed limits, missing case budget receipts or
exhaustion cannot pass the execution scorer. Historical reports are not
backfilled. Controlled tests cover inheritance, exhaustion, pre-execution
configuration mismatch and malformed receipts: **23 passed**, lint passed.
Full offline regression: **2333 passed, 21 skipped, 9 deselected**,
`tmp/ewbudgetfull.log`. Skip classification remains as described above; no
previously unexecuted integration check is silently counted as passing.
No model or embedding request was made. Runtime fingerprints above remain
applicable to service code; these later changes affect evaluation code only.

## Provisional case preparation

The tracked `agent/evals/datasets/evidence_module_candidates_20261110` annotations
now cover **30 positive questions, 10 boundaries and 113 source-qualified fact
identities**, across Julia, Kotlin and TypeScript. Positive topics are balanced
at ten each for bubble sort, BFS and Dijkstra.
The preparation command verifies the downloaded source hash and every quote's exact
canonical span using the existing bundle/span validators. Generated full draft:
`tmp/evidence-candidates-draft/all-v1.json` (the earlier BFS-only draft is retained); source
preparation: `tmp/ue-next-freeze`. Each question includes the six-document candidate
pool as authorized sources, rather than giving retrieval only the answer file.
Questions distinguish source code, documentation assertions and example expectations;
they never assert that examples were actually executed.

This is a complete case draft, not a formal frozen manifest or a measured
quality result. Self source review now includes an explicit 113-proposition
semantic inventory (`semantic_inventory.py`), checked against the distinct source
statements. Repeated queue initialization reuses the same gold identity. Document
assertions and code statements are separately qualified, rather than claiming the
document is an execution report. Draft v2 is `tmp/evidence-candidates-draft/all-v2.json`.
This is author self-review, not an independent external review. Actual delivered
claims still need their own semantic deduplication; matching multiple gold IDs
does not count as multiple distinct delivered facts. Final exposure review and
freeze remain pending.
The 18 historical directories remained
unreadable even with Windows extended paths; ACL inspection was also denied for
the current account. Access results: `tmp/evidence-exposure-recheck/directory-access.json`.
Read-access restoration was requested; until audit evidence is complete, no candidate
may be labeled independently qualified. No provider exposure has occurred.

## Partial access restoration and remaining audit

After the user ran the administrator helper, the first seven `goal95-*`
directories became readable. Its original recursive ACL backup then encountered
a synthetic long-path storage fixture under `utall9`; Windows PowerShell's
native-stderr handling terminated the helper before granting that directory.
The follow-up helper now targets only the remaining eleven directories, uses
Windows extended paths, captures native failures into logs and checks explicit
exit codes. ACL backup still precedes every grant. The long-path backup command
was verified on a newly created synthetic directory; the updated helper was
previewed under Windows PowerShell without applying ACL changes.

`tmp/evidence-exposure-recheck/restored-seven-audit.json` records an all-file
read/hash/content-reference audit of the restored seven directories: **2669 files,
zero errors, zero candidate-source matches**. The remaining eleven directories
are not treated as audited. Earlier readiness receipts retain their original
point-in-time status rather than being overwritten.

An unapproved staged fee proposal is saved in
`docs/evidence-module-paid-envelope-draft.md`, including verified official prices,
historical request counts, exact pre-request reservation formulas and stopping
rules. Its proposed ceiling is not authorization. Complete independence review
and formal freeze before presenting a final paid package; current authority
remains 25 CNY, and no model/embedding request was made.

## Completed local historical-source audit

All eighteen originally inaccessible directories are now readable. The additional
eleven-directory audit read **8160 files**, with zero errors or candidate matches.
Together the restored-directory audit covers **10829 descendant files**. A fresh
workspace-history JSON audit covers **24172 files**, checking whole-file hashes,
embedded source hash references and complete source text within decoded JSON
strings. It found zero candidate matches and zero unreadable paths. Forty-three
invalid JSON fixtures still had their bytes/hashes scanned; they are not reported
as successfully decoded manifests. All 179 previously audited manifest records
remain unchanged. Seventy-two historical source hashes do not overlap the six
candidate source hashes. The declared exclusions are this run's source
preparation, annotation drafts and audit outputs, not historical runs.

`agent/evals/datasets/evidence_module_final_20261110/source-audit.json` binds these evidence inventories,
the six candidate source identities and retained MIT license files. Independence
is verified within the local execution-history scope; it does not claim supplier
training-data independence or independent external human review. Original failed
reports and incomplete audit receipts remain intact. Formal freeze is next.

The final bundle preflight now accepts the required frozen production workflow
budget fields and rejects missing/invalid limits. This fixes a contradiction
between the runner and the older exact-profile check; it does not weaken source,
revision, no-network or quality gates. The new module protocol accepts candidate
execution only, preventing a baseline/candidate pair for this formal run.
Full offline regression: **2338 passed, 21 skipped, 9 deselected**;
`tmp/ebundlebudgetfull.log`, lint passed. Backend service fingerprints remain
unchanged; the fixes affect evaluation code only.

New three-case diagnostic suites may also freeze workflow budget fields, with
the same strict validation and pre-I/O comparison to production settings. Old
exposed suites remain readable. They cannot silently alter production limits in
a newly frozen diagnostic. Three additional controlled tests cover valid,
missing and boolean limits. Complete offline regression is **2341 passed,
21 skipped, 9 deselected**, `tmp/efreezefull.log`; lint passed. This freezes the
evaluation implementation before generating the new manifests. Cumulative
authority remains unchanged and every check so far is free of provider calls.

## Final input freeze and authorization boundary

The frozen candidate is `45abd8835018a6b0c0444c8b78c1c8a6c3d54441`, with a detached
checkout at `tmp/evidence-final-checkout-20261110`. Later documentation commits
cannot change its execution code. The complete 40-case manifest, original source
files, canonical/parsed artifacts and MIT licenses are retained under
`agent/evals/datasets/evidence_module_final_20261110`; execution copies and the
unchanged three exposed diagnostics are in `tmp/evidence-final-freeze-20261110`.
All sources, precise gold spans, model configuration and production workflow
caps are bound before provider exposure. Local reranker revision and all five
model-file hashes were verified through the checkout's link to the existing
cache; nothing was downloaded.

`docs/evidence-module-final-freeze-2026-11-10.json` binds preflight receipts and
input digests. Formal **zero-fee** preflight passed with 6 documents and 113 gold
identities. Diagnostic preflight fails only with
`development_stage_balance_insufficient`; this is not a quality failure or a
reason to spend the old residual balance. Both receipts explicitly deny budget
authorization. The existing `source-bound-refusal-v2` protocol is frozen for the
10 boundaries: truthful refusal is mandatory; independently checked supported
counterevidence may remain. Recall retains the existing pre-expansion top-five
protocol. The compatibility `baseline_revision` metadata names the same code;
module preflight forbids baseline execution, so no paired run is planned.

The final proposed package is 17 additional CNY, cumulative ceiling 42 CNY,
with hard stage allowances 1.5 diagnostic / 15 formal candidate / 0.5 embedding.
The existing 0.510511 CNY residual remains unallocated. These are stopping
envelopes, not a promise that the 40-case run fits. No increase or stage
reallocation is made without explicit authorization, and failure stops before
the next request. All live diagnostic/quality/source-support gates remain
unmeasured. This freeze is readiness evidence, not final acceptance.

## Authorized online execution, 2026-11-10

The user explicitly approved up to **17 additional CNY**, raising the cumulative
ceiling to **42 CNY**. The existing `tmp/ue25/authorization.sqlite3` was backed up
and updated atomically, preserving every historical reservation and settlement.
Policy `final-module-42cny-20261110-45abd88` assigns remaining hard allowances of
1.5 CNY diagnostic generation, 15 CNY formal candidate generation, 0.5 CNY shared
embedding, and zero baseline/reserve. The 0.510511 CNY residual is unallocated.
`docs/evidence-module-authorization-2026-11-10.json` binds the explicit consent,
backup digest, policy and preserved accounting counts. Earlier freeze/readiness
receipts retain their original unapproved point-in-time status.

The authorized three-case preflight passed with the same suite digest and fixed
`45abd88` checkout. Official prices were rechecked on the execution date, with
the retained conservative accounting rates unchanged. The paid diagnostic is
started once; all three must be reviewed passing before any formal-cohort run.
No quality gate is claimed passed from authorization or process startup alone.

## Diagnostic failure and free scope-presupposition correction

The first live diagnostic at `45abd88` failed and stopped the run. The other two
diagnostics and formal 40-case cohort were not executed. Its 52 provider requests
(13 generation, 39 embedding) conservatively occupied **0.2338605 CNY**, with
complete usage receipts and temporary database cleanup verified. Cumulative
occupancy is **24.7233495 CNY** under the 42 CNY ceiling. Supplier invoices have
not been checked. The immutable bound result summary is
`docs/evidence-module-diagnostic-result-2026-11-10.json`.

Planner changed the teacher's command-line branch question into branching on
command-line arguments and assumed C/C++ prerequisites. Retrieved Ruby evidence
contained `if $0 == __FILE__`, but the narrowed g1 question remained missing.
Delivery was correctly marked incomplete. The supported visual advisory is not
an overall pass, and no visual binding repair was exercised in this case.

The free correction makes prerequisites and risk notes visible to the existing
scope reviewer and binds them into its input digest. Planner/reviewer instructions
explicitly preserve unknown implementation context and reject ungrounded
narrowing through language, input mechanism, branch count or environment. There
is no new model call, keyword blacklist, automatic goal deletion or changed
source authority. Existing bounded replan/review remains mandatory.

The minimal recorded failure is retained separately from original artifacts.
Controlled replay verifies visibility, digest invalidation and one repair plus
fresh review; it does not prove actual model discrimination. Full offline
regression: **2345 passed, 21 skipped, 9 deselected**, `tmp/escopeassumefull.log`.
Runtime-harness tests: **4 passed**; lint passed. Runtime fingerprints now also
include `agents/prompts.py`, since it affects actual generation. The corrected
production code requires a fresh isolated runtime check before revalidation.
No paid retry is launched automatically; the old frozen cohort/result receipts
remain unchanged and cannot be spliced into a new candidate's quality result.

The corrected `8619bb1` runtime verification now **passed and cleaned** its
disposable project (`tmp/ert4/receipt.json`). Both API and worker matched all
16 current host file hashes, including Planner prompts; health/readiness passed,
with zero provider calls and no business-service restart. This proves isolated
code loading and startup, not live scope discrimination or overall quality.

`docs/evidence-module-revalidation-ready-2026-11-10.json` binds the new candidate,
runtime receipt, both passing zero-fee preflights and unchanged accounting.
The three diagnostic questions, formal 40 questions, source set and gold facts
are unchanged. Old failed reports and frozen manifests remain intact. Proposed
revalidation uses a **1.2 CNY total run cap** within the existing 1.267317 CNY
development remainder, plus the existing embedding-stage control; no additional
funding, stage reallocation or cumulative-limit increase is requested. Every
request remains subject to both the run cap and original shared ledger.
All three diagnostics must pass source/range/visual review before formal use of
the untouched cohort. Because the approved plan expressly forbids automatic
whole-case retries after failure, explicit confirmation of this new arrangement
is pending. No paid revalidation has started and no quality gate is newly passed.

## Confirmed revalidation failed before second scope review

The user approved the new 1.2 CNY arrangement. Its first diagnostic at `8619bb1`
failed with `scope_repair_dropped_required_question`, then stopped; the other
two diagnostics and formal cohort were not executed. Cost was **0.068845 CNY**;
database cleanup and complete usage receipts are recorded in
`docs/evidence-module-revalidation-result-2026-11-10.json`. Cumulative conservative
occupancy is **24.7921945 CNY**, remaining **17.2078055 CNY**, within the unchanged
42 CNY ceiling. No invoice verification or quality pass is implied.

The recorded repair retained protected question text and material kind but
shortened its original teacher quote to a contained span. The pre-review guard
only allowed expansion, producing a false rejection before second review. The
free correction allows either nesting direction only for unchanged question and
kind, with a nonempty quote. It does not accept the plan: the existing fresh
review and one-repair limit remain mandatory. No goals are deleted automatically.
Historical failures remain intact. Seven controlled replay tests cover the
observed contraction, changed/deleted questions, kind changes, empty/unrelated
quotes and a second review that still rejects. Full offline regression:
**2352 passed, 21 skipped, 9 deselected**, `tmp/eanchorfull.log`.
The runtime verifier now also fingerprints `services/scope_planning.py` (17
files total); a fresh runtime check is required for this new production change.
No additional paid retry starts automatically after this failure.

The anchor-corrected `5fab7a9` isolated runtime now passed and cleaned
(`tmp/ert5/receipt.json`): API/worker each matched 17 host file fingerprints,
health/readiness passed, provider calls zero. The fixed checkout and new
version-specific diagnostic/formal inputs also passed both zero-fee preflights.
Original questions, gold and sources are unchanged, and previous failed runs
remain intact. `docs/evidence-module-anchor-revalidation-ready-2026-11-10.json`
binds the evidence and proposes three diagnostic workflows with a **1.1 CNY
total cap including embedding**, within the remaining 1.199604 CNY development
allowance. No funding increase or allocation change is needed. A new explicit
confirmation is pending because the previously approved attempt stopped on
failure and did not authorize automatic retries. Formal execution and all final
quality gates remain unexecuted/unverified.

## Anchor-fix revalidation: two deliveries, third budget-stopped

After explicit user confirmation, the 1.1 CNY run at `5fab7a9` processed all
three diagnostics. Ruby and BFS produced complete citation-checked artifacts
with supported visual advisories. Self source review checked the exact quoted
source strings and required answers, with no fabricated execution claims
observed. Ruby exercised one existing-fact binding repair followed by fresh
visual review; its final artifact retained interaction buttons. The initial
artifact was not independently saved in the case result, so no independent
before/after visual-structure comparison is claimed beyond the server guard.

Dijkstra obtained facts for both assignments, the return variable and the
documented all-visited result, but its next full provider reservation could not
fit the remaining run budget. It retained partial facts and prohibited complete
export. This is **budget-stopped non-delivery**, not a demonstrated semantic
model failure. Conservative occupancy for this run is **0.7041445 CNY**, below
the cap; a full next-request reservation can still exceed the residual budget.
The temporary database was cleaned and the formal 40-case cohort was not run.

`docs/evidence-module-anchor-revalidation-result-2026-11-10.json` binds original
reports, usage and the two source reviews. Cumulative conservative occupancy
is **25.496339 CNY** under the unchanged 42 CNY ceiling. Development allowance
remaining is **0.496722 CNY**, embedding **0.496428 CNY**, formal candidate
**15 CNY**. The original two passing deliveries are not a complete three-case
pass or formal quality result. No failed report was rewritten and no new paid
retry, cap increase or reallocation has been performed. A revised execution
arrangement must address the pre-request reservation headroom before retrying.

## Diagnostic pass followed by failed formal cohort

The user approved 1.5 additional CNY, raising the existing ledger ceiling to
43.5 CNY and extending only the diagnostic allocation. Receipt:
`docs/evidence-module-authorization-extension-2026-11-10.json`. The new 1.5 CNY
diagnostic run completed all three cases at `5fab7a9` for **0.862382 CNY**.
All three passed bounded source/range/visual review, explicitly labeled self
source review, not independent quality acceptance. Receipt:
`docs/evidence-module-diagnostics-passed-2026-11-10.json`.

The first formal candidate cohort then ran once under the approved 15 CNY
generation limit. It stopped after **8 processed cases** because **4 positive
cases could not deliver completely**; even if all remaining positives completed,
the maximum would be 26/30, below 27/30. The remaining **32 cases were not run**.
This is a failed, incomplete acceptance run, not a scored passing cohort.

Observed failures: `ev_bfs_02` scope review unavailable/failed;
`ev_bfs_03` missing ordering component and an added source-reading premise;
`ev_bfs_07` and `ev_bfs_08` rejected generated citation bindings despite populated
fact packs, producing incomplete fallback deliveries. Free diagnosis must
determine their causes before a new proposal; none is silently waived.

Formal conservative cost: **2.219162 CNY**. The original report and shared ledger
are bound by `docs/evidence-module-formal-result-2026-11-10.json`; cleanup passed.
No complete recall/coverage/support/tool-choice aggregate, ten-boundary result
or 100-distinct-delivered-fact review exists for this incomplete cohort. No final
module acceptance or quality-improvement claim is made.

All six sources were processed by provider embeddings in formal indexing. Their
exposure is retained separately for future independent-source eligibility; the
original frozen manifests and gold remain unchanged. They cannot later be
presented as never-used sources for a new independent cohort. No automatic
rerun or additional paid execution follows this failed formal attempt.

## Free replay diagnosis: valid JSON mistaken for a fenced wrapper

Saved responses 137/138 (case 07) and 160/161 (case 08) are valid complete JSON
objects and contain valid current-pack fact identities. The old parser searched
for Markdown fences before parsing the complete object, so fences *inside JSON
string values* were mistaken for the provider's outer wrapper. All four raw
responses reproduced rejection without supplier access. The Coder then exhausted
its existing retry and used fallback frames; this was not proof that the model
selected invalid fact identities or that finalization dropped them.

The correction parses complete JSON first, and recognizes an entire outer
Markdown wrapper before considering recovery heuristics. Literal source content
is preserved, including nested fences and BOM/NUL string values. Fact/catalog
validation and rejection-history preservation remain unchanged. Four saved
payloads with provenance plus six offline tests are retained. Full offline
regression: **2358 passed, 21 skipped, 9 deselected**, `tmp/efencefull.log`;
lint passed. Runtime fingerprints now also cover `agents/llm_client.py` (18 files).
This engineering replay does not replace the failed formal result or establish
live quality improvement; a new production runtime check is still required.

Case 02 separately returned forbidden extra `necessity_note` fields in its scope
response; strict validation correctly rejected that contract. A bounded schema
recovery path remains to be evaluated without silently ignoring unknown fields.
Case 03 added a source-reading convention as a required applicability premise,
and missed an ordering component. Those issues remain unresolved in this patch.
No new paid call, budget change, gold edit or formal rerun occurred.

## Bounded scope-response contract recovery

The recorded case-02 response contains forbidden extra `necessity_note` fields.
They remain invalid; no field-stripping or permissive acceptance was added.
Scope review now supplies its existing strict validator to the structured-call
helper, so a parsed but contract-invalid response can use the helper's already
existing maximum of two attempts. Contract recovery retains the original output
token cap, request budget and usage recording. Exhaustion still fails closed.
Valid semantic vetoes return immediately to the original scope replan; the helper
does not retry them to obtain a favorable judgment. Coded business/budget errors
propagate immediately even when they inherit ValueError.

The saved malformed response and five new controlled tests cover successful
bounded recovery, one/two-attempt exhaustion, semantic veto and budget stop.
Targeted scope/client regression: **72 passed**. Full offline regression:
**2363 passed, 21 skipped, 9 deselected**, `tmp/eschemaretryfull.log`; lint passed.
All supplier interactions in these tests are mocked. Current production changes
still require a fresh runtime verification before any paid revalidation. Case-03
source-reading-premise classification and ordering coverage remain under free
diagnosis; no overall quality improvement or final acceptance is claimed.

## Case-03 free replay: source convention and canonical text positions

The initial fact response answered all four requested components. Its ordering
fact explicitly said file-writing order, but advisory review rejected it because
its two exact quotes were separate chunks. Repair retained only two statements'
order and correctly remained incomplete. All original failures/reviews remain
unchanged. The additional source-reading premise was also unnecessary.

Scope instructions now distinguish following the specified implementation's
writing order from an independent applicability question, while preserving
explicit comparisons with execution order and real algorithmic conditions.
This is guidance, not a deterministic semantic classifier or automatic deletion.

Review input now exposes canonical character positions only for exact structured
chunks passing the existing canonical-range validator and matching the cited
source/version/chunk, locator and quote. Positions retain source/version/section
identity. They may support text ordering only within the same canonical section;
they cannot establish adjacency, missing intervening text, control flow or actual
execution order. Quotes remain separate and unchanged. No continuous excerpt is
fabricated, no unsupported verdict is overridden, and semantic review remains
advisory. Legacy or inconsistent chunks receive no position metadata.

The minimal recorded source/review fixture and nine new offline tests preserve
provenance and the Julia MIT notice. Targeted regression: 33 passed; runtime
harness tests: 4 passed. Full offline regression: **2372 passed, 21 skipped,
9 deselected**, `tmp/etextorderfull.log`; lint passed. All checks were free.
These results establish engineering behavior, not that a real model will now
classify or answer the case correctly. The failed formal result is unchanged.
Runtime verification will cover 20 files, including the parser, scope rule and
new position helper. No paid retry, budget increase or final acceptance occurred.

## Repaired runtime verification (c98815d)

`tmp/ert6/receipt.json` passed and cleaned its disposable test project. API and
worker used the same image; 20 direct file fingerprints matched, health/readiness
passed with PostgreSQL, Redis and artifact-store checks. An additional networkless
container verified the changed evidence-review module in that exact image (21
related files in total). Future harness runs include that module directly.
No production service was restarted or deployed and no provider call was made.
Receipt hashes and the offline log digest are saved in
`docs/evidence-module-runtime-repair-verification-2026-11-10.json`.

The shared 43.5 CNY ledger still conservatively occupies 28.577883 CNY, leaving
14.922117 CNY. This balance does not authorize automatic retries after the failed
formal run. Further live diagnostics need a concrete reviewed retry arrangement;
a fresh independent formal cohort needs new eligible sources and a new freeze.

## Recorded-failure-only development replay preflight

A separate `teaching-rag-failure-retest-v1` preflight can select three recorded
failures from one topic. It requires a bound previous failed report and manifest,
unchanged questions, topics, source selections and constraints, and explicit
`known_delivery_failure` records. The original three-topic diagnostic contract
is unchanged. Already-exposed sources, production budgets, stage balances,
no-network constraints and the 1.5 CNY maximum remain enforced. Preflight never
authorizes payment or turns development replays into independent formal runs.

This permits a focused proposal for ev_bfs_02, ev_bfs_03 and ev_bfs_07 rather than
paying to repeat three unrelated previously passing tasks. Case 08 shares the
saved JSON-parser failure and remains covered by free replay. New harness tests:
23 passed; full offline regression: **2379 passed, 21 skipped, 9 deselected**,
`tmp/efailurepreflightfull.log`; lint passed. Paid replay consent is still pending.

## Focused retry proposal after failed formal run

The development-only suite at `tmp/evidence-failed-three-retest-20261110` freezes
unchanged ev_bfs_02/03/07 questions against revision 69f0d05. Read-only preflight
passed with zero provider calls. A detached execution checkout is prepared;
all 21 production files match the verified c98815d image after newline
normalization. The suite binds the original failed report and original manifest.
The proposed combined generation/embedding hard cap is 1.1 CNY, within the
existing 43.5 CNY ceiling, with no new funds or stage reallocation. First failure
or unreservable request stops execution; no whole-case automatic retry.
Explicit retry consent remains pending. This proposal does not authorize a new
formal run. See `docs/evidence-module-failed-three-retry-proposal-2026-11-10.json`.

Separately, seven unprocessed MIT candidate documents from R/Dart/Elixir have
been acquired at pinned upstream commits and locally parsed. They are not yet
an independent formal cohort: full historical audit, new annotations and freeze
are incomplete. Go/Rust and historical main C-Sharp candidates matched exclusion
hashes and were rejected. No new corpus has been sent to a model or embedding API.

## Focused retry authorization and automatic approval stop

The user approved the focused 1.1 CNY retry within the existing 43.5 CNY ceiling.
The paid command was then rejected by automatic approval before execution because
the consent did not explicitly name the DeepSeek and Dashscope data destinations.
No execution log or paid output directory was created. No indirect execution or
workaround was attempted. Destination-specific consent has been requested for
only the six public MIT source files and three frozen questions. The run remains
unstarted; no additional fee was incurred. The local reranker cache junction is
prepared without downloading or provider access. See the private local receipt
`tmp/evidence-failed-three-retest-20261110/approval-rejection.json`.

## New candidate history audit progress

The zero-cost candidate audit scanned 32,410 historical JSON files with no raw,
parsed or canonical hash matches for the seven R/Dart/Elixir documents. Initial
34 read errors were rechecked with Windows extended paths; 32 were resolved,
including two long-path JSON artifacts. Two pytest output roots remain unreadable
(`.pytest-tmp` and `agent/.pytest-tmp`) even in elevated read-only checks. They
cannot silently be excluded or presumed irrelevant. Independent eligibility and
formal freeze remain unproven; no permission changes were made. Receipt hashes:
`docs/evidence-module-independent-candidate-audit-progress-2026-11-10.json`.
Destination-specific provider consent remains pending and the focused paid retry
has not started. No budget change or further supplier charge occurred.

## New BFS annotation draft (free preparation)

Ten new candidate BFS cases contain 40 source-qualified proposition identities
from the R and Dart documents. Each quote is an exact canonical substring;
function-local ranges were checked to avoid accidentally citing another
function's repeated initialization. The draft and range-review result remain
separate, with SHA-256 receipts in
`docs/evidence-module-next-annotations-progress-2026-11-10.json`.
This is partial self-reviewed preparation, not frozen formal gold or delivered
fact review. Sorting/Dijkstra/boundary drafts, global semantic deduplication,
historical eligibility and final freeze remain incomplete. No supplier call
occurred; the focused paid retry still awaits destination-specific consent.

## New sorting candidate annotations (free)

Ten sorting candidate cases add 38 distinct source-qualified draft propositions
from the R, Dart and Elixir files (20 positive drafts / 78 provisional identities
together with BFS). Exact canonical quote ranges pass; Dart CRLF bytes remain
unchanged, with quotes adapted to the actual canonical text rather than rewriting
sources. Signature, loop, swap, early-exit, example expectation and recursion
questions retain implementation limits; none asserts measured execution.
Semantic deduplication, final source review, Dijkstra/boundary drafts, historical
eligibility and formal freeze remain pending. Hash receipts are saved in
`docs/evidence-module-sorting-annotations-progress-2026-11-10.json`.
No provider call occurred; external-destination consent remains pending after
the automatic approval rejection. The paid retry is still unstarted.

## New Dijkstra candidate annotations (free)

Ten new Dijkstra drafts add 39 source-qualified provisional identities covering
queue operations, initialization, extraction, visited/adjacency guards,
relaxation and path reconstruction. All quote ranges match canonical bytes;
path reconstruction citations are restricted to that function. Combined drafts
now contain 30 positive cases (10/topic), with 117 provisional identities before
final semantic deduplication. These are code-expression explanations, not claims
of actual execution or universal algorithm correctness. Receipt hashes:
`docs/evidence-module-dijkstra-annotations-progress-2026-11-10.json`.
Boundaries, final source review, historical access gaps and formal freeze remain
pending. No paid supplier call occurred. Destination-specific consent remains
pending following the automatic approval rejection.

## Complete next-cohort draft, not frozen

The free preparation now contains 30 positive cases (10/topic), ten boundary
cases, seven pinned documents and three source collections. All 117 provisional
source-qualified gold identities pass the existing exact canonical range
validator and the source bundle raw/parsed/canonical integrity checks. Boundaries
cover absent user inputs, unavailable executions, dependency internals,
unwarranted guarantees and cross-account/private-source requests. No gold or
constraints have been supplied to a model, and no provider call occurred.

This is still a draft: semantic deduplication/final source review, the two
unreadable historical roots, formal eligibility and code/model/protocol freeze
remain unresolved. 117 draft gold identities are not 117 reviewed delivered
facts. The original failed cohort is unchanged. Receipt:
`docs/evidence-module-next-complete-draft-2026-11-10.json`.
The focused paid retry remains unstarted pending the already requested explicit
DeepSeek/Dashscope destination consent after automatic approval rejected it.

## Conservative semantic inventory of the new draft

Self source review retains all 117 original required answers and exact source
ranges. For proposition diversity, three condition/action fragment sets are
conservatively grouped: Dart early exit, Elixir termination branches, and the R
unreachable-path return. This yields **113 conservative proposition groups**;
no question, source span or required answer was removed. Inventory digest and
review basis: `docs/evidence-module-next-semantic-inventory-2026-11-10.json`.
These draft groups cannot be counted as actual delivered facts. Live outputs
still need their own claim deduplication and at least 100 distinct supported-fact
reviews. Independent source eligibility/freeze is still blocked by unreadable
history roots. Paid retry remains unstarted pending explicit external-destination
consent after automatic approval rejected the execution command.
