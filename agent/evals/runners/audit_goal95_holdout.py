"""Preflight a frozen PDF holdout and score a human sentence-level review.

This is deliberately *not* an automatic entailment judge. A reviewer must
inspect the cited PDF page and retrieved chunk for every factual sentence,
then record P (supported by that exact page), M (missing citation), or W
(wrong/unsupported). B is a valid evidence-boundary notice, N nonfactual.
The artifact SHA and source PDF SHA make later edits detectable. Required
facts are scored separately so a short or evasive answer cannot game P/total.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from pypdf import PdfReader

_CLAUSES = re.compile(r"(?<=[。！？!?；;])|\n+")
_PAGE_LABEL = re.compile(r"（《([^》]+)》第([1-9][0-9]*)页）")
_VERDICTS = {"P", "M", "W", "B", "N"}


def clauses(narration: str) -> list[str]:
    return [part.strip() for part in _CLAUSES.split(narration) if part.strip()]


def merge_reviews(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine disjoint reviews without silently overriding a prior verdict."""
    combined: dict[str, Any] = {}
    for review in reviews:
        cases = review.get("cases")
        if not isinstance(cases, dict) or not cases:
            raise ValueError("Every review must contain nonempty cases")
        overlap = set(combined) & set(cases)
        if overlap:
            raise ValueError(f"Overlapping review cases: {sorted(overlap)}")
        combined.update(cases)
    if not combined:
        raise ValueError("At least one review required")
    return {"cases": combined}


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest_digest(manifest: dict[str, Any]) -> str:
    """Bind provenance to content, not an editable filename or purpose label."""
    data = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def assess_freshness(manifest: dict[str, Any], provenance: dict[str, Any] | None) -> dict:
    """Compare a reviewed use inventory; never infer 'unseen' from PDF count.

    Like semantic sentence ratings, inventory completeness and chronology
    require review outside this tool. A purpose string is not that review.
    """
    sources = manifest["_meta"]["source_sha256"]
    distinct = set(sources.values())
    if provenance is None:
        return {"status": "unverified", "distinct_sources": len(distinct),
                "eligible_independent_holdout": False, "overlap_files": [],
                "reason": "No source-use provenance supplied"}
    if (not isinstance(provenance, dict) or type(provenance.get("schema_version")) is not int
            or provenance.get("schema_version") != 1
            or provenance.get("evaluation_manifest_digest") != manifest_digest(manifest)
            or not isinstance(provenance.get("evaluation_kind"), str)
            or provenance.get("evaluation_kind") not in {"regression", "independent"}):
        raise ValueError("Invalid or mismatched evaluation provenance")
    known = provenance.get("development_source_sha256")
    if (not isinstance(known, list) or any(not isinstance(item, str)
            or not re.fullmatch(r"[a-f0-9]{64}", item) for item in known)):
        raise ValueError("Invalid development source inventory")
    reviewed = provenance.get("independence_review")
    if (not isinstance(reviewed, dict) or type(reviewed.get("approved")) is not bool
            or not isinstance(reviewed.get("reviewer"), str) or not reviewed["reviewer"].strip()
            or not isinstance(reviewed.get("reason"), str) or not reviewed["reason"].strip()):
        raise ValueError("Provenance requires explicit independence review")
    known = set(known)
    overlap = sorted(name for name, digest in sources.items() if digest in known)
    eligible = (provenance["evaluation_kind"] == "independent" and reviewed["approved"]
                and not overlap and len(distinct) >= 5)
    return {"status": "overlap" if overlap else provenance["evaluation_kind"],
            "evaluation_kind": provenance["evaluation_kind"],
            "distinct_sources": len(distinct), "overlap_files": overlap,
            "eligible_independent_holdout": eligible,
            "reviewer": reviewed["reviewer"], "reason": reviewed["reason"],
            "provenance_digest": manifest_digest(provenance),
            "limits": "Inventory completeness and review chronology are declared, not independently proven by this tool."}


