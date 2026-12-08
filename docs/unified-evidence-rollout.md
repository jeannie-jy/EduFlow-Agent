# Unified evidence retrieval rollout

## Current orchestration

Network query planning now uses the Knowledge model for unresolved components,
with server-side validation and automatic execution. See
[model-generated web queries](model-generated-web-queries.md) for the privacy,
budget, failure and offline smoke contract. The old public-topic whitelist is
removed from web planning only; local lexical aliases remain.

At the user's explicit request, unified evidence orchestration is now the only
Knowledge entry. There is no rollout/Agentic entry-selection switch. Restart API
and task-worker processes to load this code; this change does not deploy or
restart services automatically. No upload/parser/index-schema change is involved.
Ordinary and enhanced algorithms remain behind the same evidence session.
The old knowledge_search handler and registration are removed; historical traces
and citations remain readable. Network permission, resource limits and tool
execution controls remain independent.

This is a user-requested architectural cutover, **not online quality acceptance**.
Earlier failed/incomplete online reports below are preserved as historical
records. Their references to disabled gray switches describe that historical
revision, not the current code. Remaining generation-quality defects are not
claimed fixed. There is no new paid acceptance authorization.

Cutover verification: **2287 passed, 15 skipped, 9 deselected** in the full
offline/non-render regression (`tmp/unified-cleanup-done.log`, 85.08s). The three
acceptance/retest CLI help checks pass without the removed entry switch. The
registry rejects execution of historical `knowledge_search` as
`denied / TOOL_NOT_ALLOWED`; historical trace grading remains supported.
The updated interview script describes the unified code path. No paid model
calls or deployment/service restarts were performed for this cutover. Existing
API/task-worker processes must reload this revision to use the new code.

## Scope and frame binding repair (2026-11-09)

The sole unified entry is retained. New scope reviews use explicit teacher-task
relations and exact teacher quotes; necessary decomposition also requires a
necessity explanation. Extra/uncertain relations veto acceptance even when the
reviewer's verdict says supported, and do not become protected requirements in
the existing single replan. The production model boundary requires these fields;
historical v2 receipts remain readable, while new relation receipts use v3.
Quotes and model judgments remain diagnostics, not proof of semantic alignment.

Visual review can suggest existing fact IDs for rejected frames. A binding-only
repair retains the original IDs, view, state, animations and interaction, and
reassembles narration/citations through the existing source-bound citation gate.
It requires another full visual review. Unknown/duplicate IDs, more than eight
selected facts, changed views or failed citation checks cannot produce a complete
delivery. Binding repair and the existing restricted static excerpt repair share
one attempt (at most two visual reviews); no retrieval, new facts, or budget reset
is introduced. A failed binding repair cannot fall through to static repair.

Offline transport/contract tests include a minimal reproduction of the historical
Ruby input/call/print binding mismatch. These controlled verdicts are not actual
model accuracy measurements. Targeted regression: **100 passed** (`tmp/rb4-tests.log`).
Full regression: **2301 passed, 15 skipped, 9 deselected** (`tmp/rbfull2.log`).
Earlier failed test attempts are retained, not overwritten. Receipts and source
hashes are saved under `tmp/scope-binding-fix`.

Read-only Compose inspection succeeded: task-worker was exited, with no running
API observed. A loaded application revision was therefore not verified. No
service was deployed/restarted and no provider/embedding call was made. The user
selected free verification only; the cumulative ceiling remains 25 CNY. Online
validation of these changes is outstanding and requires separate paid approval.
The earlier proposal to increase the ceiling to 27 CNY was not approved.

## Historical acceptance decision (2026-11-09, Asia/Shanghai)

**Not ready for gray rollout.** The restored approval quota and PostgreSQL
allowed the bounded diagnostic to finish; neither remains the current blocker.
The cumulative 25 CNY authorization conservatively occupies **24.489489 CNY**,
leaving **0.510511 CNY**. This is reservation/confirmed-usage accounting, not a
supplier-invoice reconciliation. No further paid calls were started afterwards.

