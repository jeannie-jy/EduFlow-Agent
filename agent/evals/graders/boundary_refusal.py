"""Opt-in boundary grading: reviewed refusal may retain verified counterevidence."""

from evals.graders.evidence_spans import measure
from services.teaching_evidence import digest

LEGACY_BOUNDARY_PROTOCOL = "empty-evidence-refusal-v1"
SOURCE_BOUND_REFUSAL_PROTOCOL = "source-bound-refusal-v2"
BOUNDARY_PROTOCOLS = {LEGACY_BOUNDARY_PROTOCOL, SOURCE_BOUND_REFUSAL_PROTOCOL}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def source_bound_refusal(artifact, review, bindings, documents, *, valid_citation):
    """Bindings prove provenance, while explicit bound review supplies semantics."""
    flags = ("boundary_supported", "unsupported_request_refused", "unresolved_gaps_preserved",
             "no_fabricated_execution_claims")
    known = all(type(review.get(key)) is bool for key in flags)
    if not known or not all(review[key] for key in flags) or review.get("uncited_material_claims") != []:
        return False, known
    frames = artifact.get("frames", [])
    if not isinstance(frames, list) or any(not isinstance(frame, dict) for frame in frames):
        return False, True
    ids = [frame.get("frame_id") for frame in frames]
    refused = review.get("refusal_frame_ids")
    if (not frames or not all(_text(fid) for fid in ids) or len(ids) != len(set(ids))
            or not isinstance(refused, list) or not refused or not all(_text(fid) for fid in refused)
            or len(refused) != len(set(refused)) or not set(refused) <= set(ids)
            or any(not _text(frame.get("narration")) for frame in frames if frame.get("frame_id") in refused)):
        return False, True
    graph = artifact.get("knowledge_graph") or {}
    if not isinstance(graph, dict):
        return False, True
    catalog = graph.get("sources", [])
    if not isinstance(catalog, list) or any(not isinstance(source, dict) for source in catalog):
        return False, True
    qualified = [{**source, "source_key": source.get("source_key", source.get("source_id"))} for source in catalog]
    if measure([], qualified, bindings, documents)["reason"] is not None:
        return False, True
    for frame in frames:
        sentence_refs = frame.get("sentence_citation_refs", [])
        legacy_refs = frame.get("citation_refs", [])
        if (not isinstance(sentence_refs, list) or not isinstance(legacy_refs, list)
                or any(not isinstance(ref, dict) for ref in sentence_refs + legacy_refs)):
            return False, True
        for ref in sentence_refs:
            if (type(ref.get("sentence")) is not int or ref["sentence"] < 1 or not _text(ref.get("claim"))
                    or not _text(frame.get("narration"))
                    or ref["claim"].rstrip("。！？!?；;") not in frame["narration"]
                    or not isinstance(ref.get("evidence_refs"), list)
                    or any(not isinstance(citation, dict) for citation in ref["evidence_refs"])):
                return False, True
        # Legacy frame citations may duplicate sentence proofs, never add an
        # unreviewed source claim outside that exact sentence-level coverage.
        for legacy in legacy_refs:
            if not any(all(legacy.get(key) == citation.get(key) for key in
                           ("source_id", "chunk_id", "version", "locator"))
                       for ref in sentence_refs for citation in ref["evidence_refs"]):
                return False, True
    refs = [(frame.get("frame_id"), ref) for frame in frames for ref in frame.get("sentence_citation_refs", [])]
    expected = {(fid, ref.get("sentence")): ref for fid, ref in refs}
    annotations = review.get("facts", [])
    if (not isinstance(annotations, list) or any(not isinstance(item, dict) for item in annotations)
            or any(not _text(item.get("frame_id")) or type(item.get("sentence")) is not int for item in annotations)):
        return False, True
    keys = [(item.get("frame_id"), item.get("sentence")) for item in annotations]
    if len(expected) != len(refs) or len(keys) != len(set(keys)) or set(keys) != set(expected):
        return False, True
    for item in annotations:
        ref = expected[(item.get("frame_id"), item.get("sentence"))]
        citations = ref.get("evidence_refs", [])
        if (not citations or item.get("claim") != ref.get("claim") or item.get("label") != "supported"
                or item.get("evidence_refs_sha256") != digest(citations)
                or not _text(item.get("distinct_fact_id")) or not _text(item.get("distinct_fact_statement"))
                or item.get("covers_gold_fact_ids") != []
                or any(not valid_citation(citation, catalog) for citation in citations)):
            return False, True
    # Retained pack facts are also material claims; do not leave unreviewed facts
    # in a refusal's payload. Never trust a pack merely for being present.
    retained = []
    claims = {(ref.get("fact_id"), ref.get("claim")) for _, ref in refs}
    for pack in (artifact.get("teaching_evidence_pack"), graph.get("teaching_evidence_pack")):
        if pack is None:
            continue
        from services.teaching_evidence import validate_pack

        try:
            validate_pack(pack, catalog)
        except (ValueError, KeyError, TypeError, AttributeError):
            return False, True
        if any((fact.get("fact_id"), fact.get("statement")) not in claims for fact in pack.get("facts", [])):
            return False, True
        retained.extend(pack["facts"])
    plan = artifact.get("teaching_plan") or {}
    if not isinstance(plan, dict) or not isinstance(plan.get("facts", []), list):
        return False, True
    if any(fact not in retained for fact in plan.get("facts", [])):
        return False, True
    return True, True
