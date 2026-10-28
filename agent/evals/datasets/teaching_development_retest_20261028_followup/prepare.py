"""Read-only follow-up preparation and replay of exposed development failures.

No authorization mutation, credentials, model requests or new held-out data.
"""

import hashlib
import json
import subprocess
import sys
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "agent"))

from evals.acceptance_bundle import load_bundle  # noqa: E402
from scripts.audit_teaching_output_budget import stage_output_bound  # noqa: E402
from scripts.rag_next_stage_preflight import audit_ledger  # noqa: E402
from scripts.run_teaching_retest import retest_preflight  # noqa: E402
from services.evidence_revision import raw_facts_for_catalog  # noqa: E402
from services.teaching_evidence import build_pack, digest  # noqa: E402
from tools.algorithm_trace_compiler import compile_algorithm_trace  # noqa: E402


def main():
    output = Path(__file__).resolve().parent
    if (output / "suite.json").exists():
        raise ValueError("immutable_preparation_already_exists")
    previous = ROOT / "agent/evals/datasets/teaching_development_retest_20261028_settingsfix"
    old_suite = json.loads((previous / "suite.json").read_text(encoding="utf-8"))
    suite = deepcopy(old_suite)
    suite["revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    source_dir = ROOT / suite["source_dir"]
    load_bundle(suite, source_dir)
    exposure = json.loads((ROOT / suite["source_exposure_manifest"]).read_text(encoding="utf-8"))
    assert digest(exposure) == suite["source_exposure_manifest_sha256"]
    ledger_path = ROOT / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"
    ledger_sha = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    accounting = audit_ledger(ledger_path)
    available = {k: Decimal(str(v)) for k, v in accounting["remaining_cny"].items()}
    # Only the approved application of this separate proposal may move reserve.
    proposed = dict(available)
    transfer = Decimal("1.5") - available["development"]
    assert transfer > 0 and available["reserve"] >= transfer
    proposed["development"] = Decimal("1.5")
    proposed["reserve"] -= transfer
    assert sum(proposed.values()) == Decimal("50") - Decimal(str(accounting["occupied_cny"]))
    proposal = {
        "schema_version": "development-retest-followup-allocation-proposal-v1",
        "policy_name": "teaching-retest-followup-20261028",
        "suite_sha256": digest(suite), "revision": suite["revision"],
        "authorization_ledger_sha256": ledger_sha, "original_accounting": accounting,
        "total_authorization_cny": "50", "additional_authorization_cny": "0",
        "proposed_remaining_cny": {k: str(v) for k, v in proposed.items()},
        "transfer_reserve_to_development_cny": str(transfer),
        "requires_explicit_user_authorization": True, "authorization_granted": False,
        "modes": ["candidate"], "case_count": 3, "run_limit_including_embedding_cny": "1.5",
        "completion_guaranteed": False, "independent_acceptance": False,
        "note": "One new candidate-mode development run only; not renewed baseline/candidate pair or formal acceptance.",
    }
    kwargs = dict(revision=suite["revision"], exposed_hashes={s["sha256"] for s in exposure["sources"]},
                  budget_cny=Decimal("1.5"))
    current = retest_preflight(suite, source_dir, ledger=accounting, **kwargs)
    simulated = deepcopy(accounting)
    simulated["remaining_cny"] = {k: str(v) for k, v in proposed.items()}
    after_approval = retest_preflight(suite, source_dir, ledger=simulated, **kwargs)
    assert current["issues"] == ["development_stage_balance_insufficient"]
    assert after_approval["passed"] and not after_approval["budget_authorized"]

    replay_dir = ROOT / "tmp/rag-retest-checkout-6683a46/tmp/teaching-retest-20261028-candidate-1"
    replays = []
    for cid in ("retest_bfs_discovery", "retest_dijkstra_updates"):
        path = replay_dir / f"{cid}.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        sources = saved["retrieval"]["sources"]
        pack = saved["teaching_evidence_pack"]
        rebuilt = build_pack(raw_facts_for_catalog(pack, sources), sources, saved["teaching_plan"])
        excluded = [f["fact_id"] for f in pack["facts"] if f["fact_id"] not in {n["fact_id"] for n in rebuilt["facts"]}]
        row = {"case_id": cid, "saved_file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
               "input_fact_count": len(pack["facts"]), "retained_fact_count": len(rebuilt["facts"]),
               "excluded_fact_ids": excluded, "issues": rebuilt["issues"],
               "source_scope_replay_only": True, "semantic_review_complete": False}
        if cid == "retest_bfs_discovery":
            before = next(f for f in saved["artifact"]["frames"] if f["frame_id"] == "f_003")
            after = next(f for f in compile_algorithm_trace(saved["artifact"])["frames"] if f["frame_id"] == "f_003")
            state = after["state_snapshot"]
            queued = [q["vertex"] for q in state["queue"]]
            assert queued == ["POOL", "FOIL", "FOUL", "COOL"]
            assert all(state["colors"][v] == "gray" for v in queued)
            queue_panel = next(v for v in after["visual_objects"] if v["id"] == "queue_panel")
            assert [cell["value"] for cell in queue_panel["cells"]] == queued
            row["bfs_frame_replay"] = {"frame_id": "f_003", "before_snapshot_sha256": digest(before["state_snapshot"]),
                "after_snapshot_sha256": digest(state), "queue": queued,
                "before_colors": before["state_snapshot"]["colors"], "after_colors": state["colors"],
                "queue_panel_matches": True, "original_paid_artifact_modified": False}
        replays.append(row)
    bound = stage_output_bound("candidate", 3, gateway_attempts=3)
    budget = {"schema_version": "development-followup-budget-preflight-v1", "suite_sha256": digest(suite),
        "pricing_checked_at": "2026-10-28", "generation_cny_per_million": {"input": "3", "output": "12"},
        "embedding_cny_per_million": "0.5", "conversion": "conservative fixed 10 CNY/USD; not market FX",
        "pricing_sources": ["https://api-docs.deepseek.com/quick_start/pricing/", "https://help.aliyun.com/zh/model-studio/text-embedding-v4"],
        "selected_output_only_bound": bound,
        "selected_output_reservation_cny": str(Decimal(bound["allowed_output_tokens"]) * 12 / 1_000_000),
        "run_limit_including_embedding_cny": "1.5", "complete_worst_case_envelope": False,
        "completion_guaranteed": False, "provider_calls": 0,
        "current_preflight": current, "simulated_preflight_after_authorization": after_approval}
    receipt = {"schema_version": "development-followup-preparation-v1", "suite_sha256": digest(suite),
        "previous_suite_sha256": digest(old_suite), "revision": suite["revision"],
        "tasks_sources_and_model_config_unchanged": {k: suite[k] == old_suite[k] for k in ("cases", "sources", "model_config_sha256")},
        "provider_calls": 0, "ledger_mutations": 0, "quality_acceptance_passed": False,
        "independent_acceptance": False, "new_independent_sources_consumed": False,
        "paid_execution_ready": False, "blocked_on": "explicit_authorization_for_new_reserve_transfer"}
    assert ledger_sha == hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    for name, data in (("suite.json", suite), ("allocation-proposal.json", proposal),
                       ("budget-preflight.json", budget), ("offline-replay.json", replays),
                       ("preparation-receipt.json", receipt)):
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"suite_sha256": digest(suite), "provider_calls": 0, "replay_issues": [r["issues"] for r in replays],
                      "preflight_issues": current["issues"], "reserve_transfer_cny": str(transfer)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