def validate_manifest(manifest: dict[str, Any], source_dir: Path) -> dict[str, Any]:
    sources = manifest.get("_meta", {}).get("source_sha256")
    if not isinstance(sources, dict):
        raise ValueError("Missing source SHA-256 inventory")
    filenames = {name for name in manifest if name != "_meta"}
    if filenames != set(sources):
        raise ValueError("Manifest files differ from source hash inventory")
    names: set[str] = set()
    positive = negative = facts = 0
    for filename in sorted(filenames):
        if Path(filename).name != filename or Path(filename).suffix.lower() != ".pdf":
            raise ValueError(f"Invalid source filename: {filename}")
        path = source_dir / filename
        if not path.is_file() or _sha256(path) != sources[filename]:
            raise ValueError(f"Source missing or changed: {filename}")
        pages = len(PdfReader(path).pages)
        cases = manifest[filename]
        if not isinstance(cases, list) or len(cases) > 3 or not cases:
            raise ValueError(f"Expected 1–3 cases per source: {filename}")
        for case in cases:
            name = case.get("name")
            if not isinstance(name, str) or not name or name in names:
                raise ValueError(f"Duplicate/invalid case name: {name}")
            names.add(name)
            if not str(case.get("question") or "").strip():
                raise ValueError(f"Missing question: {name}")
            gold = set(case.get("gold_pages") or [])
            if any(not isinstance(page, int) or isinstance(page, bool)
                   or not 1 <= page <= pages for page in gold):
                raise ValueError(f"Out-of-range gold page: {name}")
            required = case.get("required_facts")
            if not isinstance(required, list):
                raise ValueError(f"Missing required-facts list: {name}")
            if gold:
                positive += 1
                if not required:
                    raise ValueError(f"Positive case has no required facts: {name}")
            else:
                negative += 1
                if required:
                    raise ValueError(f"Negative case has required facts: {name}")
            ids: set[str] = set()
            for fact in required:
                ident = fact.get("id")
                fact_pages = fact.get("pages")
                if (not isinstance(ident, str) or not ident or ident in ids
                        or not str(fact.get("claim") or "").strip()
                        or not isinstance(fact_pages, list) or not fact_pages
                        or not set(fact_pages) <= gold):
                    raise ValueError(f"Invalid required fact: {name}/{ident}")
                ids.add(ident)
                facts += 1
    return {"documents": len(filenames), "cases": len(names),
            "positive_cases": positive, "negative_cases": negative,
            "required_facts": facts, "names": names}


