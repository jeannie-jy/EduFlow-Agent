# EduFlowBench

EduFlowBench is the versioned, domain-specific evaluation suite for EduFlow-Agent. It measures the generated teaching artifact instead of using unrelated general-agent leaderboards.

## Dataset contract

The v1 dataset is JSONL. Each case contains the input topic, constraints, expected concepts, forbidden claims, frame bounds, and an optional executable oracle. Dataset loading is strict and rejects malformed or duplicate case IDs.

## Offline evaluation

Place one RenderScript JSON artifact per case under an artifact directory:

```text
artifacts/
├── alg_dijkstra_basic.json
└── alg_bubble_sort_basic.json
```

Then run:

```bash
cd agent
python -m evals.runners.run_offline \
  --dataset evals/datasets/eduflowbench_v1.jsonl \
  --artifacts-dir artifacts \
  --output evals/reports/offline.json
```

Add `--require-all` in release evaluation to fail when any expected artifact is missing. Offline graders never call a model and cover schema validity, frame-state consistency, visual-object references, required/forbidden concepts, frame bounds, and executable final-state oracles.

Compare a candidate with a stable report using:

```bash
python -m evals.runners.compare_runs \
  evals/reports/baseline.json evals/reports/candidate.json
```

Quality regressions return a non-zero exit code. Latency and cost increases over
20% are reported as warnings. Reports carry the git revision plus workflow,
prompt, and model metadata so comparisons remain auditable.
Missing or non-finite required quality metrics also fail comparison; optional
missing metrics are skipped and `comparison_complete` is false. A passing
comparison alone is not a complete teaching-quality or gray-rollout acceptance.

The online runner accepts an async `module:function` generator, records latency,
token usage and cost, and enforces bounded concurrency. It refuses to start
unless `EDUFLOW_ALLOW_ONLINE_EVAL=1` is set, preventing ordinary CI from spending
model credits accidentally. Judge requests are versioned and blinded; a semantic
score cannot override a deterministic failure. Human calibration reports exact
agreement, within-one agreement, MAE, and Cohen's kappa.

For a low-cost smoke run, select a subset before launching any paid evaluation:

```bash
python -m evals.runners.run_online \
  --dataset evals/datasets/eduflowbench_v1.jsonl \
  --limit 3 \
  --offset 0 \
  ...
```

The manual GitHub Actions workflows expose the same `case_limit` input. Use
`3-5` to verify credentials, schema validity, and end-to-end latency; use the
full dataset value (`50` for quality or `8` for Tool Calling) only for a release
run. A smoke report must never be mixed with a full-dataset report.

When `--budget-usd` is supplied, the runner serializes case starts and stops
launching new cases once reported spend reaches the run budget. This makes the
flag an execution-time gate rather than a post-run label; the provider may still
bill the final in-flight request that crosses the threshold.

### Production LangGraph quality benchmark

`evals.generators.live_workflow:generate_workflow_case` runs each of the 50 core
cases through the same Planner–Knowledge–Coder–Quality–Reflection graph used by
the application. It returns the generated RenderScript plus per-workflow input/
output Tokens, estimated cost, and the internal quality report. Each case uses a
fresh checkpoint thread so reruns cannot inherit prior graph state.

```bash
EDUFLOW_ALLOW_ONLINE_EVAL=1 \
EDUFLOW_EVAL_LLM_API_KEY=... \
EDUFLOW_EVAL_EMBEDDING_API_KEY=... \
EDUFLOW_EVAL_JUDGE_ENDPOINT=https://api.example.com/v1 \
EDUFLOW_EVAL_JUDGE_API_KEY=... \
EDUFLOW_EVAL_JUDGE_MODEL=independent-model \
python -m evals.runners.run_online \
  --dataset evals/datasets/eduflowbench_v1.jsonl \
  --generator evals.generators.live_workflow:generate_workflow_case \
  --output evals/reports/quality-online.json \
  --artifacts-dir evals/reports/quality-online-artifacts \
  --concurrency 1 \
  --timeout-seconds 300 \
  --model "$LLM_MODEL" \
  --prompt-version workflow-v2 \
  --judge-generator evals.generators.live_judge:judge_workflow_case \
  --judge-model "$EDUFLOW_EVAL_JUDGE_MODEL" \
  --budget-usd 10
```

