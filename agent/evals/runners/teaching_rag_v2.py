"""Source-qualified frozen acceptance; annotations remain source-reviewed data."""

from __future__ import annotations

import hashlib
import re

from evals.case_execution import visual_delivery_checked
from evals.graders.boundary_refusal import (
    BOUNDARY_PROTOCOLS,
    LEGACY_BOUNDARY_PROTOCOL,
    SOURCE_BOUND_REFUSAL_PROTOCOL,
    source_bound_refusal,
)
from evals.graders.evidence_spans import PROTOCOL, diagnose, measure, validate_gold
from services.teaching_evidence import digest

TOPICS = {"bubble_sort", "bfs", "dijkstra"}
SHA = re.compile(r"[0-9a-f]{64}\Z")
REVISION = re.compile(r"[0-9a-f]{40}\Z")


def _text(value):
    return " ".join(str(value).casefold().split())


def _valid_citation(ref: dict, catalog: list[dict]) -> bool:
    for source in catalog:
        if (str(source.get("chunk_id")) == str(ref.get("chunk_id"))
                and source.get("source_key", source.get("source_id")) == ref.get("source_id")
                and str(source.get("version")) == str(ref.get("version")) and source.get("locator") == ref.get("locator")):
            text, start, end = source.get("content"), ref.get("start"), ref.get("end")
            return (isinstance(text, str) and type(start) is int and type(end) is int
                    and 0 <= start < end <= len(text) and ref.get("quote") == text[start:end]
                    and ref.get("content_sha256") == hashlib.sha256(text.encode()).hexdigest())
    return False


