"""Bind the single authorized failed run to its immutable local receipts."""

import hashlib
import json
import sys
from collections import Counter
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "agent"))

from scripts.rag_next_stage_preflight import audit_ledger  # noqa: E402
from services.teaching_evidence import digest  # noqa: E402


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    package = Path(__file__).resolve().parent
    run = ROOT / "tmp/rag-retest-checkout-3da7713/tmp/teaching-retest-followup-candidate-1"
    suite = json.loads((package / "suite.json").read_text(encoding="utf-8"))
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    cost = json.loads((run / "cost-ledger.json").read_text(encoding="utf-8"))
    applied = json.loads((package / "allocation-applied-receipt.json").read_text(encoding="utf-8"))
    assert report["manifest_sha256"] == digest(suite) == applied["suite_sha256"]
    assert report["base_revision"] == suite["revision"]
    assert report["expected_cases"] == 3 and report["completed_cases"] == 0
    assert not report["run_complete"] and not report["budget_stopped"] and report["database_cleaned"]
    assert report["results"] == {"retest_bubble_scope": {"error_type": "ValueError"}}
    assert report["development_retest"] and not report["independent_acceptance"]
    responses = sorted(run.glob("response-*.json"))
    assert len(responses) == 2
    raw = [json.loads(p.read_text(encoding="utf-8")) for p in responses]
    plan, review = [json.loads(d["choices"][0]["message"]["content"]) for d in raw]
    assert review["plan_verdict"] == "unsupported"
    verdicts = {r["component_id"]: r["verdict"] for r in review["components"]}
    assert verdicts["g1.c2"] == "unsupported" and verdicts["g2.c2"] == "uncertain"
    rows = cost["requests"]
    assert len(rows) == 52 and all(r["usage_complete"] for r in rows)
    assert all(r["settlement_status"] == "confirmed_conservative_upper" for r in rows)
    total = sum(Decimal(str(r["confirmed_upper_cny"])) for r in rows).quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)
    assert total == Decimal("0.022321000") <= Decimal("1.5")
    accounting = audit_ledger(ROOT / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3")
    assert Decimal(str(accounting["occupied_cny"])) - Decimal(str(applied["accounting_after_allocation"]["occupied_cny"])) == total
    diagnostic = {"schema_version": "development-followup-scope-diagnostic-v1", "suite_sha256": digest(suite),
        "reviewer_type": "selected_model_response_and_request_review", "semantic_review_complete": False,
        "teacher_request": suite["cases"][0]["question"],
        "generated_objectives": plan["objectives"], "generated_outline": plan["outline"],
        "generated_query_goals": plan["query_goals"], "scope_review_response": review,
        "finding": "Planner still expanded the short comparison/swap request to per-pass range changes. Independent scope review vetoed that component and was uncertain about the unsatisfied-swap branch. The veto stopped the workflow; it did not produce a corrected plan.",
        "bfs_and_dijkstra_executed": False, "full_rag_or_semantic_quality_verified": False,
        "next_development_issue": "Bounded task-scope replanning/refusal result and per-case diagnostic persistence; do not relax the gate or silently drop requirements."}
    receipt = {"schema_version": "development-followup-execution-v1", "suite_sha256": digest(suite),
        "revision": suite["revision"], "mode": "candidate", "authorization_applied": True,
        "authorized_run_count": 1, "executed_run_count": 1, "automatic_reruns": 0,
        "run_directory": run.relative_to(ROOT).as_posix(),
        "report_sha256": sha(run / "report.json"), "cost_ledger_sha256": sha(run / "cost-ledger.json"),
        "response_sha256": {p.name: sha(p) for p in responses},
        "execution_log_sha256": sha(ROOT / "tmp/teaching-retest-followup-20261028-candidate-1.log"),
        "expected_cases": 3, "completed_cases": 0, "attempted_cases": ["retest_bubble_scope"],
        "unattempted_cases": ["retest_bfs_discovery", "retest_dijkstra_updates"],
        "run_complete": False, "stop_reason": "task_scope_review_rejected", "budget_stopped": False,
        "conservative_usage_upper_cny_including_embedding": str(total),
        "provider_invoice_checked": False, "hard_cap_cny_including_embedding": "1.5",
        "provider_calls": dict(Counter(r["operation"] for r in rows)),
        "unknown_usage_count": 0, "complete_usage_receipt_count": len(rows),
        "served_models": report["served_models"], "runtime_flags": report["runtime_flags"],
        "database_cleaned": report["database_cleaned"], "temporary_database_count_verified": 0,
        "cleanup_verification": "Read-only pg_database count for public_teaching_% returned 0 after this run.",
        "independent_acceptance": False, "quality_acceptance_passed": False,
        "semantic_review_complete": False, "release_passed": False,
        "new_independent_sources_consumed": False,
        "local_reranker_and_fact_revision_reached": False,
        "final_readonly_accounting": accounting}
    for name, obj in (("execution-receipt.json", receipt), ("scope-diagnostic.json", diagnostic)):
        path = package / name
        if path.exists():
            raise ValueError("immutable_execution_summary_exists")
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"completed_cases": 0, "expected_cases": 3, "stop_reason": receipt["stop_reason"],
                      "usage_upper_cny": str(total), "final_accounting": accounting}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
