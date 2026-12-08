"""Validate frozen acceptance inputs before credentials, DB writes or paid calls."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from evals.runners.teaching_rag_v2 import preflight
from services.teaching_evidence import digest
from services.unstructured_material import validate_document


def shared_workspace(checkout: Path) -> Path:
    """Worktrees share the original authorization and local private settings."""
    common = Path(subprocess.check_output(["git", "rev-parse", "--git-common-dir"], cwd=checkout, text=True).strip())
    return (common if common.is_absolute() else checkout / common).resolve().parent


def resolve_authorization_ledger(workspace: Path, override: Path | None) -> Path:
    """Select an existing approved ledger; never create one or combine balances."""
    if override is None:
        return workspace / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"
    path = override.resolve()
    if not path.is_relative_to((workspace / "tmp").resolve()) or not path.is_file():
        raise ValueError("existing_authorization_ledger_inside_workspace_tmp_required")
    return path


def pin_served_model(report: dict, model: str | None) -> None:
    from services.model_budget import ModelBudgetExceeded

    models = report.setdefault("served_models", [])
    if not isinstance(model, str) or not model or (models and model not in models):
        report["model_identity_failed"] = True
        raise ModelBudgetExceeded("Formal run model identity changed or was absent; stop further requests")
    if model not in models:
        models.append(model)


def local_file(root: Path, value: str) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError("relative_bundle_path_required")
    path = (root.resolve() / value).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("bundle_path_missing_or_outside_root")
    return path


def load_bundle(manifest: dict, source_dir: Path) -> tuple[dict, dict]:
    """Raw file, full parsed artifact and canonical evidence must agree exactly."""
    documents, parsed = {}, {}
    for source in manifest.get("sources", []):
        sid = source["source_id"]
        if sid in documents:
            raise ValueError("duplicate_bundle_source")
        raw = local_file(source_dir, source["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != source["sha256"]:
            raise ValueError("changed_raw_source")
        extraction = validate_document(json.loads(local_file(source_dir, source["parsed_path"]).read_text(encoding="utf-8")))
        if extraction.get("source_sha256") != source["sha256"]:
            raise ValueError("extraction_raw_source_mismatch")
        canonical = json.loads(local_file(source_dir, source["canonical_path"]).read_text(encoding="utf-8"))
        rebuilt = {"parser_version": extraction["parser_version"],
                   "sections": {section["locator"]: section["content"] for section in extraction["sections"]}}
        if len(rebuilt["sections"]) != len(extraction["sections"]) or canonical != rebuilt or digest(canonical) != source["document_sha256"]:
            raise ValueError("canonical_extraction_mismatch")
        if digest(extraction) != source.get("parsed_document_sha256"):
            raise ValueError("parsed_artifact_not_frozen")
        documents[sid], parsed[sid] = canonical, extraction
    return documents, parsed


def model_configuration(generation, embedding) -> dict:
    """Secret-free provider identity shared by baseline and candidate."""
    def entry(credential):
        return {"provider": credential.provider, "model": credential.model,
                "endpoint": credential.endpoint.rstrip("/")}
    return {"generation": entry(generation), "embedding": entry(embedding)}


def case_sources(case: dict) -> list[str]:
    ids = case.get("source_ids")
    if not isinstance(ids, list) or not ids or any(not isinstance(sid, str) for sid in ids) or len(ids) != len(set(ids)):
        raise ValueError("explicit_case_source_ids_required")
    return list(ids)


def case_constraints(case: dict) -> dict:
    # Gold facts, evidence ranges and review labels never enter model context.
    constraints = case.get("constraints", {})
    allowed = {"difficulty", "bubble_early_stop", "min_frames", "max_frames", "authoritative_user_definition"}
    if not isinstance(constraints, dict) or set(constraints) - allowed:
        raise ValueError("unreviewed_case_constraint")
    return {**constraints, "knowledge_scope": "selected_materials", "allow_web_search": False,
            "allow_material_model_processing": True}


def bundle_preflight(manifest: dict, source_dir: Path, *, stage: str, revision: str, envelope: dict | None = None,
                     budget_policy: str = "full-envelope") -> dict:
    documents, parsed = load_bundle(manifest, source_dir)
    result = preflight(manifest, documents)
    issues = list(result["issues"])
    if stage not in {"baseline", "candidate"} or revision != manifest.get(f"{stage}_revision"):
        issues.append("execution_revision_not_frozen")
    profile = manifest.get("evaluation_profile")
    if manifest.get("module_acceptance_protocol") == "evidence-module-v1":
        from evals.production_workflow import frozen_workflow_limits

        if stage != "candidate":
            issues.append("module_acceptance_candidate_only")
        try:
            frozen_workflow_limits(profile)
        except ValueError:
            issues.append("frozen_workflow_limits_required")
        profile = {k: v for k, v in profile.items() if k != "workflow_budget"} if isinstance(profile, dict) else None
    if profile != {"modules": ["frames"], "generation": "production_defaults", "network": False}:
        issues.append("explicit_production_frames_profile_required")
    for case in manifest.get("cases", []):
        try:
            case_sources(case)
            case_constraints(case)
        except ValueError as error:
            issues.append(str(error))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(case.get("case_id", ""))):
            issues.append("unsafe_case_artifact_name")
    if budget_policy not in {"full-envelope", "hard-cap-trial"}:
        issues.append("unknown_budget_policy")
    if envelope is None and budget_policy == "hard-cap-trial":
        cost = None
    elif envelope is None:
        issues.append("complete_cost_envelope_required")
        cost = None
    else:
        from scripts.rag_next_stage_preflight import envelope_cost

        cost = envelope_cost(envelope)
        if (envelope.get("manifest_sha256") != digest(manifest) or envelope.get("stage") != stage
                or envelope.get("revision") != revision or not cost["complete_envelope_declared"]
                or envelope.get("case_ids") != [case["case_id"] for case in manifest["cases"]]):
            issues.append("cost_envelope_not_bound_to_complete_run")
    return {**result, "passed": not issues, "issues": sorted(set(issues)), "cost_envelope": cost,
            "budget_policy": budget_policy, "partial_run_is_not_acceptance": True,
            "canonical_documents": len(documents), "parsed_documents": len(parsed),
            "provider_calls": 0, "budget_authorized": False}
