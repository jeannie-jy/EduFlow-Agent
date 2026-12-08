"""Test a local parser candidate without replacing business material indexes.

Requires an empty migrated disposable PostgreSQL database, a source-bound
parser receipt, and explicit paid authorization. Uses the production index
and generation graph, NOT the durable parser/index worker. Never deploys.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from scripts.acceptance_material_rag import ReservedBudget, execute, verify_material_source_digest


def disposable_url(candidate: str, business: str, acknowledged: str | None) -> str:
    url = make_url(candidate)
    baseline = make_url(business)
    if (acknowledged != "1" or url.drivername != "postgresql+asyncpg"
            or not re.fullmatch(r"goal95_candidate_[a-z0-9_]+", url.database or "")
            or url.database == baseline.database):
        raise ValueError("Explicit disposable goal95_candidate_* database required")
    return url.database


def load_candidate(document_path: Path, receipt_path: Path, filename: str, expected: str,
                   max_bytes: int, *, candidate_exchange_sha256: str | None = None) -> tuple[dict, dict]:
    from services.unstructured_material import (
        PARSER_VERSION,
        chunks_from_document,
        validate_document,
    )

    if document_path.stat().st_size > max_bytes or receipt_path.stat().st_size > 100_000:
        raise ValueError("Candidate artifact exceeds limit")
    encoded = document_path.read_bytes()
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if candidate_exchange_sha256 is not None:
        from scripts.candidate_document_exchange import (
            PROFILE,
            decode_exchange,
            implementation_hashes,
        )
        from scripts.verify_candidate_document_pipeline import check_pipeline

        document = decode_exchange(encoded, expected_sha256=candidate_exchange_sha256,
                                   source_sha256=expected, implementation=implementation_hashes(),
                                   max_bytes=max_bytes)
        checks = check_pipeline(document)
        if (not isinstance(receipt, dict) or receipt.get("schema") != "candidate-pipeline-diagnostic-v1"
                or receipt.get("candidate_enabled") is not True
                or receipt.get("published_parser_changed") is not False
                or receipt.get("semantic_accuracy_measured") is not False
                or receipt.get("model_calls") != 0 or receipt.get("source_sha256") != expected
                or receipt.get("candidate_exchange_sha256") != candidate_exchange_sha256
                or receipt.get("implementation_sha256") != implementation_hashes()
                or any(receipt.get(field) != checks[field]
                       for field in ("extraction_sha256", "pages", "chunks", "total_chars"))):
            raise ValueError("Candidate diagnostic/profile/digest mismatch")
        if not 1 <= checks["chunks"] <= 128:
            raise ValueError("Candidate chunk count outside authorization")
        # The logical filename comes from the owned business material and its
        # frozen source SHA, not an uploaded diagnostic's suggested filename.
        return document, {**receipt, "filename": filename, "candidate_profile": PROFILE,
                          "chunk_count": checks["chunks"], "logical_filename_bound_by_source_sha": True}
    document = validate_document(json.loads(encoded))
    if (not re.fullmatch(r"[0-9a-f]{64}", expected or "")
            or receipt.get("filename") != filename or receipt.get("source_sha256") != expected
            or receipt.get("extraction_sha256") != hashlib.sha256(encoded).hexdigest()
            or document["parser_version"] != PARSER_VERSION
            or receipt.get("parser_version") != PARSER_VERSION
            or receipt.get("total_chars") != document["total_chars"]):
        raise ValueError("Candidate source/version/digest mismatch")
    if any(not section["locator"].startswith("page:") for section in document["sections"]):
        raise ValueError("This candidate harness requires locatable PDF pages")
    chunks = chunks_from_document(document)["chunks"]
    if not chunks or len(chunks) > 128 or receipt.get("chunk_count") != len(chunks):
        raise ValueError("Candidate chunk count outside authorization")
    return document, receipt


def require_execution_authorization(args) -> None:
    """CLI assertions do not replace the human's budget authorization."""
    if not getattr(args, "execute", False) or not 0 < args.budget_cny <= 5:
        raise ValueError("Explicit --execute and budget in (0,5] required")
    if args.pricing_checked != datetime.now(UTC).date().isoformat():
        raise ValueError("Recheck provider pricing for the current UTC date before any paid call")


