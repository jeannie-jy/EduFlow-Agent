# Evidence module paid execution envelope — unapproved draft

Status: **ready for authorization review, not authorized to execute**. Historical
source audit and formal case/code/model freeze are complete, as bound in
`docs/evidence-module-final-freeze-2026-11-10.json`. The current cumulative authority
remains **25 CNY**, with **24.489489 CNY** conservatively occupied and
**0.510511 CNY** remaining. This document does not change the ledger, reclaim
historical charges or permit an online call.

## Review basis

Official prices checked on 2026-11-10 Asia/Shanghai:

| Service | Published price per million tokens | Accounting rate retained |
| --- | --- | --- |
| DeepSeek Flash, peak uncached input | 2 CNY | 3 CNY |
| DeepSeek Flash, peak output | 8 CNY | 12 CNY |
| Beijing text-embedding-v4 text input | 0.5 CNY | 0.5 CNY |

Sources: [DeepSeek official pricing](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)
and [Alibaba official embedding pricing](https://help.aliyun.com/zh/model-studio/text-embedding-v4).
No cache/off-peak/Batch discount is assumed. Do not reprice historical usage.
Recheck on the actual execution date. The configured old DeepSeek model alias
currently maps to the supplier's newer Flash model; the requested model and
actual returned model identity must both be recorded. Configuration and observed
served identity must remain stable during the frozen run.

Historical three-case development run `tmp/ue25/controlprojection2` used
99 provider requests (38 generation, 61 embedding) and conservatively occupied
0.8393285 CNY. All had usage receipts. Its largest single pre-request reservation
was 0.429432 CNY. It failed quality checks and is exposed development material;
neither its outputs nor its cost guarantee future quality or spending.

## Proposed package

Proposed new cumulative ceiling: **42 CNY**, requiring **up to 17 CNY additional
authorization**. This is a proposal only. No ledger increase or reallocation
has occurred. Candidate code is fixed at `45abd8835018a6b0c0444c8b78c1c8a6c3d54441`.

| Stage | Hard allowance from remaining funds | Scope |
| --- | --- | --- |
| Development diagnostics | 1.5 CNY | Three fixed historical cases, one workflow per case; stop at first failure |
| Formal candidate generation | 15 CNY | One frozen 40-case run, only after all three diagnostics pass |
| Embedding | 0.5 CNY | Indexing and retrieval embeddings across both stages, no silent rebuilds |
| Unallocated balance | 0.510511 CNY | Not spendable without an explicit reviewed stage allocation |

These amounts sum to 17.510511 CNY, the available amount **if** the cumulative
ceiling were increased to 42 CNY. Baseline allowance is zero. Never create another
authorization ledger; any approved increase/allocation must use the existing
`tmp/ue25/authorization.sqlite3` and preserve all prior reservations and receipts.
The proposed 15 CNY formal allowance is a hard stopping envelope, not a claim
that all 40 cases will fit. Straight-line extrapolation from the exposed
three-case run is about 11.19 CNY for 40 workflows; different sources, repairs
and production limits make this an uncertain planning reference only.

One workflow is not one provider request. Planner/review, model tool turns,
generation, bounded repair, citation/visual review and existing gateway retries
can each make requests. Each network attempt must reserve funds before I/O.
There are at most 3 diagnostic and 40 formal workflow executions, without an
automatic full-workflow rerun. The model's internal call count is not known
before execution; retain production limits rather than lowering them to fit an
estimate. Every actual request and workflow budget receipt is recorded.

The diagnostic 1.5 CNY and formal 15 CNY ceilings match the existing runner's
reviewed maximums. This revises the earlier draft package, which exceeded those
runner limits. No limit has been raised in code and no ledger was changed.

## Worst-request reservation and stop rules

The existing conservative gate uses JSON UTF-8 payload byte length `B`, adds
2,048 framing tokens, and reserves:

- Generation: `((B + 2048) * 3 + output_cap * 12) / 1_000_000` CNY.
- Embedding: `(B + 2048) * 0.5 / 1_000_000` CNY.

The generation output cap is the requested limit bounded by the existing runner
ceiling of 32,768 tokens. At that ceiling and B=100,000 bytes, the reservation is
0.69936 CNY; this is an example, not a maximum payload assumption. The exact next
request determines its reservation, including framing. Both its stage allowance
and cumulative available balance must admit that full amount before it is sent.
An unaffordable request stops the run. Complete usage receipts may settle at
retained conservative rates; missing/ambiguous usage retains the full hold.

The production workflow token/cost scope is a separate telemetry-driven limit;
it is not a supplier-side invoice or a replacement for pre-I/O CNY reservation.
In-flight calls may finish before that scope observes exhaustion. Their full
reservation must already exist. No all-group worst-case cost or completion
guarantee is implied by an estimated package.

Stop on provider access/balance failure, model identity change, budget failure,
diagnostic failure or a mathematically unreachable formal gate. Preserve partial
results as incomplete. Do not automatically spend the unallocated balance,
retry a whole case, weaken quality gates or request another package on failure.

## Readiness for authorization review

1. Local historical exposure audit completed with no candidate matches and no
   unreadable paths; scope limits and raw evidence digests are retained.
2. Forty cases, six documents from three collections and 113 source-qualified
   gold identities are frozen to candidate `45abd88`, production workflow caps,
   model configuration, no-network profile and existing scoring protocols.
3. The same three exposed diagnostic questions are rebound to that revision,
   retaining original failures. Their review rubric is frozen separately.
4. Formal zero-fee preflight passed; diagnostic preflight refused solely because
   the original development-stage allowance is insufficient. Prices and ledger
   were checked. Current documents and goal instructions alone do not authorize
   paid execution. Supplier balance/availability and actual model quality remain
   unverified. Recheck date-sensitive inputs immediately before any approved run.
