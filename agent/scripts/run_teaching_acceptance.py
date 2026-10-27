"""Independent local-source acceptance. Defaults to offline preflight, never payment."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from evals.acceptance_bundle import bundle_preflight, shared_workspace
from scripts.rag_next_stage_preflight import audit_ledger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--stage", choices=["baseline", "candidate"], required=True)
    parser.add_argument("--envelope", type=Path)
    parser.add_argument("--credential-material-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--budget-cny", type=Decimal)
    parser.add_argument("--pricing-checked")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    envelope = json.loads(args.envelope.read_text(encoding="utf-8")) if args.envelope else None
    readiness = bundle_preflight(manifest, args.source_dir, stage=args.stage, revision=revision, envelope=envelope)
    workspace = shared_workspace(root)
    ledger = workspace / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"
    readiness["ledger"] = audit_ledger(ledger)
    print(json.dumps(readiness, ensure_ascii=False, indent=2))
    if not args.execute:
        return 0 if readiness["passed"] else 1
    if not readiness["passed"]:
        parser.error("Frozen-source and complete-cost preflight must pass before execution")
    upper = Decimal(readiness["cost_envelope"]["upper_cny"])
    today = datetime.now(UTC).date().isoformat()
    if (not args.budget_cny or not args.budget_cny.is_finite() or not 0 < args.budget_cny <= 15
            or upper > args.budget_cny or not args.credential_material_id or not args.output_dir
            or args.pricing_checked != today or envelope.get("pricing_checked_at") != today):
        parser.error("Explicit complete budget <=15 CNY, current verified prices, credential reference and new output required")
    available = readiness["ledger"].get("remaining_cny", {}).get(args.stage, 0)
    if upper > Decimal(str(available)):
        parser.error("Full envelope exceeds existing stage authorization; do not start a partial paid benchmark")
    tracked_dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no", "--", "agent"], cwd=root, text=True)
    if tracked_dirty.strip():
        parser.error("Frozen execution requires clean tracked backend files; unrelated .gitignore changes are excluded")
    args.independent_v2, args.agentic_v3, args.implementation = True, args.stage == "candidate", None
    args.authorization_ledger, args.environment_file, args.compose_workspace = ledger, workspace / ".env", workspace
    args.budget_cny = float(args.budget_cny)
    from scripts.run_public_teaching_bench import run

    asyncio.run(run(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
