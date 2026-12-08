"""Bounded real-model development diagnostic in a disposable database.

Business materials/credentials are read-only; the production graph and module
dispatcher run against a fresh isolated index. This is NOT independent acceptance.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import json
import logging
import os
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config import get_settings
from scripts.acceptance_candidate_material_rag import load_candidate
from scripts.acceptance_material_rag import ReservedBudget, verify_material_source_digest
from services.teaching_evidence import digest


async def run(args) -> None:
    importlib.import_module("generators.frames_generator")
    importlib.import_module("generators.video_generator")
    from agents import llm_client
    from agents.graph import get_graph
    from db.database import async_session_factory
    from db.models import Material, Project, User
    from services.artifact_store import get_artifact_store
    from services.knowledge_library import index_source
    from services.provider_credentials import credential_scope, resolve_user_credentials
    from services.teacher_library import attach_material_to_project
    from services.unstructured_material import chunks_from_document

    settings = get_settings()
    settings.teaching_evidence_enabled = True
    output = args.output_dir.resolve()
    if output.exists():
        raise ValueError("New output directory required; never replay paid diagnostics")
    # No credentials or documents are printed. The original source is verified
    # against the trusted frozen development manifest and the user's local file.
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    async with async_session_factory() as session:
        material = await session.get(Material, uuid.UUID(args.material_id))
        if not material or not material.owner_id or not material.is_library:
            raise ValueError("Owned development library material required")
        source_sha = manifest["_meta"]["source_sha256"][material.original_filename]
        document, receipt = load_candidate(args.document, args.receipt, material.original_filename,
                                           source_sha, settings.material_index_result_max_bytes)
        await verify_material_source_digest(material.storage_key, source_sha, get_artifact_store())
        generation, embedding = await resolve_user_credentials(session, material.owner_id)
        if (generation.provider != "deepseek" or generation.model not in {"deepseek-v4-flash", "deepseek-flash"}
                or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"
                or not embedding or embedding.model != "text-embedding-v4"
                or embedding.endpoint.rstrip("/") != "https://dashscope.aliyuncs.com/compatible-mode/v1"):
            raise ValueError("Provider/model not covered by reviewed rates")
        owner, material_id, filename = material.owner_id, material.id, material.original_filename
    root = Path(__file__).resolve().parents[2]
    database = "teaching_diag_" + uuid.uuid4().hex[:16]
    url = make_url(settings.database_url).set(database=database).render_as_string(hide_password=False)
    output.mkdir(parents=True)
    budget = ReservedBudget(output / "cost-ledger.json", args.budget_cny)
    budget.save()
    from evals.cny_budget import DEFAULT_AUTHORIZATION_LEDGER, CNYAuthorization

    authorization = CNYAuthorization(DEFAULT_AUTHORIZATION_LEDGER)

    async def budget_call(operation, call, kwargs):
        async def reserved_call(**bounded):
            authorization.reserve("embedding" if operation == "embedding" else "development",
                                  budget.requests[-1]["upper_cny"], uuid.uuid4().hex)
            return await call(**bounded)

        return await budget.call(operation, reserved_call, kwargs)
    report = {"schema_version": "teaching-rag-diagnostic-v1", "independent_acceptance": False,
              "source_sha256": source_sha, "business_index_modified": False,
              "database": database, "database_cleaned": False, "pricing_checked": args.pricing_checked,
              "requested_model": generation.model, "semantic_accuracy_measured": False,
              "provider_invoice_checked": False, "limit_cny": args.budget_cny}
    implementation_files = ["agents/nodes.py", "services/teaching_evidence.py", "services/retrieval.py",
                            "services/knowledge_library.py", "services/module_dispatcher.py",
                            "generators/frames_generator.py", "generators/video_generator.py"]
    report["implementation_sha256"] = {name: hashlib.sha256((root / "agent" / name).read_bytes()).hexdigest()
                                        for name in implementation_files}
    report["base_revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    report_path = output / "report.json"
    raw_chat, raw_embedding = llm_client._get_llm_client, llm_client._get_embedding_client

    def chat_factory(kind="primary"):
        if kind != "primary":
            raise ValueError("No unpriced fallback model")
        client = raw_chat(kind).with_options(max_retries=0)

        async def create(**kwargs):
            if kwargs.get("model") != generation.model:
                raise ValueError("Unexpected model")
            response = await budget_call("generation", client.chat.completions.create, kwargs)
            report["served_model"] = getattr(response, "model", None)
            capture = response.model_dump(mode="json")
            encoded = json.dumps(capture, ensure_ascii=False)
            if len(encoded.encode()) <= 256_000:
                (output / f"response-{len(budget.requests):04d}.json").write_text(encoded, encoding="utf-8")
            return response

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    def embedding_factory():
        client = raw_embedding().with_options(max_retries=0)

        async def create(**kwargs):
            if kwargs.get("model") != embedding.model:
                raise ValueError("Unexpected embedding model")
            return await budget_call("embedding", client.embeddings.create, kwargs)

        return SimpleNamespace(embeddings=SimpleNamespace(create=create))

    def psql(statement):
        subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "agent",
                        "-d", "eduflow", "-v", "ON_ERROR_STOP=1", "-c", statement],
                       cwd=root, check=True, stdout=subprocess.DEVNULL)

    engine = None
    created = False
    try:
        psql(f"CREATE DATABASE {database}")
        created = True
        with (output / "migration.log").open("x", encoding="utf-8") as log:
            subprocess.run([str(Path(os.sys.executable)), "-m", "alembic", "upgrade", "head"],
                           cwd=root / "agent", env={**os.environ, "DATABASE_URL": url},
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        pid = uuid.uuid4()
        with (patch("db.database.async_session_factory", sessions), credential_scope(generation, embedding),
              patch("agents.llm_client._get_llm_client", chat_factory),
              patch("agents.llm_client._get_embedding_client", embedding_factory)):
            async with sessions() as session:
                session.add(User(id=owner, email=f"{owner}@diagnostic.invalid", nickname="隔离验证",
                                 password_hash="disabled", is_active=False, role="student"))
                await session.flush()
                session.add(Material(id=material_id, owner_id=owner, original_filename=filename,
                                     stored_filename="diagnostic.pdf", storage_key="diagnostic-only",
                                     media_type="application/pdf", size_bytes=1, is_library=True, status="parsed"))
                session.add(Project(id=pid, title="教学RAG开发诊断", owner_id=str(owner)))
                await session.flush()
                await index_source(session, source_key=f"teacher-{material_id}", scope="teacher", title=filename,
                                   version=f"diag-{receipt['extraction_sha256'][:32]}",
                                   chunks=chunks_from_document(document)["chunks"], owner_id=owner, material_id=material_id,
                                   allow_embedding=True, publish=True, review_status="approved",
                                   metadata={"development_diagnostic": True, "source_sha256": source_sha})
                await attach_material_to_project(session, project_id=pid, material_id=material_id, owner_id=owner)
                await session.commit()
            state = await get_graph().ainvoke({
                "workflow_entry": "planner", "project_id": str(pid), "actor_id": str(owner),
                "user_input": args.question, "approval_mode": False, "enable_retrieval": True,
                "selected_modules": ["frames", "video"] if args.entry == "modules" else [],
                "constraints": {"knowledge_scope": "selected_materials", "eval_output_profile": "compact",
                                "eval_max_frames": 4, "min_frames": 3, "max_frames": 4,
                                "eval_deterministic": True},
                "coder_batch_mode": True, "reflection_count": 0, "replan_count": 0, "revision_history": [],
            }, {"configurable": {"thread_id": f"diagnostic:{uuid.uuid4().hex}"}})
            artifact = state.get("dsl", {})
            from agents.nodes import _apply_material_citation_gate

            artifact = _apply_material_citation_gate(artifact, state, render=True)
            payload = {"artifact": artifact, "retrieval": state.get("retrieval", {}),
                       "teaching_evidence_pack": state.get("teaching_evidence_pack"),
                       "raw_coder_output": state.get("raw_coder_output", {}), "module_errors": state.get("module_errors"),
                       "module_outputs": state.get("module_outputs", {}),
                       "source_sha256": source_sha, "semantic_accuracy_measured": False}
            with (output / "artifact.json").open("x", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
            report.update({"artifact_sha256": digest(artifact), "citation_audit": artifact.get("citation_audit"),
                           "frame_count": len(artifact.get("frames", [])), "module_errors": state.get("module_errors"),
                           "fact_count": len((artifact.get("teaching_evidence_pack") or {}).get("facts", []))})
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        raise
    finally:
        if engine:
            await engine.dispose()
        if created:
            psql(f"DROP DATABASE {database}")
            report["database_cleaned"] = True
        report["reserved_upper_cny"] = budget.reserved
        report["authorization"] = authorization.snapshot()
        report["estimated_cny"] = sum(row.get("estimated_cny", 0) for row in budget.requests)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--material-id", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--document", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--entry", choices=["workflow", "modules"], default="workflow")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget-cny", type=float, required=True)
    parser.add_argument("--pricing-checked", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute or not 0 < args.budget_cny <= 5 or args.pricing_checked != datetime.now(UTC).date().isoformat():
        parser.error("Explicit execution, current verified pricing and per-run budget in (0,5] required")
    logging.disable(logging.CRITICAL)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
