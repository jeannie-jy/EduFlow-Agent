"""Request-bound literal range selectors for V3 fact generation."""

from __future__ import annotations

import re
import uuid
from copy import deepcopy

from services.material_citations import citation_catalog_binding, quote_choices


def choices(source: dict) -> list[dict]:
    options = quote_choices(source)
    text = source.get("content", "")
    if (not options and isinstance(text, str) and 0 < len(text) < 8 and source.get("chunk_id")
            and source.get("content_kind") in {"paragraph", "code", "formula", "table", "caption"}):
        options = [{"quote": text, "start": 0, "end": len(text)}]
    return [{"choice": index, "quote": option["quote"], "start": option["start"], "end": option["end"]}
            for index, option in enumerate(options, 1)]


class FactSelectorRequest:
    def __init__(self, schema: dict, sources: list[dict]):
        self.scope = uuid.uuid4().hex
        self.binding = citation_catalog_binding(sources)
        self.schema = deepcopy(schema)
        self.schema["properties"]["evidence_scope"] = {"type": "string", "enum": [self.scope]}
        if "evidence_scope" not in self.schema["required"]:
            self.schema["required"].append("evidence_scope")
        refs = self.schema["properties"]["teaching_facts"]["items"]["properties"]["evidence_refs"]["items"]
        refs["properties"] = {"tag": {"type": "string", "pattern": "^E[1-9][0-9]*$"},
                              "choice": {"type": "integer", "minimum": 1}}
        refs["required"] = ["tag", "choice"]
        self.catalog = [{"tag": f"E{i}", "locator": source.get("locator"), "title": source.get("title"),
                         "quote_choices": choices(source)} for i, source in enumerate(sources, 1)]

    def resolve(self, response: dict, sources: list[dict]) -> dict:
        if (response.get("evidence_scope") != self.scope
                or citation_catalog_binding(sources) != self.binding):
            raise ValueError("stale_fact_selector_request")
        result = deepcopy(response)
        facts = result.get("teaching_facts")
        if not isinstance(facts, list) or len(facts) > 24:
            raise ValueError("invalid_selector_fact_list")
        for fact in facts:
            if not isinstance(fact, dict):
                continue  # build_pack reports the original invalid fact.
            resolved = []
            refs = fact.get("evidence_refs")
            try:
                if not isinstance(refs, list) or not 1 <= len(refs) <= 4:
                    raise ValueError("invalid_selector_refs")
                for ref in refs:
                    if (not isinstance(ref, dict) or set(ref) != {"tag", "choice"}
                            or not re.fullmatch(r"E[1-9][0-9]*", str(ref.get("tag", "")))
                            or type(ref.get("choice")) is not int):
                        raise ValueError("invalid_fact_selector")
                    number, choice = int(ref["tag"][1:]), ref["choice"]
                    options = choices(sources[number - 1]) if 1 <= number <= len(sources) else []
                    if not 1 <= choice <= len(options):
                        raise ValueError("unknown_fact_selector")
                    option = options[choice - 1]
                    resolved.append({"tag": ref["tag"], "quote": option["quote"],
                                     "quote_start": option["start"], "quote_end": option["end"]})
                fact["evidence_refs"] = resolved
            except ValueError as error:
                fact["selector_error"] = str(error)
                fact["evidence_refs"] = []  # Only this fact fails; required targets remain missing.
        return result
