"""Validate a human sentence-level citation audit against exact DSL artifacts.

P: factual sentence supported by its own correct page reference.
M: fact appears in a source page but lacks a sentence-level locator.
W: wrong locator, unsupported fact, or unmarked self-invented example.
B: accurate evidence-boundary notice. N: nonfactual interface/instruction text.
This deliberately does not use an LLM judge or count source-ID propagation as
factual citation correctness.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

VERDICTS = {"P", "M", "W", "B", "N"}


def sentences(value: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[。！？])|\n", value) if part.strip()]


def audit(artifacts_dir: Path, annotations: dict) -> dict:
    totals: Counter[str] = Counter()
    cases = []
    for name, item in annotations["cases"].items():
        path = artifacts_dir / f"{name}-artifact.json"
        data = path.read_bytes()
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha != item["artifact_sha256"]:
            raise ValueError(f"Artifact changed: {name}")
        frames = json.loads(data)["frames"]
        if len(frames) != len(item["ratings"]):
            raise ValueError(f"Frame count mismatch: {name}")
        counts: Counter[str] = Counter()
        for index, (frame, ratings) in enumerate(zip(frames, item["ratings"], strict=True), 1):
            clauses = sentences(frame.get("narration", ""))
            if len(clauses) != len(ratings) or not set(ratings) <= VERDICTS:
                raise ValueError(f"Sentence audit incomplete: {name} frame {index}")
            counts.update(ratings)
        totals.update(counts)
        cases.append({"name": name, "sentence_count": sum(counts.values()), "verdicts": dict(counts)})
    factual = totals["P"] + totals["M"] + totals["W"]
    return {
        "cases": cases, "verdicts": dict(totals), "factual_sentences": factual,
        "strict_sentence_citation_accuracy": round(totals["P"] / factual, 4) if factual else None,
        "definition": "P/(P+M+W); manual audit of narration only, not visual-object labels",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(
        args.artifacts_dir,
        json.loads(args.annotations.read_text(encoding="utf-8")),
    ), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
