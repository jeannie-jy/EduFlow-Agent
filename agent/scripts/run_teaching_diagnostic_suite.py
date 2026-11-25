"""Run three new evidence diagnostics on the frozen production workflow."""

import argparse
import asyncio
import hashlib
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
from evals.graders.evidence_spans import PROTOCOL, validate_gold
from evals.production_workflow import validate_frozen_limits
from scripts.rag_next_stage_preflight import audit_ledger
from services.local_reranker import MODEL_ID, MODEL_REVISION, WEIGHTS_SHA256, check_reranker_runtime
from services.teaching_evidence import digest

SCHEMA = "teaching-evidence-independent-diagnostic-v1"
TARGETS = {"java_queue", "java_single_edge", "go_entrypoints"}
RERANKER = {"model_id": MODEL_ID, "revision": MODEL_REVISION, "weights_sha256": WEIGHTS_SHA256}


def validate_suite(suite, source_dir, revision):
    documents, _ = load_bundle(suite, source_dir)
    audit_bytes = local_file(source_dir, "exposure-audit.json").read_bytes()
    audit = json.loads(audit_bytes)
    profile = suite["evaluation_profile"]
    if (suite.get("schema_version") != SCHEMA or suite.get("recall_protocol") != PROTOCOL
            or suite.get("candidate_revision") != revision
            or suite.get("local_reranker") != RERANKER
            or suite.get("use_in_formal_cohort") is not False
            or suite.get("exposure_audit_sha256") != hashlib.sha256(audit_bytes).hexdigest()
            or audit["exact"]["matches"] or audit["exact"]["errors"] or audit["exact"]["scanned"] < 1
            or not re.fullmatch(r"[a-f0-9]{64}", suite.get("model_config_sha256", ""))
            or {key: value for key, value in profile.items() if key != "workflow_budget"}
            != {"modules": ["frames"], "generation": "production_defaults", "network": False}):
        raise ValueError("unfrozen_diagnostic_workflow")
    sources, cases = suite["sources"], suite["cases"]
    hashes = {source["sha256"] for source in sources}
    if (len(sources) != 3 or len(hashes) != 3 or hashes & set(suite["development_source_sha256"])
            or any(source.get("prior_development_use") is not False
                   or source.get("model_processing_authorized") is not True
                   or not source.get("usage_basis") for source in sources)):
        raise ValueError("diagnostic_sources_not_independent_or_authorized")
    if (len(cases) != 3 or len({case["case_id"] for case in cases}) != 3
            or len({case["question"] for case in cases}) != 3
            or {case["diagnostic_target"] for case in cases} != TARGETS):
        raise ValueError("three_distinct_diagnostic_targets_required")
    used = []
    for case in cases:
        expected_suffix = ".java" if case["diagnostic_target"].startswith("java") else ".go"
        requested = case_sources(case)
        case_constraints(case)
        if (case["kind"] != "positive" or len(requested) != 1 or requested[0] not in documents
                or not case["question"].strip() or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", case["case_id"])
                or not any(source["source_id"] == requested[0] and source["filename"].endswith(expected_suffix)
                           for source in sources) or not case["required_facts"]):
            raise ValueError("invalid_diagnostic_case")
        validate_gold(case["required_facts"], {requested[0]: documents[requested[0]]})
        used.extend(requested)
    if set(used) != set(documents):
        raise ValueError("diagnostic_cases_must_use_separate_sources")
    return {"suite_sha256": digest(suite), "revision": revision, "cases": len(cases),
            "required_facts": sum(len(case["required_facts"]) for case in cases)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--authorization-ledger", type=Path, required=True)
    parser.add_argument("--budget-cny", type=Decimal, required=True)
    parser.add_argument("--pricing-checked")
    parser.add_argument("--credential-material-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    workspace = shared_workspace(root)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    args.manifest = args.suite.resolve()
    args.source_dir = args.source_dir.resolve()
    suite = json.loads(args.manifest.read_text(encoding="utf-8"))
    ready = validate_suite(suite, args.source_dir, revision)
    from config import Settings

    args.environment_file = workspace / ".env"
    settings = Settings(_env_file=args.environment_file)
    validate_frozen_limits(settings, suite["evaluation_profile"])
    directory = settings.reranker_model_dir if "reranker_model_dir" in settings.model_fields_set else (
        workspace / "agent/.cache/models/bge-reranker-v2-m3")
    args.reranker_model_dir, args.reranker_device = (workspace / directory).resolve(), settings.reranker_device
    args.reranker_runtime = check_reranker_runtime(args.reranker_model_dir, args.reranker_device)
    args.authorization_ledger = resolve_authorization_ledger(workspace, args.authorization_ledger)
    ledger = audit_ledger(args.authorization_ledger)
    remaining = ledger.get("remaining_cny", {})
    budget_ready = (ledger["available"] and args.budget_cny.is_finite()
                    and 0 < args.budget_cny <= min(Decimal("1.5"), Decimal(str(remaining.get("development", 0))))
                    and remaining.get("embedding", 0) > 0)
    print(json.dumps({**ready, "reranker": args.reranker_runtime, "paid_budget_ready": budget_ready,
                      "development_remaining_cny": remaining.get("development"),
                      "embedding_remaining_cny": remaining.get("embedding"), "provider_calls": 0}, indent=2))
    if not args.execute:
        return 0 if budget_ready else 1
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no", "--", "agent"],
                                    cwd=root, text=True)
    if (not budget_ready or dirty.strip() or not args.output_dir or not args.credential_material_id
            or args.pricing_checked != datetime.now(UTC).date().isoformat()):
        parser.error("Available development limit, frozen checkout, current price check, owned credentials and output required")
    args.stage, args.implementation, args.agentic_v3 = "development", None, True
    args.independent_v2, args.production_retest, args.mode = True, True, "independent_diagnostic"
    args.budget_policy, args.compose_workspace = "hard-cap-independent-diagnostic", workspace
    args.budget_cny = float(args.budget_cny)
    from scripts.run_public_teaching_bench import run

    report = asyncio.run(run(args))
    return 0 if report.get("run_complete") else 2


if __name__ == "__main__":
    raise SystemExit(main())