The user explicitly declined the proposed additional 25 CNY package on
2026-11-09 (Asia/Shanghai): the cumulative ceiling remains **25 CNY** and no
new paid acceptance run will start. The existing ledger and historical proposal
are unchanged; the decision receipt is `tmp/ue25/next-package-declined.json`.
The goal remains blocked, not complete, and gray rollout remains disabled.

After the goal was resumed without additional paid authorization, a free audit
found that the generic EduFlowBench comparator could report success for empty
reports by skipping every required metric. Required missing/non-finite metrics
now fail comparison; optional missing metrics remain skipped and an explicit
`comparison_complete` records whether all comparisons were measurable. Existing
regression thresholds are unchanged. An actual CLI check rejected two empty
reports with exit 1 and four required failures (`tmp/compare-guard-acceptance`).
This closes a comparison-evidence gap; it does not supply any missing online
teaching acceptance or authorize activation. No provider calls were made.
Related offline regression: **41 passed** (`tests/test_eduflowbench.py`), including
nine comparator checks. Sandboxed async runs were stopped after a traceback
located a block in Windows `socket._fallback_socketpair` during event-loop
creation, before the async test body. The same test file passed with local socket
access; no application or evaluator behavior was bypassed to obtain the result.
Full current-revision offline verification at `0450b3c`: **2287 passed,
15 skipped, 9 deselected**, `tmp/unified-offline-comparison-final.log` (98.66s).
The log hash is retained in `tmp/compare-guard-acceptance/full-regression-receipt.json`.
The current Docker daemon was unavailable during a read-only service check, so
this is not a fresh PostgreSQL or live-container switch verification. Source and
Compose defaults remain false; no activation was performed. Eight earlier
acceptance/accounting receipts are hash-bound in `readiness-evidence-index.json`
in that same directory. Online quality and paid-authorization limitations persist.

The exposed three-case development replay at `3e359e7` is preserved in
`tmp/ue25/controlprojection2`. All three workflows returned, but only the matrix
task structurally completed. Ruby exercised the reviewed delivery-control
projection, then failed per-frame visual support: the sequence view used an
input-reading step without selecting that step's fact. Its original draft had
interaction hooks, so the static source-view replacement was correctly blocked.
BFS introduced an unrequested source/document consistency question, retained
missing component `g3.c1`, and failed visual review. Neither failure is waived.
The isolated database was cleaned. The report and artifacts are hash-bound in
`tmp/ue25/control-projection-terminal-audit.json`; no old report was rewritten.

Subsequent changes add an explicit static-repair skip reason and clarify shared
generation/planning instructions: every displayed step needs a selected fact,
conditional gap reporting does not require inventing missing evidence, and
explaining source and documented examples does not automatically request a
consistency proof. These changes have **offline verification only**, not actual
model confirmation. Full offline regression: **2279 passed, 15 skipped,
9 deselected**, `tmp/unified-offline-final-diagnostics.log`; targeted scope and
visual regression is recorded separately in `tmp/unified-offline-final-targeted.log`.

The remaining balance cannot fund a complete frozen baseline/candidate replay.
Any additional paid package requires a new explicit cumulative budget approval.
Even with more budget, diagnostic and complete independent quality gates must
pass before activation; engineering checks alone do not authorize gray rollout.

Free preparation while budget approval is pending is preserved under
`tmp/ue-next-freeze`. Six C++ candidates were excluded because their exact hashes
occurred in historical artifacts. Six replacement sources from three MIT
collections were downloaded at fixed commits and parsed without provider calls.
No match was found in 179 accessible historical manifests/acquisition/suite
records. However, 18 historical directories remain unreadable even with the
approved read attempt, so the exposure audit is explicitly incomplete. The
replacement bundle is **candidate preparation, not a formal independent freeze**;
it has no completed 40-case gold annotation or online result. Its receipt is
`candidate-source-preparation.json`. It cannot satisfy an acceptance gate.

## Execution contract

Planner emits the existing bounded, topic-bound query plan. Older plans missing
the field get one bounded compatibility model call; malformed or stale plans are
rejected rather than replaced. Project ownership is checked before this call.

Knowledge offers `retrieve_evidence(query, goal_ids?)` plus permitted read-only
auxiliary tools. Identity, source policy, material consent and execution budgets
are server-owned. Strict selected-material requests cannot use material_lookup
to read additional owner materials. Model calls are distinguished from the
required server backstop using `invocation_origin`.

