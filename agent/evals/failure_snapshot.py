"""Local diagnostic capture; never change citation decisions or retry a run."""

import json
import re
from pathlib import Path

from services.material_citations import citation_catalog_binding


def write_citation_failure_snapshot(directory: Path, case_id: str, state: dict, error: Exception) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", case_id):
        raise ValueError("unsafe_case_artifact_name")
    retrieval = state.get("retrieval") or {}
    graph = state.get("knowledge_graph") or {}
    dsl = state.get("dsl") or {}
    record = {"schema_version": "citation-gate-failure-snapshot-v1", "phase": "post_workflow_citation_gate",
        "case_id": case_id, "error_type": type(error).__name__,
        "error_code": "stale_evidence_catalog" if str(error) == "stale_evidence_catalog" else "citation_validation_error",
        "bindings": {"retrieval": citation_catalog_binding(retrieval.get("sources", [])),
                     "knowledge_graph": citation_catalog_binding(graph.get("sources", [])),
                     "dsl": citation_catalog_binding((dsl.get("knowledge_graph") or {}).get("sources", []))},
        "state": {key: state.get(key) for key in ("dsl", "knowledge_graph", "retrieval", "teaching_plan",
                                                "planning_failure", "module_errors", "status")}}
    path = directory / f"failure-{case_id}.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return path
