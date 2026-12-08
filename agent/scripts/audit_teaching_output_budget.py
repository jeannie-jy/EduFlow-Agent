"""Fail-fast feasibility audit, explicitly NOT a complete request cost envelope."""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path

from evals.acceptance_bundle import load_bundle
from evals.runners.teaching_rag_v2 import preflight
from scripts.rag_next_stage_preflight import audit_ledger
from services.teaching_evidence import digest
from services.unstructured_material import chunks_from_document


def stage_output_bound(stage: str, case_count: int, *, gateway_attempts: int) -> dict:
    """Count selected allowed phases without assuming boundary cases are cheap.

    The two format attempts use 8192 then 16384 on truncation. Six frame
    batches cover the production maximum of twelve frames (two per batch).
    Transport errors can retain the complete reservation on each retry.
    """
    rows = [("planner", [8192, 16384], 1), ("scope_review", [4096, 8192], 2),
            ("scope_repair", [8192], 1)]
    if stage == "candidate":
        rows += [("initial_facts", [6144], 1), ("initial_review", [4096], 1),
                 ("fact_repair", [6144], 1), ("repair_review", [4096], 1)]
    elif stage == "baseline":
        rows += [("knowledge", [6144, 12288], 1), ("citation_repair", [2048, 4096], 1)]
    else:
        raise ValueError("unknown_acceptance_stage")
    rows.append(("frames", [8192, 16384], 6))
    if type(case_count) is not int or case_count < 1 or type(gateway_attempts) is not int or not 1 <= gateway_attempts <= 9:
        raise ValueError("invalid_budget_audit_bounds")
    stages = [{"phase": name, "format_attempt_output_caps": caps, "logical_calls_per_case": calls,
        "provider_requests": case_count * calls * len(caps) * gateway_attempts,
        "output_tokens": case_count * calls * sum(caps) * gateway_attempts} for name, caps, calls in rows]
    return {"stage": stage, "phases": stages, "generation_requests": sum(row["provider_requests"] for row in stages),
            "allowed_output_tokens": sum(row["output_tokens"] for row in stages)}


def audit(manifest: dict, source_dir: Path, ledger: Path, *, gateway_attempts: int, pricing_checked: str) -> dict:
    docs, parsed = load_bundle(manifest, source_dir)
    readiness = preflight(manifest, docs)
    if not readiness["passed"]:
        raise ValueError(readiness["issues"])
    accounting = audit_ledger(ledger)
    stages = []
    for stage in ("baseline", "candidate"):
        bound = stage_output_bound(stage, len(manifest["cases"]), gateway_attempts=gateway_attempts)
        # Peak $1.20/M output, conservative fixed 10 CNY/USD, no cache/off-peak discount.
        output_cost = Decimal(bound["allowed_output_tokens"]) * 12 / 1_000_000
        remaining = Decimal(str(accounting.get("remaining_cny", {}).get(stage, 0)))
        bound.update(output_only_cny=str(output_cost), existing_stage_remaining_cny=str(remaining),
            full_envelope_definitely_exceeds_stage=output_cost > remaining)
        stages.append(bound)
    index_requests, index_input_cap = 0, 0
    by_source = {source["source_id"]: source for source in manifest["sources"]}
    for sid, document in parsed.items():
        title = by_source[sid].get("filename", Path(by_source[sid]["path"]).name)
        for chunk in chunks_from_document(document)["chunks"]:
            heading = " / ".join(chunk.get("heading_path", []))
            text = f"{title}: {heading}\n{chunk['content']}" if heading else f"{title}: {chunk['content']}"
            index_requests += 1
            index_input_cap += len(json.dumps(text, ensure_ascii=False).encode("utf-8")) + 2048
    return {"schema_version": "teaching-budget-feasibility-v1", "manifest_sha256": digest(manifest),
        "pricing_checked_at": pricing_checked, "generation_peak_cny_per_million": {"input": "3", "output": "12"},
        "pricing_sources": ["https://api-docs.deepseek.com/quick_start/pricing/",
                            "https://help.aliyun.com/zh/model-studio/text-embedding-v4"],
        "currency_conversion": "fixed conservative 10 CNY/USD, not a live exchange-rate quote",
        "gateway_attempts": gateway_attempts, "stages": stages,
        "index_embedding_per_run": {"requests": index_requests, "reserved_input_cap": index_input_cap,
            "cny": str(Decimal(index_input_cap) * Decimal("0.5") / 1_000_000)},
        "query_embedding_request_caps": {"baseline": len(manifest["cases"]) * 4 * gateway_attempts,
                                         "candidate": len(manifest["cases"]) * 8 * 2 * 3 * gateway_attempts},
        "ledger": accounting, "complete_request_envelope": False, "paid_execution_ready": False,
        "measurement": "lower_bound_on_cost_of_full_allowed_reservation_envelope_not_expected_spend",
        "excluded_costs": ["all_generation_inputs", "query_embeddings", "additional_gap_assessments",
                           "schema_mode_fallback", "Tavily", "six_videos", "deployment"],
        "provider_calls": 0, "authorization_granted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--gateway-attempts", type=int, default=3)
    parser.add_argument("--pricing-checked", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("New report path required; previous cost audits remain unchanged")
    result = audit(json.loads(args.manifest.read_text(encoding="utf-8")), args.source_dir, args.ledger,
                   gateway_attempts=args.gateway_attempts, pricing_checked=args.pricing_checked)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"stages": [{key: row[key] for key in ("stage", "output_only_cny", "existing_stage_remaining_cny")}
                                for row in result["stages"]], "provider_calls": 0, "paid_execution_ready": False}, indent=2))


if __name__ == "__main__":
    main()