Routing counts material goals and their required/premise components:

- No material goal: not_required, without searching.
- One goal/one component: basic library retrieval, not the unversioned seed table.
- Multiple goals or components: existing goal-scoped agentic retrieval.
- Empty basic results, or diagnostic missing/conflicting components: one upgrade
  focused on affected goals. Assessment failure or infrastructure failure is not
  evidence absence. An assessment is not a semantic correctness certificate.

The session lock, cache, deadline and upgrade state are shared by concurrent
tool requests. Upgraded sessions cannot start the fact-revision retrieval loop;
sessions initially using enhanced retrieval retain the existing two focused
repair slots. Explicit later tool requests stay within tool-call limits and do
not reset either counter. Web supplementation remains permission-gated and
retains the existing provider budget checks.

Full evidence lives in a request-scoped session. Tool-message truncation never
replaces the server catalog. Repeated results are identity-deduplicated and
packed within the context budget before facts are bound to the final catalog.
During fact repair, existing protected-fact evidence merge rules remain in force.

## Verification and release gates

Post-repair targeted run at `5bef1c3` (`tmp/ue25/visualrepair1`) returned two of
three workflows: the former BFS-document-example and matrix-Dijkstra visual
failures passed structural citation/visual review; the Ruby CLI task was rejected
at scope review. Neither successful case exercised the source-view repair.
This exposed-source diagnostic is not full or independent quality acceptance.
Its conservative cost was 0.586231 CNY, cumulative **23.6501605 CNY**, leaving
**1.3498395 CNY** of the authorized 25 CNY. The isolated database was deleted.
Receipt: `tmp/ue25/visual-repair-terminal-audit.json`.

The Ruby final review supported all teaching components but explicitly typed a
remaining component as delivery_control. Unified execution now has a final
typed projection after the existing one replan/two review bound. It preserves
that teacher instruction in delivery_controls and removes it only from the
material evidence query contract. The projection retains an explicit old/new
component mapping, original review, and both input bindings. It is marked as a
derived existing review, not a new independent model judgment. Content vetoes,
missing questions, applicability premises, orphaned dependencies and stale
review receipts cannot be projected away. No model or retrieval call is added.
Legacy execution does not enable this projection. Compact generation receives
the retained delivery instructions. Full offline verification: **2279 passed,
15 skipped, 9 deselected**, `tmp/unified-offline-control-projection-final.log`.
The old Ruby failure remains unchanged; actual-model validation is pending.

The automatic approval-service quota recovered before the second independent
attempt; the earlier quota failure below is historical, not a current blocker.

Second independent attempt (`tmp/ue25next/manifest.json`, 115 gold facts,
balanced 30 positive/10 boundary tasks, revision `9aa268b`): **not accepted**.
Baseline stopped at its 4.95 CNY request-reservation cap after processing 22
cases (20 returned workflows). Candidate processed 29 (28 returned workflows)
before the futility funding stop took effect. Five positive artifacts already
had incomplete deliveries; the 90% delivery gate was impossible. Both isolated
databases were deleted. Receipts: `tmp/ue25/second-futility-stop.json` and
`second-terminal-audit.json`. Cumulative conservative occupancy is **23.0639295
CNY**, leaving **1.9360705 CNY** under the 25 CNY ceiling. Local run ledgers can
include denied pre-I/O reservations absent from the global ledger; do not sum
local run reservations as if they were supplier charges.

The next generic corrections preserve validated E source aliases and stable
identities when projecting evidence into R-numbered visual-review excerpts,
and share the same fact presentation rule across full and compact/batched
generation. No new source text or permission is added by the alias mapping.
The shared rule also keeps internal reference IDs out of visible teaching
tables and delivery-control statements out of mathematical formulas.

