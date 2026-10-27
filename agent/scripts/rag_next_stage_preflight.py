"""Read-only budget audit. Never creates, migrates or releases an authorization."""

from __future__ import annotations

import argparse
import json
import sqlite3
from decimal import ROUND_CEILING, Decimal
from pathlib import Path


def audit_ledger(path: Path) -> dict:
    if not path.is_file():
        return {"available": False, "reason": "authorization_ledger_missing"}
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        policy = connection.execute("SELECT name,caps_json FROM budget_policies ORDER BY id DESC LIMIT 1").fetchone()
        used = dict(connection.execute("""SELECT r.stage,SUM(COALESCE(u.upper_nano,r.upper_nano))
            FROM reservations r LEFT JOIN usage_settlements u USING(request_id) GROUP BY r.stage"""))
    caps = json.loads(policy[1])
    return {"available": True, "policy": policy[0], "invoice_verified": False,
            "occupied_cny": sum(used.values()) / 1_000_000_000,
            "remaining_cny": {stage: (cap - used.get(stage, 0)) / 1_000_000_000 for stage, cap in caps.items()}}


def envelope_cost(envelope: dict) -> dict:
    """All attempts, batches, embedding and search calls must be explicit."""
    requests = envelope.get("requests")
    if not isinstance(requests, list) or not requests:
        raise ValueError("explicit_request_envelope_required")
    total = Decimal(0)
    for row in requests:
        count = row["count"]
        if type(count) is not int or count < 1:
            raise ValueError("invalid_request_count")
        amount = Decimal(str(row.get("fixed_cny_per_request", 0)))
        for direction in ("input", "output"):
            tokens = row.get(f"{direction}_tokens", 0)
            price = Decimal(str(row.get(f"{direction}_cny_per_million", 0)))
            if type(tokens) is not int or tokens < 0 or not price.is_finite() or price < 0:
                raise ValueError("invalid_token_envelope")
            amount += Decimal(tokens) * price / 1_000_000
        if not amount.is_finite() or amount < 0:
            raise ValueError("invalid_request_price")
        total += count * amount
    upper = total.quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)
    return {"upper_cny": str(upper), "request_count": sum(row["count"] for row in requests),
            "complete_envelope_declared": envelope.get("all_attempts_and_batches_included") is True,
            "pricing_checked_at": envelope.get("pricing_checked_at"),
            "authorization_granted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, default=Path("../tmp/rag-teaching-20261012/authorization-50cny.sqlite3"))
    parser.add_argument("--envelope", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--documents", type=Path, help="Canonical document map consumed by teaching_rag_v2.preflight")
    args = parser.parse_args()
    if bool(args.manifest) != bool(args.documents):
        parser.error("--manifest and --documents must be supplied together")
    result = {"ledger": audit_ledger(args.ledger), "provider_calls": 0, "formal_acceptance_ready": False,
              "required_before_paid_run": ["frozen_independent_manifest", "source_review", "complete_priced_envelope", "explicit_budget_authorization"]}
    if args.envelope:
        result["envelope"] = envelope_cost(json.loads(args.envelope.read_text(encoding="utf-8")))
    if args.manifest:
        from evals.runners.teaching_rag_v2 import preflight

        result["independent_manifest"] = preflight(json.loads(args.manifest.read_text(encoding="utf-8")),
                                                   json.loads(args.documents.read_text(encoding="utf-8")))
    from config import get_settings

    settings = get_settings()
    result["provider_readiness"] = {"web_search_enabled": settings.web_search_enabled,
        "tavily_credential_configured": bool(settings.tavily_api_key),
        "agentic_rag_enabled": settings.agentic_rag_enabled,
        "agentic_open_rag_enabled": settings.agentic_open_rag_enabled,
        "reranker_cache_present": settings.reranker_model_dir.is_dir()}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