The candidate and embedding keys above are evaluation-only environment
variables. They are scoped in memory for the opted-in benchmark process and
are not application defaults or persisted user credentials.

The manual `Online EduFlowBench Quality` workflow starts isolated dependencies,
runs this command, uploads the report/artifacts/logs, and always tears the stack
down. `live_judge` uses separately configured endpoint/key/model values, validates
all seven rubric dimensions, treats the candidate artifact as bounded untrusted
data, and cannot override deterministic failures. It records candidate and Judge
Token/cost separately. A formal report may be retained as a release baseline
after the independent Judge run completes; a publishable semantic-quality claim
still requires blinded human calibration.

Prepare a deterministic blinded review sheet for at least 20% of the completed
core run. Candidate/Judge identities and Judge scores are omitted from this file:

```bash
python -m evals.runners.human_review prepare \
  --dataset evals/datasets/eduflowbench_v1.jsonl \
  --report evals/reports/quality-online.json \
  --artifacts-dir evals/reports/quality-online-artifacts \
  --sample-rate 0.2 \
  --output evals/reports/human-review.json
```

After a reviewer fills every 1–5 rubric score and `overall_score`, validate the
coverage and calculate overall plus per-criterion exact agreement,
within-one agreement, MAE, and Cohen's kappa:

```bash
python -m evals.runners.human_review score \
  --review evals/reports/human-review.json \
  --report evals/reports/quality-online.json \
  --min-rate 0.2 \
  --output evals/reports/human-calibration.json
```

Preparation fails if any dataset case, independent Judge result, or artifact is
missing. Scoring fails on duplicate cases, incomplete/out-of-range labels, rubric
mismatch, or insufficient coverage.

### Real Tool Calling benchmark

`evals.generators.live_tools:generate_tool_case` connects the online runner to
the same bounded multi-round Tool Runtime used by the Knowledge node. It invokes
the configured real model and executes the production `knowledge_search`,
`material_lookup`, and `get_project_context` handlers. Run it only against an
isolated evaluation database:

```bash
EDUFLOW_ALLOW_ONLINE_EVAL=1 \
EDUFLOW_EVAL_LLM_API_KEY=... \
EDUFLOW_EVAL_EMBEDDING_API_KEY=... \
EDUFLOW_EVAL_BOOTSTRAP=1 \
python -m evals.runners.run_online \
  --dataset evals/datasets/tool_online_cases.jsonl \
  --generator evals.generators.live_tools:generate_tool_case \
  --output evals/reports/tool-online.json \
  --model "$LLM_MODEL" \
  --prompt-version tool-router-v1 \
  --budget-usd 2
```

`EDUFLOW_EVAL_BOOTSTRAP=1` writes stable fixture rows and must never be enabled
against production. For a pre-seeded environment, omit it and set
`EDUFLOW_EVAL_PROJECT_ID` plus `EDUFLOW_EVAL_MATERIAL_ID`. The manual
`Online Tool Calling Bench` workflow creates an ephemeral Compose database,
requires repository evaluation secrets, uploads the report and per-case traces,
and fails when the cases or reported cost budget fail. It is never scheduled or
called by default CI. Set the repository variables
`EDUFLOW_LLM_INPUT_COST_PER_MILLION` and
`EDUFLOW_LLM_OUTPUT_COST_PER_MILLION` for the selected model; otherwise the
report keeps Token counts but its LLM cost estimate is zero. Embedding-provider
cost is not included in that LLM estimate.

### Production RAG retrieval benchmark

`retrieval_production_v1.jsonl` is a small, auditable retrieval set aligned to
the seeded production knowledge corpus. Its gold IDs are stable `source_key`
values rather than database UUIDs, so a fresh evaluation database produces the
same labels after reseeding. It also includes one explicit no-evidence case to
measure abstention instead of rewarding an unrelated hit.

Run a one-case smoke test first, then the full ten-case retrieval evaluation:

```bash
EDUFLOW_ALLOW_ONLINE_EVAL=1 \
EDUFLOW_EVAL_EMBEDDING_API_KEY=... \
python -m evals.runners.run_retrieval \
  --dataset evals/datasets/retrieval_production_v1.jsonl \
  --limit 1 \
  --concurrency 1 \
  --output evals/reports/retrieval-production-smoke.json

EDUFLOW_ALLOW_ONLINE_EVAL=1 \
EDUFLOW_EVAL_EMBEDDING_API_KEY=... \
python -m evals.runners.run_retrieval \
  --dataset evals/datasets/retrieval_production_v1.jsonl \
  --concurrency 1 \
  --output evals/reports/retrieval-production-v1.json
```