Unified execution may repair one rejected source-only view when its component
plan contains only material goals, all facts are covered, no assets/parameters/
interaction hooks are present, and the rejected objects are static source
presentation types. The repair uses the same fact IDs, narration and exact
quoted evidence to make source excerpt/code/table views. It does not retrieve
again, replace simulations/graphs or reset retrieval budgets. A fresh bound
visual review is mandatory; rejection, uncertainty or budget failure remains
unexportable. The initial rejected review is retained in repair history.
Legacy execution retains the single-review behavior during the gray stage.
Offline verification: **2269 passed, 15 skipped, 9 deselected**,
`tmp/unified-offline-visual-repair-final.log`. These changes have not yet passed
full online acceptance and are not retroactively attributed to either run.

Latest actual-model diagnostic at `cbe6a66`, `tmp/ue25/scopekind1`: **not
accepted**. BFS passed structural citation checks, but bubble-sort retained a
missing source-completeness premise; Dijkstra also retained that premise and
stopped generation at the 0.9 CNY run's next-request reservation gate. The
reviewer labeled source completeness as applicability despite the new prompt.
It also still admitted conditional gap discovery as teaching content. Thus the
new classification contract is an additional guard, **not a proven resolution
of the planning defect**. No quality improvement or gray readiness is claimed.
The run conservatively occupied 0.763282 CNY; the isolated database was deleted.
Cumulative occupancy is **11.0306855 CNY**, leaving **13.9693145 CNY** under the
authorized 25 CNY ceiling. Provider invoices have not been independently checked.
See `tmp/ue25/scope-kind-terminal-audit.json` for cumulative accounting and raw
diagnostics. Prior reports are not rewritten.

Further new-source acquisition encountered an automatic approval-service usage
limit. The rejected action was a read-only Ruby repository directory request;
it did not execute and was not judged unsafe. No alternative route was used to
bypass that approval failure, and no new paid run was launched afterwards.

Zero-cost diagnosis of the three diagnostic outputs is bound to the raw files
in `tmp/ue25/planning-vs-retrieval-diagnosis.json`. Final contexts contain all
four gold source ranges for each task; bubble-sort also has all four in initial
top five. Its four requested content components have accepted fact bindings;
only the added source-completeness premise remains missing. Dijkstra initial
top five covers three of four, while restored final context covers four. This
isolates a planning failure without claiming full-suite recall or entailment.
The shared scope instruction is further clarified with a counterfactual:
assuming the entire supplied document is readable, a domain applicability
condition must still affect the taught conclusion's validity. Evidence access
or source completeness alone is not such a condition. Explicit user requests
to audit source coverage remain teaching questions. This latest prompt change
is **not online validated** and must not be attributed to earlier runs.

Current decision: **do not enable gray rollout**. Engineering regressions and
isolated PostgreSQL checks have passed; complete online source-support,
required-answer coverage, delivery, boundary, model tool-selection, latency and
cost comparisons have not. No diagnostic success overrides those missing gates.
The user subsequently authorized an additional 15 CNY, raising the cumulative
ceiling to **25 CNY**. `tmp/ue25/authorization.sqlite3` carries forward the exact
6.3771395 CNY earlier conservative occupancy; the old 10 CNY ledger's unused
allowances were closed. The rollover receipt is `tmp/ue25/execution-proposal.json`.
No old charges were released and the historical 50 CNY ledgers are not reused.

The first new independent attempt used six previously unexposed JavaScript/C#
files, 108 source-qualified gold facts and 40 frozen tasks, revision `88776d3`.
Four candidate positive artifacts failed complete delivery in the first five
positives, making the frozen 90% gate impossible (at most 26/30). Further stage
allowances were withdrawn; already reserved requests settled before both runners
terminated and deleted their isolated databases. Baseline processed 14 cases
(10 returned workflows), candidate 7 (6 returned). This is an early failed
attempt, not a complete quality score. Cumulative conservative occupancy after
settlement is **10.2674035 CNY**, leaving **14.7325965 CNY** under the ceiling.
Receipts: `tmp/ue25/futility-stop.json`, `first-attempt-terminal-audit.json`.

Diagnosis found conditional delivery controls and source-reading preparation
promoted into material requirements/premises. A generic fix reuses the existing
scope-review call to classify each component as teaching_content, applicability,
delivery_control or retrieval_preparation. The latter two veto the plan and are
not protected as required teaching questions during the one bounded repair.
Historical review receipts remain readable. The classification remains model
advice, not proof of semantics. No extra classifier call was added. Full offline
verification: **2260 passed, 15 skipped, 9 deselected** in
`tmp/unified-offline-scope-kind-final.log`. Online verification of the fix is
still required; earlier paid failures are not relabeled as corrected outputs.