async def run(args) -> None:
    require_execution_authorization(args)
    from agents import llm_client
    from config import get_settings
    from db.database import async_session_factory as business_sessions
    from db.models import Material, User
    from services.artifact_store import get_artifact_store
    from services.knowledge_library import index_source
    from services.provider_credentials import credential_scope, resolve_user_credentials
    from services.unstructured_material import chunks_from_document

    settings = get_settings()
    candidate_url = os.environ.get("EDUFLOW_TEST_DATABASE_URL", "")
    database = disposable_url(candidate_url, settings.database_url,
                              os.environ.get("EDUFLOW_TEST_DB_DISPOSABLE"))
    output = Path(args.output_dir)
    authorized_limit = args.budget_cny
    if output.exists():
        raise ValueError("New output directory required; never replay a paid run")
    manifest = json.loads(args.cases_file.read_text(encoding="utf-8"))
    # All business access is read-only, before rebinding the graph's sessions.
    async with business_sessions() as session:
        original = await session.get(Material, uuid.UUID(args.material_id))
        if not original or not original.owner_id or not original.is_library:
            raise ValueError("Existing owned library material required")
        filename, owner_id = original.original_filename, original.owner_id
        expected = (manifest.get("_meta") or {}).get("source_sha256", {}).get(filename)
        cases = manifest.get(filename)
        if not isinstance(cases, list) or not 1 <= len(cases) <= 3:
            raise ValueError("Require 1–3 existing frozen cases for this PDF")
        selected_names = getattr(args, "case_name", None)
        names = [case.get("name") for case in cases]
        if (len(set(names)) != len(names) or any(not isinstance(name, str) or not name for name in names)
                or selected_names and (len(set(selected_names)) != len(selected_names)
                                       or not set(selected_names) <= set(names))):
            raise ValueError("Unknown/duplicate frozen case selection")
        document, receipt = load_candidate(args.document, args.receipt, filename, expected,
                                           settings.material_index_result_max_bytes,
                                           candidate_exchange_sha256=getattr(args, "candidate_exchange_sha256", None))
        await verify_material_source_digest(original.storage_key, expected, get_artifact_store())
        generation, embedding = await resolve_user_credentials(session, owner_id)
        if (generation.provider != "deepseek" or generation.model not in {"deepseek-v4-flash", "deepseek-flash"}
                or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"
                or not embedding or embedding.model != "text-embedding-v4"
                or embedding.endpoint.rstrip("/") != "https://dashscope.aliyuncs.com/compatible-mode/v1"):
            raise ValueError("Models/endpoints outside reviewed prices")

    engine = create_async_engine(candidate_url, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as session:
            if await session.scalar(text("SELECT current_database()")) != database:
                raise ValueError("Disposable database identity mismatch")
            for table in ("users", "projects", "materials", "knowledge_sources"):
                if await session.scalar(text(f"SELECT count(*) FROM {table}")):
                    raise ValueError("Disposable database must be initially empty")
        output.mkdir(parents=True)
        index_budget = ReservedBudget(output / "index-cost-ledger.json", args.budget_cny)
        raw_embedding = llm_client._get_embedding_client

        def embedding_factory():
            client = raw_embedding()

            async def create(**kwargs):
                if kwargs.get("model") != embedding.model:
                    raise ValueError("Embedding model outside reviewed prices")
                return await index_budget.call("embedding", client.embeddings.create, kwargs)

            return SimpleNamespace(embeddings=SimpleNamespace(create=create))

        key = f"candidate/{receipt['extraction_sha256']}.json"

        async def candidate_document(requested, digest, max_bytes):
            if requested != key or digest != receipt["extraction_sha256"]:
                raise ValueError("Unexpected extraction request")
            encoded = json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8")
            if len(encoded) > max_bytes:
                raise ValueError("Candidate document exceeds requested size limit")
            return document

        async def candidate_credentials(session, requested_owner):
            if requested_owner != owner_id:
                raise ValueError("Candidate credential owner mismatch")
            return generation, embedding

        with (patch("db.database.async_session_factory", sessions),
              credential_scope(generation, embedding),
              patch("agents.llm_client._get_embedding_client", embedding_factory)):
            async with sessions() as session:
                session.add(User(id=owner_id, email=f"{owner_id}@candidate.invalid", nickname="隔离评测",
                                 password_hash="disabled-candidate-login", is_active=False, role="student"))
                await session.flush()
                session.add(Material(id=original.id, owner_id=owner_id, original_filename=filename,
                    stored_filename="candidate.pdf", storage_key=original.storage_key,
                    media_type="application/pdf", size_bytes=original.size_bytes, status="parsed",
                    is_library=True, extraction_key=key, extraction_sha256=receipt["extraction_sha256"],
                    parser_version=document["parser_version"]))
                await session.flush()
                await index_source(session, source_key=f"teacher-{original.id}", scope="teacher",
                    title=filename, version=f"candidate-{receipt['extraction_sha256'][:32]}",
                    chunks=chunks_from_document(document)["chunks"], owner_id=owner_id,
                    material_id=original.id, source_type="teacher_material", allow_embedding=True,
                    publish=True, review_status="approved", metadata={"candidate_only": True,
                        "parser_version": document["parser_version"], "source_sha256": expected})
                # Record the experimental implementation separately from the
                # nested document's structure contract; never label it deployed.
                if receipt.get("candidate_profile"):
                    await session.execute(text("""
                        UPDATE knowledge_sources SET metadata = metadata || CAST(:profile AS jsonb)
                        WHERE source_key=:key AND owner_id=:owner
                    """), {"key": f"teacher-{original.id}", "owner": owner_id,
                           "profile": json.dumps({"candidate_profile": receipt["candidate_profile"],
                               "candidate_exchange_sha256": receipt["candidate_exchange_sha256"],
                               "implementation_sha256": receipt["implementation_sha256"]})})
                await session.commit()

        # execute() has its own per-request ledger; reserve the whole index
        # bound first so combined upper reservations cannot exceed this run cap.
        args.budget_cny -= index_budget.reserved
        with (patch("db.database.async_session_factory", sessions),
              patch("services.provider_credentials.resolve_user_credentials", candidate_credentials),
              patch("services.unstructured_material.load_document_artifact", candidate_document)):
            await execute(args)
    finally:
        await engine.dispose()
        if output.exists():
            ledgers = [json.loads(p.read_text(encoding="utf-8")) for p in
                       (output / "index-cost-ledger.json", output / "cost-ledger.json") if p.exists()]
            summary = {"candidate_only": True, "fresh_independent_holdout": False,
                "business_index_modified": False, "durable_worker_evaluated": False,
                "database_cleanup_required": True, "database": database,
                "authorized_run_limit_cny": authorized_limit,
                "source_sha256": expected, "extraction_sha256": receipt["extraction_sha256"],
                "candidate_profile": receipt.get("candidate_profile"),
                "candidate_exchange_sha256": receipt.get("candidate_exchange_sha256"),
                "implementation_sha256": receipt.get("implementation_sha256"),
                "reserved_upper_cny": sum(x["reserved_upper_cny"] for x in ledgers),
                "estimated_cny": sum(r.get("estimated_cny", 0) for x in ledgers for r in x["requests"]),
                "provider_invoice_checked": False}
            (output / "candidate-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--material-id", required=True)
    parser.add_argument("--document", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--candidate-exchange-sha256",
                        help="Trusted envelope SHA enables explicit experimental-profile loading")
    parser.add_argument("--cases-file", type=Path, required=True)
    parser.add_argument("--case-name", action="append", help="Optional subset, not a replacement gold set")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--budget-cny", type=float, required=True)
    parser.add_argument("--pricing-checked", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        require_execution_authorization(args)
    except ValueError as exc:
        parser.error(str(exc))
    logging.disable(logging.CRITICAL)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
