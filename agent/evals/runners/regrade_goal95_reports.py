"""Read-only correction of legacy acceptance reports using actual frame refs.

Older reports counted Knowledge graph sources as if their pages were cited by
the narration. This recomputes the structural score from immutable artifacts;
it never edits a frozen report and does not make a semantic accuracy claim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from scripts.acceptance_material_rag import grade_case


def regrade(manifest: dict[str, Any], receipt: dict[str, Any], artifacts_dir: Path) -> dict[str, Any]:
    expected_files = set(manifest) - {"_meta"}
    if set(receipt.get("runs") or {}) != expected_files:
        raise ValueError("Receipt does not contain every frozen source")
    details = []
    for filename in sorted(expected_files):
        directory = Path(receipt["runs"][filename]["directory"])
        report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
        if (report.get("errors") or report.get("verified_source_sha256")
                != manifest["_meta"]["source_sha256"][filename]):
            raise ValueError(f"Run differs from frozen source: {filename}")
        cases = {row["name"]: row for row in report["cases"]}
        if set(cases) != {row["name"] for row in manifest[filename]}:
            raise ValueError(f"Run cases differ from frozen manifest: {filename}")
        for case in manifest[filename]:
            name = case["name"]
            path = artifacts_dir / f"{name}-artifact.json"
            with path.open("rb") as stream:
                actual_hash = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual_hash != receipt["artifacts"].get(name):
                raise ValueError(f"Artifact differs from collected receipt: {name}")
            artifact = json.loads(path.read_text(encoding="utf-8"))
            refs = [ref for frame in artifact.get("frames", []) if isinstance(frame, dict)
                    for ref in frame.get("citation_refs") or [] if isinstance(ref, dict)]
            row = cases[name]
            score = grade_case({f"page:{page}" for page in case["gold_pages"]},
                               row["retrieved"], refs, artifact, row.get("retrieval_status"))
            details.append({"name": name, "original_auto_passed": bool(row.get("passed")),
                            "corrected_auto_passed": score["delivered_passed"],
                            "retrieved_gold_page": score["retrieval_passed"],
                            "negative": not bool(case["gold_pages"]),
                            "actual_frame_citation_count": len(refs)})
    return {
        "original_positive_passed": sum(row["original_auto_passed"] for row in details if not row["negative"]),
        "corrected_positive_passed": sum(row["corrected_auto_passed"] for row in details if not row["negative"]),
        "original_negative_safe": sum(row["original_auto_passed"] for row in details if row["negative"]),
        "corrected_negative_safe": sum(row["corrected_auto_passed"] for row in details if row["negative"]),
        "changes": [row for row in details if row["original_auto_passed"] != row["corrected_auto_passed"]],
        "cases": details,
        "limits": "Structural frame-reference regrade only; not a human semantic citation audit.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--artifacts-dir", type=Path, required=True)
    args = parser.parse_args()
    result = regrade(json.loads(args.manifest.read_text(encoding="utf-8")),
                     json.loads(args.receipt.read_text(encoding="utf-8")), args.artifacts_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