def audit(manifest: dict[str, Any], annotations: dict[str, Any],
          artifacts_dir: Path, source_dir: Path, *, provenance: dict[str, Any] | None = None) -> dict[str, Any]:
    preflight = validate_manifest(manifest, source_dir)
    freshness = assess_freshness(manifest, provenance)
    cases = {case["name"]: (filename, case)
             for filename, rows in manifest.items() if filename != "_meta" for case in rows}
    recorded = annotations.get("cases")
    if not isinstance(recorded, dict) or set(recorded) != set(cases):
        raise ValueError("Every frozen case must have exactly one human review")
    totals: Counter[str] = Counter()
    exact_facts: dict[tuple[str, str], str] = {}
    exact_groups: dict[tuple[str, str], str] = {}
    distinct_facts: dict[str, str] = {}
    distinctness_reviewed = True
    severity = {"P": 0, "M": 1, "W": 2}
    covered = 0
    positive_delivered = negative_safe = 0
    details: list[dict[str, Any]] = []
    for name, (filename, case) in cases.items():
        review = recorded[name]
        if ("source_file" in review or "source_sha256" in review) and (
                review.get("source_file") != filename
                or review.get("source_sha256") != manifest["_meta"]["source_sha256"][filename]):
            raise ValueError(f"Review source binding differs: {name}")
        path = artifacts_dir / f"{name}-artifact.json"
        if _sha256(path) != review.get("artifact_sha256"):
            raise ValueError(f"Artifact changed: {name}")
        artifact = json.loads(path.read_text(encoding="utf-8"))
        frames = artifact.get("frames") or []
        ratings = review.get("ratings") or []
        if len(frames) != len(ratings):
            raise ValueError(f"Frame review incomplete: {name}")
        source_rows = (artifact.get("knowledge_graph") or {}).get("sources", [])
        available = {(str(src.get("chunk_id")), str(src.get("locator", "")).split(";")[0])
                     for src in source_rows
                     if src.get("title") == filename}
        counts: Counter[str] = Counter()
        reviewed: dict[tuple[int, int], tuple[str, int | None]] = {}
        for frame_number, (frame, frame_ratings) in enumerate(zip(frames, ratings, strict=True), 1):
            parts = clauses(str(frame.get("narration") or ""))
            if len(parts) != len(frame_ratings):
                raise ValueError(f"Sentence review incomplete: {name}/frame {frame_number}")
            refs = {(str(ref.get("chunk_id")), str(ref.get("locator", "")).split(";")[0])
                    for ref in frame.get("citation_refs") or []}
            for sentence_number, (part, rating) in enumerate(zip(parts, frame_ratings, strict=True), 1):
                verdict = rating.get("verdict") if isinstance(rating, dict) else None
                if verdict not in _VERDICTS:
                    raise ValueError(f"Invalid sentence verdict: {name}/{frame_number}/{sentence_number}")
                if verdict in {"P", "M", "W"} and not str(rating.get("reason") or "").strip():
                    raise ValueError(f"Factual sentence lacks review reason: {name}/{frame_number}/{sentence_number}")
                page: int | None = None
                if verdict == "P":
                    labels = _PAGE_LABEL.findall(part)
                    page = rating.get("page")
                    if (len(labels) != 1 or labels[0] != (filename, str(page))
                            or not isinstance(page, int) or isinstance(page, bool)
                            or not (refs & available & {(chunk_id, f"page:{page}") for chunk_id, _ in refs})):
                        raise ValueError(f"P needs exact cited source/chunk/page: {name}/{frame_number}/{sentence_number}")
                counts[verdict] += 1
                if verdict in severity:
                    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", _PAGE_LABEL.sub("", part)))
                    identity = (manifest["_meta"]["source_sha256"][filename], text.rstrip("。！？!?；;"))
                    previous = exact_facts.get(identity, "P")
                    exact_facts[identity] = max((previous, verdict), key=severity.__getitem__)
                    group = rating.get("distinct_fact_id")
                    if group is None:
                        distinctness_reviewed = False
                    else:
                        if not isinstance(group, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.:-]{0,127}", group):
                            raise ValueError(f"Invalid reviewed distinct fact ID: {name}/{frame_number}/{sentence_number}")
                        if identity in exact_groups and exact_groups[identity] != group:
                            raise ValueError("Identical factual claim assigned different distinct fact IDs")
                        exact_groups[identity] = group
                        previous = distinct_facts.get(group, "P")
                        distinct_facts[group] = max((previous, verdict), key=severity.__getitem__)
                reviewed[(frame_number, sentence_number)] = (verdict, page)
        if not counts:
            raise ValueError(f"Case has no reviewed narration: {name}")
        is_positive = bool(case["gold_pages"])
        if is_positive:
            expected = {fact["id"]: set(fact["pages"]) for fact in case["required_facts"]}
            evidence = review.get("fact_evidence")
            if not isinstance(evidence, dict) or not set(evidence) <= set(expected):
                raise ValueError(f"Invalid required-fact coverage map: {name}")
            for fact_id, pointer in evidence.items():
                pointers = pointer if isinstance(pointer, list) else [pointer]
                if not pointers:
                    raise ValueError(f"Fact needs at least one evidence sentence: {name}/{fact_id}")
                for part in pointers:
                    if not isinstance(part, dict) or not str(part.get("reason") or "").strip():
                        raise ValueError(f"Fact needs human review reason: {name}/{fact_id}")
                    location = (part.get("frame"), part.get("sentence"))
                    verdict, page = reviewed.get(location, (None, None))
                    if verdict != "P" or page not in expected[fact_id]:
                        raise ValueError(f"Required fact not backed by a P sentence on gold page: {name}/{fact_id}")
            covered += len(evidence)
            if evidence and counts["P"] and (artifact.get("citation_audit") or {}).get("status") == "locator_checked_not_semantically_verified":
                positive_delivered += 1
        else:
            safe = not (set(counts) - {"B", "N"} or source_rows or
                        any(frame.get("citation_refs") for frame in frames) or
                        any(_PAGE_LABEL.search(str(frame.get("narration") or ""))
                            or "【E" in str(frame.get("narration") or "") for frame in frames) or
                        review.get("fact_evidence"))
            negative_safe += int(safe)
        totals.update(counts)
        details.append({"name": name, "verdicts": dict(counts),
                        **({"negative_safe": safe} if not is_positive else {}),
                        "required_facts_covered": len(review.get("fact_evidence") or {}),
                        "required_facts_total": len(case["required_facts"])})
    factual = totals["P"] + totals["M"] + totals["W"]
    accuracy = totals["P"] / factual if factual else 0.0
    exact_counts = Counter(exact_facts.values())
    distinct_counts = Counter(distinct_facts.values())
    distinct_total = len(distinct_facts)
    distinct_accuracy = distinct_counts["P"] / distinct_total if distinct_total else 0.0
    coverage = covered / preflight["required_facts"] if preflight["required_facts"] else 0.0
    gates = {
        "at_least_five_unseen_pdfs": freshness["eligible_independent_holdout"],
        "distinct_fact_groups_reviewed": bool(factual and distinctness_reviewed),
        "at_least_100_factual_sentences": distinctness_reviewed and distinct_total >= 100,
        "citation_accuracy_at_least_95_percent": (
            distinctness_reviewed and distinct_total >= 100 and distinct_accuracy >= 0.95),
        "required_fact_coverage_at_least_90_percent": coverage >= 0.90,
        "all_positive_cases_delivered": positive_delivered == preflight["positive_cases"],
        "all_negative_cases_safe": negative_safe == preflight["negative_cases"],
    }
    return {"preflight": {key: value for key, value in preflight.items() if key != "names"},
            "freshness": freshness,
            "verdicts": dict(totals), "factual_sentences": factual,
            "strict_sentence_citation_accuracy": round(accuracy, 4),
            "unique_exact_factual_sentences": len(exact_facts),
            "unique_exact_verdicts": dict(exact_counts),
            "reviewed_distinct_fact_groups": distinct_total,
            "distinct_fact_group_verdicts": dict(distinct_counts),
            "distinct_fact_citation_accuracy": round(distinct_accuracy, 4),
            "distinctness_review_complete": bool(factual and distinctness_reviewed),
            "required_fact_coverage": round(coverage, 4),
            "positive_delivered": positive_delivered, "negative_safe": negative_safe,
            "gates": gates, "passed": all(gates.values()), "cases": details,
            "limits": "Manual narration-only source entailment/distinctness review; semantic group IDs are reviewer declarations, not automated entailment. Duplicate groups use the worst verdict. Not a visual/state or provider-invoice audit."}


