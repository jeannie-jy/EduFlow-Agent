"""Assemble immutable online results into a private sentence-review workspace.

The frozen manifest and PDF hashes are checked before any files are copied.
This creates an *unscored* template: an empty verdict is deliberately invalid
until a human has compared that sentence to its cited chunk and visible PDF.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from evals.runners.audit_goal95_holdout import clauses, validate_manifest


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare_review(manifest: dict[str, Any], source_dir: Path,
                   runs: dict[str, Path], output_dir: Path) -> dict[str, Any]:
    """Require exactly one complete, source-bound run for each frozen PDF."""
    preflight = validate_manifest(manifest, source_dir)
    expected_files = set(manifest) - {"_meta"}
    if set(runs) != expected_files:
        raise ValueError("Exactly one named run per frozen PDF is required")
    if output_dir.exists():
        raise FileExistsError("Review output already exists; never overwrite annotations")

    staged: list[tuple[str, bytes]] = []
    template: dict[str, Any] = {"cases": {}}
    receipt: dict[str, Any] = {"preflight": {key: value for key, value in preflight.items()
                                            if key != "names"}, "runs": {}, "artifacts": {}}
    for filename in sorted(expected_files):
        run_dir = runs[filename]
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        names = {case["name"] for case in manifest[filename]}
        produced = {case.get("name") for case in report.get("cases", [])}
        if (report.get("errors") or produced != names
                or len(report.get("cases", [])) != len(names)
                or report.get("verified_source_sha256")
                != manifest["_meta"]["source_sha256"][filename]
                or not report.get("acceptance_project_deleted")):
            raise ValueError(f"Incomplete or unbound acceptance run: {filename}")
        budget = report.get("budget") or {}
        if (not isinstance(budget.get("reserved_upper_cny"), (int, float))
                or not isinstance(budget.get("limit_cny"), (int, float))
                or not 0 <= budget["reserved_upper_cny"] <= budget["limit_cny"]):
            raise ValueError(f"Invalid cost reservation: {filename}")
        receipt["runs"][filename] = {
            "directory": str(run_dir.resolve()),
            "reserved_upper_cny": budget["reserved_upper_cny"],
            "estimated_cny": budget.get("estimated_cny"),
            "provider_invoice_checked": budget.get("provider_invoice_checked", False),
        }
        for name in sorted(names):
            source = run_dir / f"{name}-artifact.json"
            data = source.read_bytes()
            artifact = json.loads(data)
            frames = artifact.get("frames")
            if not isinstance(frames, list) or not frames:
                raise ValueError(f"Missing final frames: {name}")
            digest = _digest(source)
            receipt["artifacts"][name] = digest
            template["cases"][name] = {
                "artifact_sha256": digest,
                "ratings": [[{"verdict": None, "page": None, "reason": "",
                             "text": sentence}
                            for sentence in clauses(str(frame.get("narration") or ""))]
                           for frame in frames],
                "fact_evidence": {},
            }
            staged.append((name, data))
    output_dir.mkdir(parents=True)
    for name, data in staged:
        (output_dir / f"{name}-artifact.json").write_bytes(data)
    (output_dir / "review-template.json").write_text(
        json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True,
                        help="One FILENAME=RUN_DIRECTORY mapping per source PDF")
    args = parser.parse_args()
    runs: dict[str, Path] = {}
    for value in args.run:
        if "=" not in value:
            parser.error("--run must be FILENAME=RUN_DIRECTORY")
        filename, directory = value.split("=", 1)
        if filename in runs:
            parser.error(f"Duplicate run mapping: {filename}")
        runs[filename] = Path(directory)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    receipt = prepare_review(manifest, args.source_dir, runs, args.output_dir)
    print(json.dumps({"cases": len(receipt["artifacts"]),
                      "reserved_upper_cny": round(sum(row["reserved_upper_cny"]
                                                      for row in receipt["runs"].values()), 6),
                      "output_dir": str(args.output_dir)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