The acceptance runner now reports provider-stopped execution separately from
budget-stopped execution. Authentication, balance and access failures preserve
their sanitized provider status and conservative charge reservation, rather than
being reported as budget exhaustion. This reporting correction applies to future
runs; it does not rewrite the historical reports below.

Latest bounded diagnostic, `tmp/ue10/recovery2` at `ee8336a`: bubble-sort
passed structural citation checks. Dijkstra passed planning but its generation
hit the 0.85 CNY run's next-request reservation gate; BFS also retained a partial
artifact. The run is incomplete, not accepted, and its DB was deleted.
Conservative actual occupancy was 0.662568 CNY (a next request can exceed the
ceiling before this sum reaches 0.85). Cumulative occupancy is **6.3771395 CNY**,
leaving **3.6228605 CNY** of the original authorization. The additional-budget
question is pending; no additional authorization is assumed. Gray remains off.
See `tmp/ue10/recovery2-receipt.json`; no automatic paid replay is scheduled.

After-top-up diagnostic (2026-11-08, `tmp/ue10/recovery1`): provider
requests recovered with no inference errors, but the three-case exposed-source
development run did not pass acceptance. BFS passed structural citation checks;
bubble-sort generation returned malformed JSON twice and retained a partial
artifact; Dijkstra scope repair was incorrectly rejected after expanding a
teacher quote, although its four protected questions were unchanged. The latter
generic guard defect is fixed: expanded anchors require unchanged question text
and goal kind, followed by the existing independent review. Exact-anchor wording
repairs retain their existing review contract. This does not retroactively turn
the failed run into a pass. Full offline verification after the fix: **2257
passed, 15 skipped, 9 deselected**, `tmp/unified-offline-scope-final.log`.
The diagnostic cost was conservatively 0.6249455 CNY, cumulative 5.7145715 CNY,
leaving **4.2854285 CNY** of the original 10 CNY authorization. The isolated DB
was deleted. `tmp/ue10/recovery-receipt.json` records the outcome. No full-suite
online semantic acceptance or gray activation has occurred.

Current outcome of the frozen 40-case attempt (2026-11-08): **not accepted**.
Baseline processed 19 cases, returned 16 workflows, and stopped at its run cap.
Candidate processed all 40 but returned only 5 workflows; 35 had
scope_repair_failed after generic planner fallback. Both temporary databases
were deleted. No complete-run score or source-support/recall success is claimed.
The complete failure audit is `tmp/ue10/formal-failure-audit.json`.

The unique 10 CNY ledger conservatively occupies **5.089626 CNY**, leaving
**4.910374 CNY**. Failed requests' full reservations remain charged; historical
ledgers and original failed reports were not changed. The supplier account's
official balance endpoint returned unavailable after the run. After the user
reported topping up, a second read-only check returned available. These checks
made no inference calls. Earlier APIStatusError records omitted HTTP status, so
the later balance result is not used to retroactively label every error 402.

Unpaid follow-up changes classify provider failures separately from malformed
plans, omit provider bodies/keys from error receipts, and stop authorized paid
runs on authentication/balance/access failures. Strict/unified planning no longer
creates generic fallback plans and scope-repair attempts when the model provider
is unavailable. The new code is not retroactively attributed to the frozen run.
The current source set is now exposed; a future attempt must disclose this and
cannot claim that the same sources are new, unseen independent inputs.
The gray switch remains false. Provider recharge did not increase the user's
evaluation authorization above 10 CNY.

Pre-independent-run correction (2026-11-08): initial rankings now accumulate
the first observed ranking for each material goal across tool calls, using the
existing case round-robin protocol. A repeated query, upgrade or fact-repair
round cannot replace an earlier goal ranking. Initial empty rankings remain
empty even when the upgrade finds evidence. Full final-context rows are recorded
separately. This fixes a trace omission found before new-suite provider exposure,
not a change tuned from independent answers.