The runner records Recall@K, Precision@K, MRR, abstention pass rate, and
retrieval-only mean/p50/p95 latency. It calls the embedding provider and is
therefore intentionally opt-in; `--concurrency 1` avoids provider rate-limit
noise and makes latency comparisons reproducible. These metrics evaluate
retrieval and abstention only, not end-to-end generated teaching quality.

Workflow context packing keeps whole chunks within
`retrieval_context_max_chars`, prioritizing a fitting primary hit and hits
for user-written facets before filling remaining space in RRF order. It skips
oversized chunks instead of stopping at the first one, and does not silently
clip every source to 1000 characters. Selected-material named-topic checks
run again after packing. `facet_hit_coverage` reports query-hit coverage, not
semantic support; `budget_excluded_count` and
`context_missing_named_evidence` explain context loss. A very small budget may
produce no evidence when no full chunk fits. None of these fields certifies
generated citations.

### End-to-end RAG groundedness benchmark

The retrieval-only run does not prove that evidence reaches the generated DSL.
`run_rag_groundedness` executes the production LangGraph workflow, checks the
normal deterministic artifact contract, and then verifies that the relevant
retrieved `source_id` values survive into `knowledge_graph.sources`. It reports
retrieval recall/precision/MRR, citation coverage/correctness, evidence
propagation, abstention, latency, and candidate cost.

Run one case before the full set because each case executes the complete
Planner–Knowledge–Coder–Quality–Reflection workflow:

```bash
EDUFLOW_ALLOW_ONLINE_EVAL=1 \
EDUFLOW_EVAL_LLM_API_KEY=... \
EDUFLOW_EVAL_EMBEDDING_API_KEY=... \
python -m evals.runners.run_rag_groundedness \
  --dataset evals/datasets/retrieval_production_v1.jsonl \
  --limit 1 --concurrency 1 --budget-usd 1 \
  --artifacts-dir evals/reports/rag-groundedness-smoke-artifacts \
  --output evals/reports/rag-groundedness-smoke.json

EDUFLOW_ALLOW_ONLINE_EVAL=1 \
EDUFLOW_EVAL_LLM_API_KEY=... \
EDUFLOW_EVAL_EMBEDDING_API_KEY=... \
python -m evals.runners.run_rag_groundedness \
  --dataset evals/datasets/retrieval_production_v1.jsonl \
  --concurrency 1 --budget-usd 3 \
  --artifacts-dir evals/reports/rag-groundedness-v1-artifacts \
  --output evals/reports/rag-groundedness-v1.json
```

To rerun only the explicit no-evidence case, use `--offset 9 --limit 1`.
Unknown/private-topic requests are an intentional grounding boundary: the
retriever ignores generated objective expansions, and the Coder emits a small
deterministic evidence-boundary artifact instead of inventing topic facts.

This is an end-to-end grounding check, not a claim of factual accuracy across
the open world; the dataset size and corpus version must be reported with any
result.

### Sentence-level 95% acceptance and source independence

`python -m evals.runners.audit_goal95_holdout` scores source-bound manual
sentence reviews of already saved artifacts; it does not generate answers or
call models. Supply a frozen `--manifest`, original `--source-dir`,
`--artifacts-dir`, and complete `--annotations` (additional disjoint reviews
can use repeated `--supplement`). Use `--partial` only for incremental review;
it can never pass the full acceptance gate.

Formal acceptance additionally requires each P/M/W rating to include a
reviewed `distinct_fact_id` (1–128 lowercase ASCII letters/digits or `_.:-`).
Reuse the same identity for the same complete proposition and conditions,
including paraphrases and repeated occurrences across cases/pages/documents;
do not assign a fresh ID merely for another sentence. Identical normalized
claims on the same source cannot receive different IDs. The raw sentence
accuracy remains reported for historical comparison, but the 100-fact and
95% gates use reviewed distinct groups and the worst P/M/W verdict per group.
Exact-text deduplication is also reported; it alone cannot recognize all
paraphrases. Missing distinctness review cannot pass formal acceptance.
Group identities are reviewer declarations, not an automated semantic proof.

