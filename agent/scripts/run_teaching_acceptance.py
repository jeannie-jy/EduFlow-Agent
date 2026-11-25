"""Independent local-source acceptance. Defaults to offline preflight, never payment."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from evals.acceptance_bundle import bundle_preflight, resolve_authorization_ledger, shared_workspace
from scripts.rag_next_stage_preflight import audit_ledger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--stage", choices=["baseline", "candidate"], required=True)
    parser.add_argument("--envelope", type=Path)
    parser.add_argument("--budget-policy", choices=["full-envelope", "hard-cap-trial"], default="full-envelope")
    parser.add_argument("--credential-material-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--budget-cny", type=Decimal)
    parser.add_argument("--hard-cap-trial-ceiling-cny", type=Decimal, default=Decimal("6.5"),
                        help="Explicit separately approved trial ceiling, at most 15 CNY; default remains 6.5")
    parser.add_argument("--pricing-checked")
    parser.add_argument("--reranker-model-dir", type=Path,
                        help="Verified local reranker directory; defaults to the shared workspace model cache")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--authorization-ledger", type=Path,
                        help="Existing separately approved ledger inside shared workspace tmp; never creates one")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    envelope = json.loads(args.envelope.read_text(encoding="utf-8")) if args.envelope else None
    readiness = bundle_preflight(manifest, args.source_dir, stage=args.stage, revision=revision, envelope=envelope,
                                 budget_policy=args.budget_policy)
    workspace = shared_workspace(root)
    ledger = resolve_authorization_ledger(workspace, args.authorization_ledger)
    readiness["ledger"] = audit_ledger(ledger)
    if readiness["passed"] and manifest.get("module_acceptance_protocol") == "evidence-module-v1":
        from config import Settings
        from services.local_reranker import check_reranker_runtime

        settings = Settings(_env_file=workspace / ".env")
        configured = args.reranker_model_dir
        if configured is None and "reranker_model_dir" in settings.model_fields_set:
            configured = settings.reranker_model_dir
        directory = (workspace / (configured or "agent/.cache/models/bge-reranker-v2-m3")).resolve()
        args.reranker_model_dir = directory
        args.reranker_device = settings.reranker_device
        try:
            readiness["reranker_runtime"] = {"passed": True, "directory": str(directory),
                **check_reranker_runtime(directory, settings.reranker_device)}
        except Exception as error:
            readiness["passed"] = False
            readiness["issues"] = sorted(set(readiness["issues"]) | {"local_reranker_runtime_unavailable"})
            readiness["reranker_runtime"] = {"passed": False, "directory": str(directory),
                                              "error_type": type(error).__name__}
        args.reranker_runtime = readiness["reranker_runtime"]
    print(json.dumps(readiness, ensure_ascii=False, indent=2))
    if not args.execute:
        return 0 if readiness["passed"] else 1
    if not readiness["passed"]:
        parser.error("Frozen-source, runtime and selected budget-policy preflight must pass before execution")
    trial = args.budget_policy == "hard-cap-trial"
    upper = Decimal(readiness["cost_envelope"]["upper_cny"]) if readiness["cost_envelope"] else None
    today = datetime.now(UTC).date().isoformat()
    if (not args.budget_cny or not args.budget_cny.is_finite() or not 0 < args.budget_cny <= 15
            or not args.hard_cap_trial_ceiling_cny.is_finite()
            or not 0 < args.hard_cap_trial_ceiling_cny <= 15
            or (trial and args.budget_cny > args.hard_cap_trial_ceiling_cny)
            or (not trial and (upper is None or upper > args.budget_cny))
            or not args.credential_material_id or not args.output_dir
            or args.pricing_checked != today or (envelope and envelope.get("pricing_checked_at") != today)):
        parser.error("Explicit budget within reviewed trial ceiling (default 6.5, maximum 15 CNY), current verified prices, credential reference and new output required")
    available = readiness["ledger"].get("remaining_cny", {}).get(args.stage, 0)
    if args.budget_cny > Decimal(str(available)):
        parser.error("Run limit exceeds remaining stage authorization")
    if not trial and upper > Decimal(str(available)):
        parser.error("Full envelope exceeds existing stage authorization")
    tracked_dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no", "--", "agent"], cwd=root, text=True)
    if tracked_dirty.strip():
        parser.error("Frozen execution requires clean tracked backend files; unrelated .gitignore changes are excluded")
    args.independent_v2, args.agentic_v3, args.implementation = True, args.stage == "candidate", None
    args.authorization_ledger, args.environment_file, args.compose_workspace = ledger, workspace / ".env", workspace
    args.budget_cny = float(args.budget_cny)
    from scripts.run_public_teaching_bench import run

    report = asyncio.run(run(args))
    return 0 if report.get("run_complete") else 2


if __name__ == "__main__":
    raise SystemExit(main())
