"""Source-bound advisory review: useful for veto/repair, never release proof."""

from services.evidence_revision import raw_facts_for_catalog
from services.teaching_evidence import build_pack, digest


def review_schema() -> dict:
    return {"type": "object", "properties": {"reviews": {"type": "array", "maxItems": 24,
        "items": {"type": "object", "properties": {
            "fact_id": {"type": "string"},
            "verdict": {"type": "string", "enum": ["supported", "unsupported", "uncertain"]},
            "supported_component_ids": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
            "reason": {"type": "string", "minLength": 1, "maxLength": 240},
        }, "required": ["fact_id", "verdict", "supported_component_ids", "reason"], "additionalProperties": False}}},
        "required": ["reviews"], "additionalProperties": False}


def apply_advisory_review(pack: dict, sources: list[dict], response: dict, plan: dict) -> tuple[dict, dict]:
    raw = raw_facts_for_catalog(pack, sources)
    facts = {fact["fact_id"]: (fact, item) for fact, item in zip(pack["facts"], raw, strict=True)}
    reviews = response.get("reviews") if isinstance(response, dict) else None
    if not isinstance(reviews, list) or len(reviews) != len(facts):
        raise ValueError("incomplete_advisory_review")
    seen, accepted, rejected = set(), [], []
    for review in reviews:
        if not isinstance(review, dict) or set(review) != {"fact_id", "verdict", "supported_component_ids", "reason"}:
            raise ValueError("invalid_advisory_review")
        fid, verdict, cids = review["fact_id"], review["verdict"], review["supported_component_ids"]
        if not isinstance(fid, str) or fid not in facts or fid in seen:
            raise ValueError("unknown_or_duplicate_review_fact")
        fact, item = facts[fid]
        if (verdict not in {"supported", "unsupported", "uncertain"} or not isinstance(cids, list)
                or any(not isinstance(cid, str) or cid not in fact["component_ids"] for cid in cids)
                or len(cids) != len(set(cids)) or not isinstance(review["reason"], str)
                or not 1 <= len(review["reason"]) <= 240):
            raise ValueError("invalid_advisory_review_binding")
        seen.add(fid)
        if verdict == "supported" and cids:
            goal_ids = sorted({cid.split(".", 1)[0] for cid in cids})
            accepted.append({**item, "goal_ids": goal_ids, "component_ids": cids})
        else:
            rejected.append(fid)
    filtered = build_pack(accepted, sources, plan)
    if filtered["issues"]:
        raise ValueError("advisory_filter_broke_fact_structure")
    return filtered, {"status": "advisory_filtered", "input_fact_ids": list(facts),
        "input_binding": digest({"facts": pack["facts"], "catalog": pack["catalog_binding"], "plan": pack["query_plan"]}),
        "reviews": reviews, "rejected_fact_ids": rejected, "accepted_fact_ids": [fact["fact_id"] for fact in filtered["facts"]],
        "semantic_entailment_verified": False, "release_authority": False}


def review_input(pack: dict) -> dict:
    """Deduplicate exact spans without replacing them by larger source excerpts."""
    spans, facts = {}, []
    for fact in pack["facts"]:
        span_ids = []
        for ref in fact["evidence_refs"]:
            key = digest({k: v for k, v in ref.items() if k not in {"tag", "title"}})
            if key not in spans:
                spans[key] = {"span_id": key, **{k: v for k, v in ref.items() if k not in {"tag", "title"}}}
            span_ids.append(key)
        facts.append({"fact_id": fact["fact_id"], "statement": fact["statement"], "premises": fact["premises"],
                      "component_ids": fact["component_ids"], "span_ids": span_ids,
                      **({"evidence_transformations": fact["evidence_transformations"]} if fact.get("evidence_transformations") else {})})
    return {"goals": pack["goals"], "facts": facts, "spans": list(spans.values())}