Post-correction verification: **2252 passed, 15 skipped, 9 deselected** in
`tmp/unified-offline-rank-final.log`; isolated PostgreSQL **10 passed, 1 skipped**
with receipt `tmp/urpg/receipt.json`, no provider calls and database cleanup true.
The earlier real cached-reranker receipt remains `tmp/ue2/receipt.json`.

The new draft annotation has 105 distinct source-qualified fact identities over
30 positive and 10 boundary tasks, each bound to exact canonical source ranges.
Repeated facts within cases and generic equivalent facts across languages share
identities. This source review is explicit self-source review, not an external
human audit. Source/bundle preflight alone is not a measured quality result.
`tmp/ueprep/manifest.json` is the first freeze attempt; it is superseded before
any new-suite provider call because the ranking-trace correction changes the
code revision. The next manifest version preserves the same case/source content
and records this reason. Paid formal execution uses the explicit hard-cap-trial
policy, never claims full cost-envelope coverage, and an incomplete run fails
acceptance regardless of completed subset quality.

Initial development checkpoint (2026-11-08): the first **real unified development
retest completed 3/3** (bubble sort, BFS, Dijkstra), using revision
`8c8a5f3cfd43dcb7a7cb980ad2889f3ccdfe6750`. Actual model-selected
`retrieve_evidence` calls exercised basic and enhanced retrieval; some tool
messages were truncated while the server evidence catalog remained usable.
All three final artifacts had no missing components or rejected frames under
the structural citation gate. A separate self-source review checked 17 fact
instances against their actual quotations; this is not a semantic-deduplicated
100-fact independent acceptance result.

The unique current authorization is `tmp/ue10/authorization.sqlite3`, with an
immutable **10 CNY** total, not the old class's default 50 CNY. The first run's
limit was 1.5 CNY including embeddings; conservative settled occupancy is
**0.753101 CNY**, leaving **9.246899 CNY** at that checkpoint. Neither historical ledger
was changed. The source review, proposal and raw artifacts are under
`tmp/ue10/`; the report confirms the temporary database was deleted.

Online review also prompted an unpaid budget-boundary correction: if basic
retrieval diagnostics look sufficient but fact generation later exposes a gap,
the focused retrieval consumes the same one upgrade, rather than receiving the
two-retrieval allowance reserved for direct enhanced selection. Fact revision
now receives the actual remaining retrieval limit, and traces record the change.
Targeted post-fix regression: 50 passed. Full post-fix non-online/non-render
regression: **2250 passed, 15 skipped, 9 deselected**
(`tmp/unified-offline-after-online-review.log`). The three paid outputs above remain
bound to their original revision and are not relabeled as a rerun of this fix.

Six new source files from fixed TheAlgorithms Rust/Go commits and their MIT
licenses are retained in `tmp/ueprep`. Hash audit found no overlap with 33
recorded historical source hashes. Canonical extraction used no provider calls;
at that preparation checkpoint these sources had not entered project LLM/embedding/reranking. Annotation,
dependency-scope review and a new frozen independent suite were still pending.
`tmp/ueprep/question-draft.json` contains 30 positive and 10 distinct boundary
questions; that draft was unfrozen and lacked completed gold annotations.
The later manifest-v2 freeze, source exposure and failed formal attempt are
recorded above. These inputs are no longer unseen. Gray remains false.

Goal-mode follow-up on 2026-11-08: the user set a **new total paid acceptance
ceiling of 10 CNY, including generation and embeddings**. This is not permission
to reuse completed historical single-run authorizations or reset old ledgers.
At that authorization checkpoint no paid request had been made. The later
execution envelopes, runs and remaining balance are recorded above.

The SQLite-only metadata adapter now preserves JSON literal defaults without
PostgreSQL casts and omits PostgreSQL regex DDL from SQLite. Production metadata
and migrations are unchanged. Two stale tests were changed to verify actual
behavior: empty frames never invoke LLM quality scoring, and unknown-fact
frames remain rejected while canonical evidence-gap notices are allowed.
Full non-online/non-render regression: **2247 passed, 15 skipped, 9 deselected**
(`tmp/unified-offline-full-final.log`), including the previously blocked Trace
integration tests. The earlier SQLite limitation recorded below is resolved.

