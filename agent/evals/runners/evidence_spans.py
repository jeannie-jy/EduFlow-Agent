"""Reproduce source-span diagnostics from a frozen local input bundle."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from evals.graders.evidence_spans import diagnose
from services.teaching_evidence import digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True,
                        help="JSON containing facts, retrieval, bindings and canonical documents")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    bundle = json.loads(args.input.read_text(encoding="utf-8"))
    result = diagnose(bundle["facts"], bundle["retrieval"], bundle["bindings"], bundle["documents"])
    result["input_sha256"] = digest(bundle)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create also prevents a concurrent run from overwriting evidence.
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