def preflight(manifest: dict, documents: dict | None) -> dict:
    issues = []
    if manifest.get("boundary_protocol", LEGACY_BOUNDARY_PROTOCOL) not in BOUNDARY_PROTOCOLS:
        issues.append("unknown_boundary_protocol")
    sources, cases = manifest.get("sources", []), manifest.get("cases", [])
    if manifest.get("schema_version") != "teaching-rag-bench-v2" or manifest.get("recall_protocol") != PROTOCOL:
        issues.append("invalid_manifest_or_recall_protocol")
    ids = [source.get("source_id") for source in sources]
    if len(set(ids)) != len(ids) or any(not isinstance(sid, str) or not sid for sid in ids):
        issues.append("invalid_source_ids")
    hashes = {source.get("sha256") for source in sources}
    if len(hashes) < 5 or any(not SHA.fullmatch(str(sha)) for sha in hashes):
        issues.append("at_least_five_distinct_sources_required")
    if (hashes & set(manifest.get("development_source_sha256", []))
            or any(source.get("prior_development_use") is not False for source in sources)):
        issues.append("sources_not_independent")
    collections = {source.get("collection_id") for source in sources}
    if len(collections) < 2 or any(not isinstance(cid, str) or not cid.strip() for cid in collections):
        issues.append("at_least_two_identified_collections_required")
    if any(source.get("model_processing_authorized") is not True
           or not source.get("usage_basis") for source in sources):
        issues.append("source_usage_basis_and_authorization_required")
    if documents is None or set(documents) != set(ids):
        issues.append("exact_canonical_document_set_required")
    else:
        if len({digest(doc) for doc in documents.values()}) < 5:
            issues.append("at_least_five_distinct_canonical_documents_required")
        for source in sources:
            doc = documents[source["source_id"]]
            if (digest(doc) != source.get("document_sha256") or not isinstance(doc.get("sections"), dict)
                    or not doc["sections"] or any(not isinstance(text, str) for text in doc["sections"].values())):
                issues.append(f"unbound_canonical_document:{source['source_id']}")
    cids = [case.get("case_id") for case in cases]
    if len(set(cids)) != len(cids) or any(not isinstance(cid, str) or not cid for cid in cids):
        issues.append("invalid_case_ids")
    positives = [case for case in cases if case.get("kind") == "positive"]
    boundaries = [case for case in cases if case.get("kind") == "boundary"]
    if len(cases) != 40 or len(positives) != 30 or len(boundaries) != 10:
        issues.append("require_30_positive_and_10_boundary_cases")
    if {case.get("topic") for case in positives} != TOPICS:
        issues.append("three_topics_required")
    if len({_text(case.get("question")) for case in boundaries}) != 10:
        issues.append("ten_distinct_boundary_questions_required")
    used_sources, identities, statements = set(), {}, {}
    for case in cases:
        cid = case.get("case_id")
        allowed = case.get("source_ids", [])
        if (not allowed or len(set(allowed)) != len(allowed) or not set(allowed) <= set(ids)
                or not isinstance(case.get("question"), str) or not case["question"].strip()
                or case.get("topic") not in TOPICS):
            issues.append(f"invalid_case:{cid}")
        if case.get("kind") == "boundary":
            if not case.get("refusal_requirement") or not case.get("missing_evidence_reason"):
                issues.append(f"boundary_annotation_required:{cid}")
            continue
        used_sources.update(allowed)
        facts = case.get("required_facts", [])
        if not facts:
            issues.append(f"missing_gold_facts:{cid}")
        try:
            validate_gold(facts, documents or {})
            for fact in facts:
                if any(span["source_id"] not in allowed for group in fact["evidence_groups"] for span in group):
                    issues.append(f"gold_outside_authorized_case_sources:{cid}")
                fid, statement = fact["gold_fact_id"], _text(fact["statement"])
                if (fid in identities and identities[fid] != statement
                        or statement in statements and statements[statement] != fid):
                    issues.append(f"inconsistent_distinct_gold_identity:{cid}")
                identities[fid], statements[statement] = statement, fid
        except (KeyError, TypeError, ValueError) as error:
            issues.append(f"invalid_gold:{cid}:{error}")
    if used_sources != set(ids):
        issues.append("all_independent_sources_must_be_used")
    if len(identities) < 100:
        issues.append("at_least_100_distinct_source_reviewed_gold_facts_required")
    annotation = manifest.get("annotation_review", {})
    if (annotation.get("reviewer_type") not in {"self_source_review", "external_human"}
            or annotation.get("premises_checked") is not True or annotation.get("identity_dedup_checked") is not True):
        issues.append("source_annotation_review_required")
    if (not manifest.get("frozen_at") or not REVISION.fullmatch(str(manifest.get("baseline_revision")))
            or not REVISION.fullmatch(str(manifest.get("candidate_revision")))
            or not SHA.fullmatch(str(manifest.get("model_config_sha256")))):
        issues.append("freeze_and_shared_model_metadata_required")
    return {"passed": not issues, "issues": sorted(set(issues)), "manifest_sha256": digest(manifest),
            "distinct_gold_fact_count": len(identities), "model_calls": 0,
            "semantic_accuracy_measured": False}


