"""Small production-default DEVELOPMENT retest on already exposed sources.

Default is read-only preflight. It never changes stage allocations, treats a
small run as independent acceptance, or consumes the new held-out sources.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from evals.acceptance_bundle import (
    case_constraints,
    case_sources,
    load_bundle,
    local_file,
    resolve_authorization_ledger,
    shared_workspace,
)
from scripts.rag_next_stage_preflight import audit_ledger
from services.teaching_evidence import digest


def resolve_retest_ledger(workspace: Path, override: Path | None) -> Path:
    return resolve_authorization_ledger(workspace, override)


def retest_preflight(suite: dict, source_dir: Path, *, revision: str, exposed_hashes: set[str],
                     ledger: dict, budget_cny: Decimal, failure_report: dict | None = None,
                     exposure: dict | None = None) -> dict:
    load_bundle(suite, source_dir)
    issues = []
    failure_replay = suite.get("schema_version") == "teaching-rag-failure-retest-v1"
    if not failure_replay and suite.get("schema_version") != "teaching-rag-development-retest-v1":
        issues.append("development_retest_suite_required")
    if suite.get("revision") != revision:
        issues.append("execution_revision_not_frozen")
    profile = suite.get("evaluation_profile")
    if isinstance(profile, dict) and "workflow_budget" in profile:
        from evals.production_workflow import frozen_workflow_limits

        try:
            frozen_workflow_limits(profile)
        except ValueError:
            issues.append("frozen_workflow_limits_required")
        profile = {k: v for k, v in profile.items() if k != "workflow_budget"}
    if profile != {"modules": ["frames"], "generation": "production_defaults", "network": False}:
        issues.append("production_frames_profile_required")
    cases, sources = suite.get("cases", []), suite.get("sources", [])
    sids = {source["source_id"] for source in sources}
    topics = {case.get("topic") for case in cases}
    case_count_valid = 1 <= len(cases) <= 3 if failure_replay else len(cases) == 3
    if (not case_count_valid or (not failure_replay and topics != {"bubble_sort", "bfs", "dijkstra"})
            or not topics <= {"bubble_sort", "bfs", "dijkstra"}
            or len({case.get("case_id") for case in cases}) != len(cases)):
        issues.append("one_to_three_distinct_failures_required" if failure_replay
                      else "three_distinct_development_tasks_required")
    if failure_replay:
        if (not isinstance(failure_report, dict) or not isinstance(exposure, dict)
                or digest(failure_report) != suite.get("failure_report_sha256")
                or failure_report.get("manifest_sha256") != digest(exposure)
                or failure_report.get("quality_acceptance_passed") is not False):
            issues.append("bound_failed_run_required")
        else:
            original = {case["case_id"]: case for case in exposure.get("cases", [])}
            for case in cases:
                prior = original.get(case.get("case_id"), {})
                result = failure_report.get("results", {}).get(case.get("case_id"), {})
                if (result.get("known_delivery_failure") is not True
                        or any(case.get(key) != prior.get(key)
                               for key in ("question", "topic", "source_ids", "constraints"))):
                    issues.append("unchanged_recorded_failure_required")
    if (not sources or any(source.get("prior_development_use") is not True
                           or source["sha256"] not in exposed_hashes for source in sources)):
        issues.append("retest_requires_already_exposed_sources")
    if any(source.get("model_processing_authorized") is not True or not source.get("usage_basis") for source in sources):
        issues.append("source_usage_authorization_required")
    for case in cases:
        if (set(case) - {"case_id", "topic", "kind", "question", "source_ids", "constraints"}
                or case.get("kind") != "development"
                or not isinstance(case.get("question"), str) or not case["question"].strip()
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(case.get("case_id", "")))):
            issues.append("unscored_development_case_required")
        try:
            if not set(case_sources(case)) <= sids or case.get("constraints"):
                issues.append("unmodified_production_constraints_required")
            case_constraints(case)
        except ValueError as error:
            issues.append(str(error))
    if not re.fullmatch(r"[0-9a-f]{64}", str(suite.get("model_config_sha256", ""))):
        issues.append("frozen_model_configuration_required")
    if not budget_cny.is_finite() or not 0 < budget_cny <= Decimal("1.5"):
        issues.append("explicit_retest_limit_at_most_1_5_cny")
    available = Decimal(str(ledger.get("remaining_cny", {}).get("development", 0)))
    if budget_cny.is_finite() and budget_cny > available:
        issues.append("development_stage_balance_insufficient")
    if not ledger.get("available"):
        issues.append("original_authorization_ledger_required")
    return {"passed": not issues, "issues": sorted(set(issues)), "suite_sha256": digest(suite),
        "provider_calls": 0, "independent_acceptance": False, "quality_acceptance_passed": False,
        "budget_authorized": False, "requested_run_limit_cny": str(budget_cny),
        "development_stage_remaining_cny": str(available), "production_profile": suite.get("evaluation_profile")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--mode", choices=["baseline", "candidate"], required=True)
    parser.add_argument("--budget-cny", type=Decimal, default=Decimal("1.5"))
    parser.add_argument("--credential-material-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--pricing-checked")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--authorization-ledger", type=Path,
                        help="Existing separately approved ledger inside shared workspace tmp; never creates one")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    workspace = shared_workspace(root)
    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    source_dir = (root / suite["source_dir"]).resolve()
    if not source_dir.is_relative_to(root) or not source_dir.is_dir():
        parser.error("Source directory must stay inside checkout")
    exposure_path = (root / suite["source_exposure_manifest"]).resolve()
    if not exposure_path.is_relative_to(root) or not exposure_path.is_file():
        parser.error("Bound prior exposure manifest required")
    exposure = json.loads(exposure_path.read_text(encoding="utf-8"))
    if digest(exposure) != suite["source_exposure_manifest_sha256"]:
        parser.error("Source exposure manifest changed")
    failure_report = None
    if suite.get("schema_version") == "teaching-rag-failure-retest-v1":
        failure_report = json.loads(local_file(root, suite["failure_report"]).read_text(encoding="utf-8"))
    ledger = resolve_retest_ledger(workspace, args.authorization_ledger)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    readiness = retest_preflight(suite, source_dir, revision=revision,
        exposed_hashes={source["sha256"] for source in exposure["sources"]}, ledger=audit_ledger(ledger),
        budget_cny=args.budget_cny, failure_report=failure_report, exposure=exposure)
    print(json.dumps(readiness, ensure_ascii=False, indent=2))
    if not args.execute:
        return 0 if readiness["passed"] else 1
    if not readiness["passed"]:
        parser.error("Preflight must pass; this command never reallocates authorization")
    if (args.pricing_checked != datetime.now(UTC).date().isoformat()
            or not args.credential_material_id or not args.output_dir):
        parser.error("Current price check, owned credential reference and new output required")
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no", "--", "agent"], cwd=root, text=True)
    if dirty.strip():
        parser.error("Clean frozen backend checkout required")
    args.manifest, args.source_dir = args.suite, source_dir
    args.stage, args.agentic_v3, args.implementation = "development", args.mode == "candidate", None
    args.independent_v2, args.production_retest = True, True
    args.authorization_ledger, args.environment_file, args.compose_workspace = ledger, workspace / ".env", workspace
    args.budget_policy = "hard-cap-development-retest"
    args.budget_cny = float(args.budget_cny)
    from scripts.run_public_teaching_bench import run

    report = asyncio.run(run(args))
    return 0 if report.get("run_complete") else 2


if __name__ == "__main__":
    raise SystemExit(main())