Independence now requires `--provenance` as well as document count. The JSON
must contain `schema_version: 1`, `evaluation_manifest_digest` (the canonical
digest returned by `manifest_digest`), `evaluation_kind` (`regression` or
`independent`), `development_source_sha256`, and `independence_review` with
boolean `approved`, nonempty `reviewer` and `reason`. Missing provenance means
**unverified**, not an empty development history. Manifest changes invalidate
the binding. Source hashes, not filenames, detect overlaps and duplicate
copies; regression runs and overlap cannot pass the unseen-source gate even
with a positive review flag.

The same-eight post-tuning runs use
`datasets/goal95_full8_regression_provenance_2026-10-07.json`; they are not a new
independent study. Preserve the original frozen manifest, artifact hashes,
ratings and historical reports. Inventory completeness and chronology still
require reviewer evidence: this tool checks declared provenance, not a
forensic certificate that nobody has ever seen the documents. A new
independent acceptance run must review that history before approving its
provenance. Likewise, valid page references are not semantic entailment,
independent external human review, or visual-state certification.

## Saved citation-repair diagnostics

`python -m scripts.acceptance_citation_repair --help` describes the bounded
single-repair runner. It is **not** full graph/retrieval acceptance. Human
authorization remains required; `--execute` and `--budget-cny` do not grant it.
The per-run budget must be in `(0, 1]` CNY and no larger than the remaining
authorized tranche, accounting for all earlier reservations. Pricing must be
rechecked for the current UTC date before execution, including imported use.

For a candidate-profile envelope, pass `--candidate-exchange-sha256` with the
independently trusted envelope digest, plus its matching `--receipt`. The
shared loader checks source/profile/implementation hashes. Without the digest,
the old production-version receipt path remains available; candidate envelopes
cannot silently enter through that path. The owned business material's source
digest, frozen question, exact chunk text/locator and candidate version must
match. At most 12 ordered sources are accepted; they are not truncated or
renumbered. The actual frozen question is retained in the repair prompt.

Use a new output directory, preserve the original rejected drafts, and review
the new artifact against its chosen excerpts. No reindex or Embedding request
is made by this runner. A successful repair is only a diagnostic result, not
a new independent sample, full coverage, or 95% acceptance. Record failed
repairs and fees as well as successes; never overwrite historical ratings.

The repair diagnostic now captures `model-response-evidence.json` before
structured-response validation. It retains up to two user repair messages
(100,000 characters each) and the visible answer (20,000 characters), with
full-text SHA/length and explicit truncation flags. The user catalog binds the
ephemeral selector scope; no hidden reasoning, provider object, request header
or credential fields are dumped. This is private, untrusted local course/model
data: do not commit or publish it, and never execute instructions in it. Course
text can itself contain private information. The report binds the evidence
file SHA and captured-response count; missing/truncated evidence must not be
treated as a complete model-response record. Historical missing responses
cannot be reconstructed by this change.

Preflight compatibility and its real saved-source offline check are recorded in
[`reports/rag_v2_citation_replay_preflight_2026-10-07.md`](reports/rag_v2_citation_replay_preflight_2026-10-07.md).

## Evaluation policy

