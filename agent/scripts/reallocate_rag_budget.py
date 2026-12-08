"""Apply the user-approved remaining allocation to the SAME 50 CNY ledger."""

from __future__ import annotations

import argparse
import json

from evals.cny_budget import DEFAULT_AUTHORIZATION_LEDGER, CNYAuthorization

POLICY = "agentic-v3-20261012"
ALLOWANCES = {"embedding": 1.50, "development": 3.00, "baseline": 6.50, "candidate": 6.50, "reserve": 2.54}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Append the authorized allocation (idempotent)")
    args = parser.parse_args()
    if not DEFAULT_AUTHORIZATION_LEDGER.is_file():
        parser.error("Existing authorization ledger required; do not reset the budget")
    ledger = CNYAuthorization(DEFAULT_AUTHORIZATION_LEDGER)
    snapshot = ledger.reallocate_remaining(ALLOWANCES, policy=POLICY) if args.apply else ledger.snapshot()
    print(json.dumps(snapshot, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
