"""Request-bound atomic sentence selection for the legacy material coder."""

from __future__ import annotations

import secrets
from copy import deepcopy

from services.material_citations import (
    citation_catalog_binding,
    citation_evidence,
    compose_supported_sentences,
    resolve_quote_choices,
    sentence_repair_schema,
)


class SentenceSelectorRequest:
    def __init__(self, schema: dict, sources: list[dict]):
        self.scope = secrets.token_hex(16)
        self.binding = citation_catalog_binding(sources)
        self.catalog = citation_evidence(sources, use_short_choices=True)
        self.schema = deepcopy(schema)
        self.schema["properties"]["evidence_scope"] = {"type": "string", "enum": [self.scope]}
        self.schema["required"] = list(dict.fromkeys([*self.schema.get("required", []), "evidence_scope"]))
        frame = self.schema["properties"]["frames"]["items"]
        frame["properties"]["citation_support"] = sentence_repair_schema(use_short_choices=True)
        frame["properties"]["citation_support"]["maxItems"] = 2
        proof = frame["properties"]["citation_support"]["items"]
        proof["properties"]["sentence"]["maximum"] = 2
        proof["properties"]["sentence_text"]["maxLength"] = 160
        frame["properties"].pop("narration", None)
        frame["required"] = list(dict.fromkeys([
            *[key for key in frame.get("required", []) if key != "narration"], "citation_support"]))

    def resolve(self, response: dict, sources: list[dict]) -> dict:
        if (not isinstance(response, dict) or response.get("evidence_scope") != self.scope
                or citation_catalog_binding(sources) != self.binding):
            raise ValueError("stale_sentence_selector_request")
        result = deepcopy(response)
        if not isinstance(result.get("frames"), list) or not 1 <= len(result["frames"]) <= 12:
            raise ValueError("invalid_sentence_selector_frames")
        for frame in result["frames"]:
            if not isinstance(frame, dict):
                raise ValueError("invalid_sentence_selector_frame")
            proofs = frame.get("citation_support")
            if (not isinstance(proofs, list) or not 1 <= len(proofs) <= 2
                    or any(not isinstance(proof, dict) or set(proof) != {
                        "sentence", "sentence_text", "tag", "choice"} for proof in proofs)):
                raise ValueError("invalid_sentence_selector_proofs")
            if any(not isinstance(proof["sentence_text"], str) or len(proof["sentence_text"].strip()) > 160
                   for proof in proofs):
                raise ValueError("sentence_selector_claim_too_long")
            resolved = resolve_quote_choices(proofs, sources, expected_binding=self.binding)
            frame["narration"] = compose_supported_sentences(resolved)
            frame["citation_support"] = resolved
        result.pop("evidence_scope", None)
        return result