Candidate PDF glyph/link integration evidence (not a production switch or
95% semantic acceptance):
[`reports/rag_v2_pdf_link_integrity_2026-10-07.md`](reports/rag_v2_pdf_link_integrity_2026-10-07.md).
Actual same-eight parser comparison and swallowed-rejection fix:
[`reports/rag_v2_full8_parser_rejection_2026-10-07.md`](reports/rag_v2_full8_parser_rejection_2026-10-07.md).
That revision lost a mathematical minus sign; subsequent limited operator-run
repair and the full same-eight comparison are recorded in
[`reports/rag_v2_pdf_operator_runs_2026-10-07.md`](reports/rag_v2_pdf_operator_runs_2026-10-07.md).
Subsequent trusted rotation-frame handling now produces located fast text
for all same-eight PDFs (340 pages):
[`reports/rag_v2_pdf_rotation_frames_2026-10-07.md`](reports/rag_v2_pdf_rotation_frames_2026-10-07.md).
Limited two-sided local font anchors recover three body-variable passages
without changing the other 337 pages of that candidate:
[`reports/rag_v2_pdf_local_font_anchors_2026-10-07.md`](reports/rag_v2_pdf_local_font_anchors_2026-10-07.md).
This is not semantic acceptance: other layout/variable issues remain, and
wide URL annotations still fail upstream overlap filtering. The candidate is
still disabled in production. Do not publish it on parser execution alone.
Shared adapter/preview/chunk checks on a real MST PDF (offline diagnostic,
not a version release, database transaction or semantic acceptance):
[`reports/rag_v2_candidate_adapter_pipeline_2026-10-07.md`](reports/rag_v2_candidate_adapter_pipeline_2026-10-07.md).
Disposable PostgreSQL rebuild/rollback and cross-connection publication
visibility, including unlinked-project isolation and historical chunk retention:
[`reports/rag_v2_disposable_version_rollback_2026-10-07.md`](reports/rag_v2_disposable_version_rollback_2026-10-07.md).
These synthetic database checks are not online PDF citation acceptance.
Real MST candidate envelope handoff through isolated file storage and a
disposable index, with source/profile/digest checks and production rejection:
[`reports/rag_v2_real_candidate_exchange_2026-10-07.md`](reports/rag_v2_real_candidate_exchange_2026-10-07.md).
This is not MinIO, durable-worker rollout or paid semantic acceptance.
Explicit candidate-profile loader and pre-embedding execution/price-date gates:
[`reports/rag_v2_candidate_profile_preflight_2026-10-07.md`](reports/rag_v2_candidate_profile_preflight_2026-10-07.md).
The CLI flags are assertions, not a substitute for human budget approval.
The subsequent paid MST three-case regression still refused both positive
answers (zero delivered facts); costs and quote-ID/premise failures:
[`reports/rag_v2_mst_profile_regression_2026-10-07.md`](reports/rag_v2_mst_profile_regression_2026-10-07.md).
Request-scoped short selectors and same-evidence premise-chain repair,
with offline replay that still rejects the missing Kruskal premise:
[`reports/rag_v2_scoped_short_citation_repair_2026-10-07.md`](reports/rag_v2_scoped_short_citation_repair_2026-10-07.md).
This authored replay makes no online or semantic acceptance claim.
The actual short-choice MST regression delivered both positive answers but
still failed semantic support/coverage; duplicate fact review and next offline fixes:
[`reports/rag_v2_mst_short_choice_regression_2026-10-07.md`](reports/rag_v2_mst_short_choice_regression_2026-10-07.md).

Latest frozen MST3 action/premise regression and subsequent offline-only fixes:
[`reports/rag_v2_mst_action_premise_regression_2026-10-07.md`](reports/rag_v2_mst_action_premise_regression_2026-10-07.md).
It remains below the 95% gate; offline replay does not replace its failed online score.

Bounded online repair-only replay selected supported quotes but removed required
component-handling content; the coverage failure is preserved separately:
[`reports/rag_v2_mst_repair_only_2026-10-07.md`](reports/rag_v2_mst_repair_only_2026-10-07.md).

Subsequent evidence-only claim-preserving repair is tested offline against that
saved lossy response; no new online score or semantic acceptance is claimed:
[`reports/rag_v2_evidence_only_repair_2026-10-07.md`](reports/rag_v2_evidence_only_repair_2026-10-07.md).

The actual preserved-text model replay still failed its contract; the following
selector-only change keeps claims server-side and is so far unit-tested only:
[`reports/rag_v2_selector_only_repair_2026-10-07.md`](reports/rag_v2_selector_only_repair_2026-10-07.md).

Current completion audit, real saved-catalog selector-only offline checks and
remaining online/independent acceptance requirements:
[`reports/rag_v2_goal95_readiness_2026-10-07.md`](reports/rag_v2_goal95_readiness_2026-10-07.md).

- Deterministic failures are blocking and cannot be overwritten by an LLM judge.
- Online model generation and LLM judging use an explicit opt-in runner or a separately and manually dispatched workflow.
- Every report records model, prompt, workflow, and source versions.
- Generated reports are build artifacts and are not committed unless selected as a release baseline.

Selected immutable evidence is indexed under
[`release_baselines/`](release_baselines/README.md). Each baseline records its
Git revision, dataset hash, model configuration, gate results, limitations, and
checksums for the committed raw reports.