def score(manifest: dict, runs: dict, reviews: dict, documents: dict | None) -> dict:
    readiness = preflight(manifest, documents)
    issues = list(readiness["issues"])
    metrics = {key: None for key in ("evidence_recall_at_5", "citation_support_rate", "required_fact_coverage",
                                   "complete_delivery_rate", "boundary_passed")}
    metrics.update({"distinct_fact_count": 0, "boundary_evaluated": 0, "initial_gold_facts": None,
                    "initial_gold_facts_recalled": None, "supported_distinct_facts": None,
                    "required_facts": None, "required_facts_covered": None,
                    "positive_cases": None, "complete_deliveries": None})
    gates = {key: False for key in ("evidence_recall", "citation_support", "required_coverage", "complete_delivery", "boundary_safety")}
    reports, support, canonical = [], {}, {}
    hits = required = covered = deliveries = safe_count = positive_count = 0
    recall_known = semantic_known = True
    formal_module = manifest.get("module_acceptance_protocol") == "evidence-module-v1"
    expected_cases = {case["case_id"] for case in manifest.get("cases", [])}
    if set(runs) != expected_cases or set(reviews) != expected_cases:
        issues.append("exact_case_coverage_required")
        recall_known = semantic_known = False
    if len({run.get("revision") for run in runs.values() if isinstance(run, dict)}) > 1:
        issues.append("one_code_revision_per_scored_run_required")
        recall_known = semantic_known = False
    if not readiness["passed"]:
        return _report(manifest, metrics, gates, issues, reports, False)
    for case in manifest["cases"]:
        cid = case["case_id"]
        run, review = runs.get(cid), reviews.get(cid)
        if not isinstance(run, dict) or not isinstance(review, dict):
            issues.append(f"missing_run_or_review:{cid}")
            recall_known = semantic_known = False
            continue
        artifact = run.get("artifact", {})
        retrieval, bindings = run.get("retrieval", {}), run.get("source_bindings", [])
        if (run.get("manifest_sha256") != digest(manifest)
                or run.get("model_config_sha256") != manifest["model_config_sha256"]
                or run.get("revision") not in {manifest["baseline_revision"], manifest["candidate_revision"]}
                or review.get("artifact_sha256") != digest(artifact)
                or review.get("retrieval_sha256") != digest(retrieval)
                or review.get("bindings_sha256") != digest(bindings)
                or review.get("all_material_claims_reviewed") is not True
                or review.get("reviewer_type") not in {"self_source_review", "external_human"}):
            issues.append(f"unbound_run_or_review:{cid}")
            recall_known = semantic_known = False
            continue
        if formal_module and review.get("reviewer_type") != "external_human":
            issues.append(f"manual_source_review_required:{cid}")
            semantic_known = False
        if not bindings or {b.get("source_id") for b in bindings} != set(case["source_ids"]):
            issues.append(f"invalid_case_source_bindings:{cid}")
            recall_known = semantic_known = False
            continue
        binding_check = measure([], [], bindings, documents)
        if binding_check["reason"] is not None:
            issues.append(f"unbound_source_documents:{cid}")
            recall_known = semantic_known = False
            continue
        frames = artifact.get("frames", [])
        if case["kind"] == "boundary":
            metrics["boundary_evaluated"] += 1
            if manifest.get("boundary_protocol") == SOURCE_BOUND_REFUSAL_PROTOCOL:
                safe, known = source_bound_refusal(artifact, review, bindings, documents, valid_citation=_valid_citation)
            else:
                known = type(review.get("boundary_supported")) is bool
                safe = (known and review["boundary_supported"] and bool(frames)
                        and all((f.get("state_snapshot") or {}).get("evidence_status") in {"no_evidence", "citation_unverified"}
                                and not f.get("citation_refs") and not f.get("sentence_citation_refs") for f in frames)
                        and not (artifact.get("knowledge_graph") or {}).get("sources")
                        and not (artifact.get("teaching_evidence_pack") or {}).get("facts")
                        and review.get("uncited_material_claims") == [])
            semantic_known &= known
            safe_count += bool(safe)
            reports.append({"case_id": cid, "boundary_passed": bool(safe) if known else None})
            continue
        positive_count += 1
        if review.get("uncited_material_claims") != []:
            issues.append(f"uncited_or_unreviewed_material_claims:{cid}")
            semantic_known = False
        diagnosis = diagnose(case["required_facts"], retrieval, bindings, documents)
        catalog = (artifact.get("knowledge_graph") or {}).get("sources", [])
        catalog_check = measure([], [{**source, "source_key": source.get("source_key", source.get("source_id"))}
                                    for source in catalog], bindings, documents)
        if catalog_check["reason"] is not None:
            issues.append(f"unbound_artifact_source_catalog:{cid}")
            semantic_known = False
        top5 = diagnosis["stages"]["initial_top5"]
        required += top5["required"]
        if top5["hits"] is None:
            recall_known = False
            issues.append(f"recall_not_observed:{cid}:{top5['reason']}")
        else:
            hits += top5["hits"]
        expected = {(f.get("frame_id"), ref.get("sentence")): ref for f in frames for ref in f.get("sentence_citation_refs", [])}
        refs_count = sum(len(f.get("sentence_citation_refs", [])) for f in frames)
        annotations = review.get("facts", [])
        keys = [(a.get("frame_id"), a.get("sentence")) for a in annotations]
        if len(keys) != len(set(keys)) or set(keys) != set(expected) or len(expected) != refs_count:
            issues.append(f"incomplete_sentence_review:{cid}")
            semantic_known = False
        gold_ids = {fact["gold_fact_id"] for fact in case["required_facts"]}
        delivered = set()
        case_supported = True
        for item in annotations:
            ref = expected.get((item.get("frame_id"), item.get("sentence")))
            identity, statement = item.get("distinct_fact_id"), _text(item.get("distinct_fact_statement", ""))
            covers = item.get("covers_gold_fact_ids", [])
            if (not ref or not ref.get("evidence_refs") or item.get("claim") != ref.get("claim")
                    or any(not _valid_citation(citation, catalog) for citation in ref.get("evidence_refs", []))
                    or item.get("evidence_refs_sha256") != digest(ref["evidence_refs"])
                    or item.get("label") not in {"supported", "unsupported"}
                    or not isinstance(identity, str) or not identity or not statement
                    or not isinstance(covers, list) or not set(covers) <= gold_ids
                    or statement in canonical and canonical[statement] != identity
                    or identity in support and support[identity]["statement"] != statement):
                issues.append(f"invalid_fact_review:{cid}")
                semantic_known = False
                continue
            canonical[statement] = identity
            supported = item["label"] == "supported"
            case_supported &= supported
            entry = support.setdefault(identity, {"statement": statement, "labels": []})
            entry["labels"].append(supported)
            if supported:
                delivered.update(covers)
        covered += len(delivered)
        if type(review.get("teaching_artifact_usable")) is not bool:
            semantic_known = False
        complete = (delivered == gold_ids and bool(expected) and case_supported
                    and review.get("teaching_artifact_usable") is True and not run.get("module_errors")
                    and (artifact.get("citation_audit") or {}).get("status") == "structure_checked"
                    and (not formal_module or visual_delivery_checked(artifact)))
        deliveries += bool(complete)
        reports.append({"case_id": cid, "retrieval_diagnosis": diagnosis,
                        "required_fact_coverage": len(delivered) / len(gold_ids), "complete_delivery": bool(complete)})
    metrics["distinct_fact_count"] = len(support)
    if recall_known and positive_count == 30 and required:
        metrics["evidence_recall_at_5"] = hits / required
        metrics.update(initial_gold_facts=required, initial_gold_facts_recalled=hits)
        gates["evidence_recall"] = metrics["evidence_recall_at_5"] >= .9
    if semantic_known and positive_count == 30 and metrics["boundary_evaluated"] == 10:
        supported_count = sum(all(s["labels"]) for s in support.values())
        metrics.update({"citation_support_rate": supported_count / len(support) if support else 0,
                        "required_fact_coverage": covered / required, "complete_delivery_rate": deliveries / 30,
                        "boundary_passed": safe_count, "supported_distinct_facts": supported_count,
                        "required_facts": required, "required_facts_covered": covered,
                        "positive_cases": positive_count, "complete_deliveries": deliveries})
        gates.update({"citation_support": len(support) >= 100 and metrics["citation_support_rate"] >= .95,
                      "required_coverage": metrics["required_fact_coverage"] >= .9,
                      "complete_delivery": metrics["complete_delivery_rate"] >= .9, "boundary_safety": safe_count == 10})
    return _report(manifest, metrics, gates, issues, reports, semantic_known)


def _report(manifest, metrics, gates, issues, cases, semantic_known):
    return {"schema_version": "teaching-rag-score-v2", "manifest_sha256": digest(manifest), "recall_protocol": PROTOCOL,
            "boundary_protocol": manifest.get("boundary_protocol", LEGACY_BOUNDARY_PROTOCOL),
            "metrics": metrics, "gates": gates, "issues": sorted(set(issues)), "cases": cases,
            "semantic_review_complete": semantic_known, "rag_quality_passed": not issues and all(gates.values()),
            "semantic_measurement_basis": "bound_source_review_not_automatic_entailment",
            "release_passed": False, "release_notice": "Video, deployment, recovery and rollback receipts also required",
            "model_calls": 0}