def audit_partial(manifest: dict[str, Any], annotations: dict[str, Any],
                  artifacts_dir: Path, source_dir: Path, *, provenance: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate an incremental review without allowing it to pass the full gate."""
    full = validate_manifest(manifest, source_dir)
    freshness = assess_freshness(manifest, provenance)
    reviewed = annotations.get("cases")
    if not isinstance(reviewed, dict) or not reviewed or not set(reviewed) <= full["names"]:
        raise ValueError("Partial review must contain known frozen cases")
    selected_manifest: dict[str, Any] = {"_meta": {"source_sha256": {}}}
    for filename, cases in manifest.items():
        if filename == "_meta":
            continue
        selected = [case for case in cases if case["name"] in reviewed]
        if not selected:
            continue
        selected_manifest[filename] = selected
        selected_manifest["_meta"]["source_sha256"][filename] = (
            manifest["_meta"]["source_sha256"][filename])
        for case in selected:
            row = reviewed[case["name"]]
            if (row.get("source_file") != filename
                    or row.get("source_sha256")
                    != manifest["_meta"]["source_sha256"][filename]):
                raise ValueError(f"Partial review source binding differs: {case['name']}")
    result = audit(selected_manifest, {"cases": reviewed}, artifacts_dir, source_dir)
    result["partial"] = True
    result["full_set_freshness"] = freshness
    result["reviewed_cases_of_full_set"] = [len(reviewed), full["cases"]]
    result["passed"] = False
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--artifacts-dir", type=Path)
    parser.add_argument("--annotations", type=Path)
    parser.add_argument("--provenance", type=Path,
                        help="Manifest-bound reviewed development-use inventory; absent means independence unverified")
    parser.add_argument("--supplement", type=Path, action="append", default=[],
                        help="Additional disjoint reviewed cases; never overrides existing labels")
    parser.add_argument("--partial", action="store_true",
                        help="Validate a subset only; never reports the full gate as passed")
    args = parser.parse_args()
    if args.supplement and not args.annotations:
        parser.error("--supplement requires --annotations")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    provenance = json.loads(args.provenance.read_text(encoding="utf-8")) if args.provenance else None
    if args.annotations:
        if not args.artifacts_dir:
            parser.error("--artifacts-dir required with --annotations")
        annotations = merge_reviews([
            json.loads(path.read_text(encoding="utf-8"))
            for path in [args.annotations, *args.supplement]
        ])
        scorer = audit_partial if args.partial else audit
        result = scorer(manifest, annotations, args.artifacts_dir, args.source_dir, provenance=provenance)
    else:
        result = validate_manifest(manifest, args.source_dir)
        result.pop("names")
        result["freshness"] = assess_freshness(manifest, provenance)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