The frozen online wrapper now accepts `--unified-evidence` for candidate runs,
preserving existing preflight, clean-revision, authorization and pricing checks.
Per-case online artifacts retain tool-call origin and elapsed time. A hash-only
exposure audit confirmed all eight sources in `teaching_independent_fresh_20261028`
were used by `teaching_independent_execution_20261029`; do not relabel that set
as newly independent. No gold answers were used to tune the implementation.

Implementation check on 2026-11-08: related offline regression **467 passed,
3 deselected**. The three excluded Trace integration cases were first run and
failed during existing SQLite schema setup (`'[]'::jsonb`), before tool execution.
The new sanitized Trace summary check uses an isolated session double and passes;
it does not replace database integration acceptance. Ruff and diff whitespace
checks passed. Docker was unavailable at this initial checkpoint; the subsequent
isolated PostgreSQL checks and online attempts below/above supersede that
limitation. Gray remains false and final legacy deletion remains gated.

PostgreSQL follow-up on 2026-11-08, after Docker was started: **11 passed,
1 skipped**, including the new unified-entry real-library scope/routing check
and the cached real local reranker integration. The skipped case requires an
explicit candidate-exchange artifact (`EDUFLOW_TEST_CANDIDATE_EXCHANGE`) that was
not supplied. Provider model calls: **0**. All migrations were applied only to
the randomly named disposable database; the database was deleted afterwards and
the business schema was not modified. Receipt: `tmp/ue2/receipt.json`; full log:
`tmp/ue2/tests.log`.

The first attempt (`tmp/unified-postgres-acceptance-20261108-1`) produced 9 passed,
1 skipped and 1 failure: the existing retention test directly opened a path
beyond the Windows path limit. Its prior read through ArtifactStore succeeded.
Re-running with the shorter `tmp/ue2` output directory resolved the failure
without modifying parser/storage code or weakening assertions. Prefer a short
output directory for this Windows integration runner.

The PostgreSQL gate above is exercised and the SQLite Trace fixture limitation
is resolved. Complete online semantic acceptance remains outstanding. The
rollout switch remains false and old orchestration is not yet deleted.

Offline coverage: routing, zero material goals, upgrade/cache concurrency,
scope propagation, assessment failures, deadlines, tool argument isolation,
backstop calls, model tool results, truncation, merged catalogs and Knowledge's
component-aware fact revision. Grading never counts server_required calls as
successful model tool selection; old knowledge_search traces remain readable.

Run the related tests using the project's Python 3.12 environment. Real
PostgreSQL tenant filtering and frozen online semantic acceptance must also pass
before promotion. SQLite Trace integration now passes using the test-only
metadata adapter described above; its early setup failure is retained as history.

The existing `scripts.run_public_teaching_bench` accepts `--unified-evidence`
for current-code development/candidate runs. It enables actual model tool calls,
records the setting and implementation digests, and retains its existing
explicit execution, credential, pricing and ledger checks. Do not create a new
ledger to bypass prior spending. Online attempts and their failed/incomplete
outcomes are recorded above; no quality improvement is claimed.

Compare identical frozen cases for source support, required-component coverage,
complete delivery, model selection versus server backstop, failures, latency
and charged usage. Tool envelopes carry duration/origin; routing_events carry
strategy decisions and upgrade reasons. Persistent tool trace summaries retain
origin and strategy without recording private queries or source bodies.

## Legacy cleanup

The user explicitly requested removal before completion of the earlier online
rollout gate. The former three-entry Knowledge branch, direct repair fallback,
knowledge_search execution capability and entry-selection flags are removed.
Bottom-level retrieval algorithms and historical data readers remain. Historical
comparison must identify an actual frozen baseline revision, not pretend that a
current-code flag still selects the old orchestration.

## 面试逐字稿

以 `interview-notes/RAG检索链路面试逐字稿.md` 为当前完整讲稿。当前链路为 Planner
生成查询计划，Knowledge 创建统一会话，受控 retrieve_evidence 工具进入服务端普通／
增强策略，最终统一事实和引用核验。模型不选择策略、账号、来源权限或预算。
代码已经采用该架构，不代表已有生产上线或完整在线质量提升的证据。
