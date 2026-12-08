"""Authorized bounded replay of a saved rejected draft; NOT end-to-end acceptance."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.acceptance_candidate_material_rag import load_candidate
from scripts.acceptance_material_rag import ReservedBudget, verify_material_source_digest


def bind_replay(report: dict, case_name: str, cases: list, chunks: list, source_key: str,
                extraction_sha: str) -> dict:
    rows = [case for case in report.get("cases", []) if case.get("name") == case_name]
    gold = [case for case in cases if case.get("name") == case_name]
    if len(rows) != 1 or len(gold) != 1 or rows[0].get("question") != gold[0].get("question"):
        raise ValueError("Replay is not the selected frozen question")
    sources = rows[0].get("retrieved") or []
    allowed = {(chunk["locator"], chunk["content"]) for chunk in chunks}
    if not 1 <= len(sources) <= 12 or any(
            source.get("scope") != "teacher" or source.get("source_key") != source_key
            or source.get("version") != f"candidate-{extraction_sha[:32]}"
            or not source.get("chunk_id")
            or (source.get("locator"), source.get("content")) not in allowed for source in sources):
        raise ValueError("Replay evidence differs from source-bound candidate chunks")
    return rows[0]


def require_replay_authorization(args) -> None:
    """Fail before DB/credentials/output access; flags never grant human consent."""
    if not getattr(args, "execute", False) or not 0 < args.budget_cny <= 1:
        raise ValueError("Explicit --execute and budget in (0,1] required")
    if args.pricing_checked != datetime.now(UTC).date().isoformat():
        raise ValueError("Recheck provider pricing for the current UTC date before any paid call")


def replay_state(row: dict) -> dict:
    # Keep the actual frozen request in the production repair prompt. Evidence
    # binding is performed by bind_replay first; never substitute a new question.
    return {"user_input": row["question"],
            "constraints": {"knowledge_scope": "selected_materials"},
            "retrieval": {"sources": row["retrieved"]}}


def response_evidence(kwargs: dict, response) -> dict:
    """Bounded local evidence, not a provider-object/credential dump.

    Save the user repair catalog (including ephemeral selector scope) and
    visible answer only. Hidden reasoning, headers, tools and credentials are
    deliberately excluded. These strings remain untrusted course/model data.
    """
    def text_record(value, limit):
        if not isinstance(value, str):
            return {"available": False}
        return {"available": True, "text": value[:limit], "truncated": len(value) > limit,
                "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(), "chars": len(value)}

    users = [message.get("content") for message in kwargs.get("messages", [])
             if isinstance(message, dict) and message.get("role") == "user"]
    choices = getattr(response, "choices", None) or []
    answer = getattr(getattr(choices[0], "message", None), "content", None) if choices else None
    return {"untrusted_local_evidence": True,
            "user_messages": [text_record(value, 100_000) for value in users[:2]],
            "user_message_count": len(users), "visible_response": text_record(answer, 20_000)}


async def run(args):
    require_replay_authorization(args)
    from agents import llm_client
    from agents.nodes import _repair_material_citations_once
    from config import get_settings
    from db.database import async_session_factory
    from db.models import Material
    from services.artifact_store import get_artifact_store
    from services.material_citations import SUPPORT_POLICY, check_material_citations
    from services.provider_credentials import credential_scope, resolve_user_credentials
    from services.teacher_library import teacher_source_key
    from services.unstructured_material import chunks_from_document

    output = Path(args.output_dir)
    if output.exists():
        raise ValueError("New output directory required")
    report_payload = args.report.read_bytes()
    report = json.loads(report_payload)
    manifest = json.loads(args.cases_file.read_text(encoding="utf-8"))
    async with async_session_factory() as session:
        material = await session.get(Material, uuid.UUID(args.material_id))
        if not material or not material.owner_id or not material.is_library:
            raise ValueError("Existing owned library material required")
        filename = material.original_filename
        expected = manifest["_meta"]["source_sha256"][filename]
        document, receipt = load_candidate(args.document, args.receipt, filename, expected,
                                           get_settings().material_index_result_max_bytes,
                                           candidate_exchange_sha256=args.candidate_exchange_sha256)
        row = bind_replay(report, args.case_name, manifest[filename], chunks_from_document(document)["chunks"],
                          teacher_source_key(material.id), receipt["extraction_sha256"])
        await verify_material_source_digest(material.storage_key, expected, get_artifact_store())
        generation, embedding = await resolve_user_credentials(session, material.owner_id)
        if (generation.provider != "deepseek" or generation.model not in {"deepseek-v4-flash", "deepseek-flash"}
                or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"):
            raise ValueError("Generation model/endpoint outside reviewed prices")
    draft_payload = args.drafts.read_bytes()
    drafts = json.loads(draft_payload)
    frames = drafts[0]["frames"]
    if not frames or len(frames) > 12 or len({f.get("frame_id") for f in frames}) != len(frames):
        raise ValueError("Invalid saved frame set")
    dsl = {"frames": frames, "assets": [], "citation_policy_version": SUPPORT_POLICY}
    state = replay_state(row)
    _, before = check_material_citations(dsl, row["retrieved"], require_support=True)
    if not before:
        raise ValueError("Saved draft does not require a repair")
    output.mkdir(parents=True)
    budget = ReservedBudget(output / "cost-ledger.json", args.budget_cny)
    raw_client = llm_client._get_llm_client
    response_records = []
    response_path = output / "model-response-evidence.json"

    def client_factory(kind="primary"):
        if kind != "primary":
            raise ValueError("No unpriced backup in replay")
        client = raw_client(kind)

        async def create(**kwargs):
            if kwargs.get("model") != generation.model:
                raise ValueError("Unpriced replay model")
            response = await budget.call("generation", client.chat.completions.create, kwargs)
            response_records.append(response_evidence(kwargs, response))
            # Persist before structured parsing/repair validation can reject
            # the model response. Do not write its contents to stdout.
            response_path.write_text(json.dumps(response_records, ensure_ascii=False, indent=2), encoding="utf-8")
            return response

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    result = {"replay_only": True, "fresh_independent_holdout": False,
              "end_to_end_acceptance": False, "source_sha256": expected,
              "extraction_sha256": receipt["extraction_sha256"],
              "candidate_profile": receipt.get("candidate_profile"),
              "candidate_exchange_sha256": args.candidate_exchange_sha256,
              "source_report_sha256": hashlib.sha256(report_payload).hexdigest(), "issues_before": before,
              "source_draft_sha256": hashlib.sha256(draft_payload).hexdigest(),
              "pricing_checked": args.pricing_checked, "errors": []}
    try:
        with credential_scope(generation, embedding), patch("agents.llm_client._get_llm_client", client_factory):
            repaired = await _repair_material_citations_once(dsl, state)
        checked, issues = check_material_citations(repaired, row["retrieved"], require_support=True, render=True)
        result["issues_after"] = issues
        result["repair_audit"] = repaired.get("citation_repair_audit")
        (output / "repaired-artifact.json").write_text(json.dumps(checked, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        result["errors"].append(type(exc).__name__)
    finally:
        result["model_response_evidence"] = {
            "path": response_path.name if response_path.exists() else None,
            "sha256": hashlib.sha256(response_path.read_bytes()).hexdigest() if response_path.exists() else None,
            "captured_responses": len(response_records),
            "scope": "bounded user catalog and visible response; untrusted local data, no hidden reasoning",
        }
        result["budget"] = {"reserved_upper_cny": budget.reserved,
            "estimated_cny": sum(r.get("estimated_cny", 0) for r in budget.requests),
            "limit_cny": budget.limit, "provider_invoice_checked": False}
        (output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("document", "receipt", "report", "drafts", "cases-file"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("material-id", "case-name", "output-dir", "pricing-checked"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--budget-cny", type=float, required=True)
    parser.add_argument("--candidate-exchange-sha256",
                        help="Trusted digest required for candidate-profile envelopes")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        require_replay_authorization(args)
    except ValueError as exc:
        parser.error(str(exc))
    logging.disable(logging.CRITICAL)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
