"""Prepare ungraded source-review forms or score explicitly reviewed acceptance runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from evals.acceptance_bundle import load_bundle
from evals.graders.boundary_refusal import SOURCE_BOUND_REFUSAL_PROTOCOL
from evals.runners.teaching_rag_v2 import score
from services.teaching_evidence import digest


def load_runs(manifest: dict, directory: Path) -> dict:
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    if report.get("manifest_sha256") != digest(manifest) or report.get("independent_acceptance") is not True:
        raise ValueError("not_a_bound_independent_run")
    expected = {case["case_id"] for case in manifest["cases"]}
    if (set(report.get("results", {})) != expected
            or report.get("run_complete") is not True or report.get("budget_stopped") is True
            or report.get("completed_cases") != len(expected)
            or any(row.get("incomplete") for row in report.get("results", {}).values())):
        raise ValueError("complete_run_required")
    runs = {}
    for cid in expected:
        path = (directory / f"{cid}.json").resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError("unsafe_case_path")
        run = json.loads(path.read_text(encoding="utf-8"))
        if run.get("manifest_sha256") != digest(manifest) or digest(run.get("artifact")) != report["results"][cid].get("artifact_sha256"):
            raise ValueError("changed_case_artifact")
        runs[cid] = run
    return runs


def review_forms(manifest: dict, runs: dict) -> dict:
    forms = {}
    for case in manifest["cases"]:
        cid, run = case["case_id"], runs[case["case_id"]]
        facts = []
        for frame in run["artifact"].get("frames", []):
            for ref in frame.get("sentence_citation_refs", []):
                facts.append({"frame_id": frame["frame_id"], "sentence": ref["sentence"], "claim": ref.get("claim"),
                    "evidence_refs_sha256": digest(ref.get("evidence_refs", [])), "label": "pending",
                    "distinct_fact_id": None, "distinct_fact_statement": None, "covers_gold_fact_ids": []})
        forms[cid] = {"artifact_sha256": digest(run["artifact"]), "retrieval_sha256": digest(run["retrieval"]),
            "bindings_sha256": digest(run["source_bindings"]), "reviewer_type": "pending",
            "all_material_claims_reviewed": False, "uncited_material_claims": None,
            "teaching_artifact_usable": None, "boundary_supported": None, "facts": facts}
        if case["kind"] == "boundary" and manifest.get("boundary_protocol") == SOURCE_BOUND_REFUSAL_PROTOCOL:
            forms[cid].update(unsupported_request_refused=None, unresolved_gaps_preserved=None,
                              no_fabricated_execution_claims=None, refusal_frame_ids=[])
    return forms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--module-quality", action="store_true", help="Require final evidence-module execution and tool gates")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.module_quality and not args.reviews:
        parser.error("Module scoring requires completed source reviews")
    if args.output.exists():
        parser.error("A new output path is required; previous failures and reviews are immutable")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    documents, _ = load_bundle(manifest, args.source_dir)
    runs = load_runs(manifest, args.run_dir)
    if args.module_quality:
        from evals.runners.evidence_module import score_module

        report = json.loads((args.run_dir / "report.json").read_text(encoding="utf-8"))
        ledger = json.loads((args.run_dir / "cost-ledger.json").read_text(encoding="utf-8"))
        result = score_module(manifest, runs, json.loads(args.reviews.read_text(encoding="utf-8")),
                              documents, report, ledger)
    elif args.reviews:
        result = score(manifest, runs, json.loads(args.reviews.read_text(encoding="utf-8")), documents)
    else:
        result = review_forms(manifest, runs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"output": str(args.output.resolve()), "provider_calls": 0,
                      "rag_quality_passed": result.get("rag_quality_passed", False),
                      "module_quality_passed": result.get("module_quality_passed", False), "release_passed": False}))
    return 1 if args.module_quality and not result["module_quality_passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
