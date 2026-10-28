"""Prepare a reviewable six-workflow retest package; no provider calls.

Applying its allocation is a separate, explicitly authorized operation. It
preserves original reservations and the total 50 CNY ceiling.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from evals.acceptance_bundle import load_bundle
from scripts.audit_teaching_output_budget import stage_output_bound
from scripts.rag_next_stage_preflight import audit_ledger
from services.teaching_evidence import digest
from services.unstructured_material import chunks_from_document

ROOT = Path(__file__).resolve().parents[2]
EXPOSURE = "agent/evals/datasets/teaching_independent_20261028_trial/manifest.json"
SOURCE_DIR = "agent/evals/datasets/teaching_independent_candidates_20261013"
TASKS = [
    ("retest_bubble_scope", "bubble_sort", "TheBubbleSort", "只依据资料说明冒泡排序比较哪些元素、什么条件交换。"),
    ("retest_bfs_discovery", "bfs", "ImplementingBreadthFirstSearch", "只依据资料说明BFS队列的处理顺序，以及首次发现邻居时颜色和入队的先后。"),
    ("retest_dijkstra_updates", "dijkstra", "DijkstrasAlgorithm", "限定本题输入所有边权为正，依据代码解释Dijkstra如何比较新旧距离，并更新前驱和队列优先级。"),
]


def allocation_proposal(ledger: Path) -> dict:
    accounting = audit_ledger(ledger)
    if not accounting.get("available"):
        raise ValueError("original_authorization_ledger_required")
    remaining = Decimal(50) - Decimal(str(accounting["occupied_cny"]))
    if remaining < Decimal("3.2"):
        raise ValueError("insufficient_original_total_remaining_for_proposal")
    return {"schema_version": "teaching-retest-allocation-proposal-v1",
        "policy_name": "teaching-retest-fixes-20261028", "authorization_ledger_sha256": hashlib.sha256(ledger.read_bytes()).hexdigest(),
        "original_accounting": accounting, "total_authorization_cny": "50", "new_total_authorization_cny": "0",
        "proposed_remaining_cny": {"baseline": "0", "candidate": "0", "development": "3",
            "embedding": "0.2", "reserve": str(remaining - Decimal("3.2"))},
        "requires_explicit_user_authorization": True, "authorization_granted": False,
        "provider_calls": 0, "run_limits_cny": {"baseline_mode": "1.5", "candidate_mode": "1.5", "combined_including_embedding": "3"},
        "purpose": "3 already-exposed teaching tasks per mode, development retest only; not forty-case acceptance"}


def apply_authorized_proposal(proposal: dict, ledger: Path) -> dict:
    """Call only after explicit user approval of this exact allocation."""
    if (proposal.get("schema_version") != "teaching-retest-allocation-proposal-v1"
            or proposal.get("policy_name") != "teaching-retest-fixes-20261028"
            or hashlib.sha256(ledger.read_bytes()).hexdigest() != proposal.get("authorization_ledger_sha256")
            or audit_ledger(ledger) != proposal.get("original_accounting")):
        raise ValueError("allocation_proposal_or_ledger_changed")
    # Recompute the proposal to reject a modified allocation while retaining
    # the ability to review the exact read-only file before authorizing it.
    if proposal != allocation_proposal(ledger):
        raise ValueError("allocation_proposal_changed")
    from evals.cny_budget import CNYAuthorization

    return CNYAuthorization(ledger).reallocate_remaining(
        {stage: float(amount) for stage, amount in proposal["proposed_remaining_cny"].items()},
        policy=proposal["policy_name"])


def prepare(output: Path, ledger: Path, *, pricing_checked: str):
    if output.exists():
        raise ValueError("new_package_directory_required")
    exposure = json.loads((ROOT / EXPOSURE).read_text(encoding="utf-8"))
    source_ids = {task[2] for task in TASKS}
    sources = [{**source, "prior_development_use": True} for source in exposure["sources"] if source["source_id"] in source_ids]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    suite = {"schema_version": "teaching-rag-development-retest-v1", "revision": revision,
        "source_dir": SOURCE_DIR, "source_exposure_manifest": EXPOSURE, "source_exposure_manifest_sha256": digest(exposure),
        "sources": sources, "cases": [{"case_id": cid, "topic": topic, "source_ids": [sid],
            "question": question, "kind": "development"} for cid, topic, sid, question in TASKS],
        "model_config_sha256": exposure["model_config_sha256"], "independent_acceptance": False,
        "evaluation_profile": {"modules": ["frames"], "generation": "production_defaults", "network": False}}
    _, parsed = load_bundle(suite, ROOT / SOURCE_DIR)
    index_requests, index_input = 0, 0
    for source in sources:
        for chunk in chunks_from_document(parsed[source["source_id"]])["chunks"]:
            heading = " / ".join(chunk.get("heading_path", []))
            title = source.get("filename", Path(source["path"]).name)
            text = f"{title}: {heading}\n{chunk['content']}" if heading else f"{title}: {chunk['content']}"
            index_requests += 1
            index_input += len(json.dumps(text, ensure_ascii=False).encode("utf-8")) + 2048
    bounds = []
    for stage in ("baseline", "candidate"):
        bound = stage_output_bound(stage, 3, gateway_attempts=3)
        bound["selected_output_reservation_cny"] = str(Decimal(bound["allowed_output_tokens"]) * 12 / 1_000_000)
        bounds.append(bound)
    cost = {"schema_version": "development-retest-budget-preflight-v1", "suite_sha256": digest(suite),
        "pricing_checked_at": pricing_checked, "provider_calls": 0, "authorization_granted": False,
        "generation_cny_per_million": {"input": "3", "output": "12"}, "embedding_cny_per_million": "0.5",
        "pricing_sources": ["https://api-docs.deepseek.com/quick_start/pricing/", "https://help.aliyun.com/zh/model-studio/text-embedding-v4"],
        "conversion": "conservative fixed 10 CNY/USD, not a quoted exchange rate",
        "index_embedding_per_mode": {"requests": index_requests, "input_reservation_tokens": index_input,
            "reserved_cny": str(Decimal(index_input) * Decimal("0.5") / 1_000_000)},
        "selected_output_only_bounds": bounds, "complete_worst_case_envelope": False,
        "hard_cap_per_mode_cny": "1.5", "combined_hard_cap_including_embedding_cny": "3",
        "completion_guaranteed": False, "quality_acceptance_passed": False,
        "note": "The 3 CNY cap is a trial limit, not expected spend or full worst-case coverage; stop before any request that cannot be reserved."}
    proposal = allocation_proposal(ledger)
    output.mkdir(parents=True)
    for name, data in (("suite.json", suite), ("budget-preflight.json", cost), ("allocation-proposal.json", proposal)):
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"suite_sha256": digest(suite), "revision": revision, "provider_calls": 0,
            "hard_cap_cny": "3", "original_total_remaining_cny": str(Decimal(50) - Decimal(str(proposal["original_accounting"]["occupied_cny"])))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--ledger", type=Path, default=ROOT / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3")
    parser.add_argument("--pricing-checked")
    parser.add_argument("--apply-authorized-proposal", type=Path,
                        help="Only after user approval: change remaining allocation, never execute provider calls")
    args = parser.parse_args()
    if args.apply_authorized_proposal:
        result = apply_authorized_proposal(json.loads(args.apply_authorized_proposal.read_text(encoding="utf-8")), args.ledger)
    elif args.output and args.pricing_checked:
        result = prepare(args.output, args.ledger, pricing_checked=args.pricing_checked)
    else:
        parser.error("New output and verified price date required")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
