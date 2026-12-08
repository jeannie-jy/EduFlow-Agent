"""Frozen public-source module benchmark. No business writes or automatic acceptance."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import importlib.util
import json
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


async def run(args):
    root = Path(__file__).resolve().parents[2]
    implementation = args.implementation.resolve() if args.implementation else root
    sys.path.insert(0, str(implementation / "agent"))
    import config

    settings = config.Settings(_env_file=str(getattr(args, "environment_file", root / ".env")))
    if model_dir := getattr(args, "reranker_model_dir", None):
        settings.reranker_model_dir = model_dir
        settings.reranker_device = args.reranker_device
    unified = implementation == root
    independent = getattr(args, "independent_v2", False)
    production_retest = getattr(args, "production_retest", False)
    independent_diagnostic = getattr(args, "mode", None) == "independent_diagnostic"
    if independent:
        from evals.acceptance_bundle import load_bundle

        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        canonical_documents, frozen_parsed = load_bundle(manifest, args.source_dir)
        settings.web_search_enabled = False
        settings.teaching_evidence_enabled = args.stage == "candidate"
    if args.agentic_v3:
        if implementation != root or (args.stage != "development" and not independent):
            raise ValueError("Agentic V3 is currently a development diagnostic only")
        settings.structured_material_enabled = True
        settings.teaching_evidence_enabled = True
    if hasattr(settings, "teaching_evidence_enabled") and args.stage == "candidate":
        settings.teaching_evidence_enabled = True
    from scripts.benchmark_settings import install_benchmark_settings

    settings = install_benchmark_settings(settings)
    from sqlalchemy import select
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from agents import llm_client
    from agents.graph import get_graph
    from db.database import async_session_factory
    from db.models import Material, Project, User
    from scripts.acceptance_material_rag import ReservedBudget
    from services.knowledge_library import index_source
    from services.provider_credentials import credential_scope, resolve_user_credentials
    from services.teacher_library import attach_material_to_project
    from services.unstructured_material import (
        chunks_from_document,
        preview_from_document,
        validate_document,
    )

    importlib.import_module("generators.frames_generator")
    importlib.import_module("generators.video_generator")
    spec = importlib.util.spec_from_file_location("new_authorization", root / "agent/evals/cny_budget.py")
    authorization_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(authorization_module)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if (manifest.get("module_acceptance_protocol") == "evidence-module-v1"
            or "workflow_budget" in (manifest.get("evaluation_profile") or {})):
        from evals.production_workflow import validate_frozen_limits

        validate_frozen_limits(settings, manifest.get("evaluation_profile"))
    output = args.output_dir.resolve()
    if output.exists() or not output.is_relative_to(root):
        raise ValueError("New benchmark output directory required")
    async with async_session_factory() as session:
        original = (await session.execute(select(Material.id, Material.owner_id)
                    .where(Material.id == uuid.UUID(args.credential_material_id)))).first()
        if not original or not original.owner_id:
            raise ValueError("Owned credential reference required")
        owner = original.owner_id
        generation, embedding = await resolve_user_credentials(session, owner)
    if independent:
        from evals.acceptance_bundle import model_configuration

        if embedding is None or digest(model_configuration(generation, embedding)) != manifest["model_config_sha256"]:
            raise ValueError("Actual provider configuration differs from frozen manifest")
    if (generation.provider != "deepseek" or generation.model not in {"deepseek-v4-flash", "deepseek-flash"}
            or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"
            or not embedding or embedding.model != "text-embedding-v4"
            or embedding.endpoint.rstrip("/") != "https://dashscope.aliyuncs.com/compatible-mode/v1"):
        raise ValueError("Models outside reviewed rates")
    output.mkdir(parents=True)
    authorization_path = getattr(args, "authorization_ledger", authorization_module.DEFAULT_AUTHORIZATION_LEDGER)
    if independent and not authorization_path.is_file():
        raise ValueError("Existing authorization ledger required; never create a new evaluation authorization")
    authorization = authorization_module.CNYAuthorization(authorization_path)
    if args.agentic_v3 or independent:
        from evals.provider_budget import AuthorizedProviderBudget

        budget = AuthorizedProviderBudget(output / "cost-ledger.json", args.budget_cny,
            authorization=authorization, stage=args.stage, pricing_checked=args.pricing_checked,
            max_output_tokens=32768 if independent else 8192)
    else:
        budget = ReservedBudget(output / "cost-ledger.json", args.budget_cny)
    budget.save()
    report = {"schema_version": "public-teaching-run-v1", "manifest_sha256": digest(manifest),
              "implementation": str(implementation), "business_modified": False, "results": {},
              "semantic_review_complete": False, "quality_acceptance_passed": False}
    if runtime := getattr(args, "reranker_runtime", None):
        report["reranker_runtime"] = runtime
    report.update(agentic_v3=args.agentic_v3, independent_acceptance=independent and not production_retest,
                  development_retest=production_retest, retest_mode=getattr(args, "mode", None),
                  budget_policy=getattr(args, "budget_policy", "full-envelope"),
                  run_complete=False, expected_cases=len(manifest["cases"]), completed_cases=0,
                  processed_cases=0, failed_cases=0, all_cases_processed=False,
                  pricing_checked=args.pricing_checked,
                  base_revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=implementation, text=True).strip())
    report["runtime_flags"] = {name: getattr(settings, name) for name in (
        "web_search_enabled", "teaching_evidence_enabled")}
    files = ["agents/nodes.py", "services/knowledge_library.py", "services/retrieval.py", "services/module_dispatcher.py",
             "generators/frames_generator.py", "generators/video_generator.py"]
    if (implementation / "agent/services/teaching_evidence.py").exists():
        files.append("services/teaching_evidence.py")
    files.extend(file for file in ("agents/llm_client.py", "services/task_scope.py", "services/sentence_selectors.py",
                                  "services/material_citations.py", "services/project_persistence.py",
                                  "services/task_scope_review.py", "services/scope_planning.py",
                                  "services/question_outline.py",
                                  "services/fact_selectors.py",
                                  "services/source_claim_scope.py", "agents/graph.py", "agents/state.py",
                                  "schema/algorithm_trace.py", "tools/algorithm_simulator.py",
                                  "tools/algorithm_trace_compiler.py", "evals/case_execution.py")
                 if (implementation / "agent" / file).exists())
    if args.agentic_v3:
        files.extend(["services/query_plan.py", "services/agentic_retrieval.py", "services/local_reranker.py",
                      "services/web_retrieval.py", "services/web_body.py", "services/gap_retrieval.py",
                      "services/structured_material.py", "services/fact_revision.py", "services/evidence_review.py",
                      "services/visual_evidence.py",
                      "evals/cny_budget.py", "evals/provider_budget.py", "scripts/run_public_teaching_bench.py"])
    report["implementation_sha256"] = {file: hashlib.sha256((implementation / "agent" / file).read_bytes()).hexdigest() for file in files}
    report["evidence_orchestration"] = "unified" if unified else "external_checkout"
    if unified:
        for file in ("services/evidence_retrieval.py", "services/evidence_workflow.py", "services/tool_runtime.py"):
            report["implementation_sha256"][file] = hashlib.sha256((implementation / "agent" / file).read_bytes()).hexdigest()
    raw_chat, raw_embedding = llm_client._get_llm_client, llm_client._get_embedding_client

    async def paid(operation, call, kwargs):
        if hasattr(budget, "raise_if_stopped"):
            budget.raise_if_stopped()
        if getattr(budget, "stopped", False):
            from services.model_budget import ModelBudgetExceeded

            raise ModelBudgetExceeded("Paid run stopped; no further requests permitted")
        if independent and report.get("model_identity_failed"):
            from services.model_budget import ModelBudgetExceeded

            raise ModelBudgetExceeded("Formal model identity gate already failed")
        if operation == "generation":
            cap = 32768 if independent else (8192 if args.agentic_v3 else 3072)
            kwargs["max_tokens"] = min(kwargs.get("max_tokens", cap), cap)
        if args.agentic_v3 or independent:
            response = await budget.call(operation, call, kwargs)
            if operation == "generation":
                report["served_model"] = getattr(response, "model", None)
                if independent:
                    from evals.acceptance_bundle import pin_served_model

                    pin_served_model(report, report["served_model"])
                with (output / f"response-{len(budget.requests):04d}.json").open("x", encoding="utf-8") as handle:
                    json.dump(response.model_dump(mode="json"), handle, ensure_ascii=False, indent=2)
            return response

        async def reserved_call(**bounded):
            authorization.reserve("embedding" if operation == "embedding" else args.stage,
                                  budget.requests[-1]["upper_cny"], uuid.uuid4().hex)
            return await call(**bounded)

        return await budget.call(operation, reserved_call, kwargs)

    def chat_factory(kind="primary"):
        if kind != "primary":
            raise ValueError("Unpriced fallback refused")
        client = raw_chat(kind).with_options(max_retries=0)

        async def create(**kwargs):
            if kwargs["model"] != generation.model:
                raise ValueError("Unexpected generation model")
            return await paid("generation", client.chat.completions.create, kwargs)

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    def embedding_factory():
        client = raw_embedding().with_options(max_retries=0)

        async def create(**kwargs):
            if kwargs["model"] != embedding.model:
                raise ValueError("Unexpected embedding model")
            return await paid("embedding", client.embeddings.create, kwargs)

        return SimpleNamespace(embeddings=SimpleNamespace(create=create))

    database = "public_teaching_" + uuid.uuid4().hex[:16]
    if make_url(settings.database_url).host not in {"localhost", "127.0.0.1"}:
        raise ValueError("Disposable diagnostics require local PostgreSQL")
    url = make_url(settings.database_url).set(database=database).render_as_string(hide_password=False)

    def psql(sql):
        subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "agent", "-d", "eduflow",
                        "-v", "ON_ERROR_STOP=1", "-c", sql], cwd=getattr(args, "compose_workspace", root), check=True, stdout=subprocess.DEVNULL)

    engine, created = None, False
    try:
        psql(f"CREATE DATABASE {database}")
        created = True
        with (output / "migration.log").open("x", encoding="utf-8") as log:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=implementation / "agent",
                           env={**os.environ, "DATABASE_URL": url}, stdout=log, stderr=subprocess.STDOUT, check=True)
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        material_ids, documents, source_bindings = {}, {}, {}
        with (credential_scope(generation, embedding), patch("db.database.async_session_factory", sessions),
              patch("agents.llm_client._get_llm_client", chat_factory),
              patch("agents.llm_client._get_embedding_client", embedding_factory)):
            async with sessions() as session:
                session.add(User(id=owner, email=f"{owner}@isolated.invalid", nickname="公开资料隔离验收",
                                 password_hash="disabled", is_active=False, role="student"))
                await session.flush()
                for source in manifest["sources"]:
                    name = source["source_id"]
                    if independent:
                        path = args.source_dir / source["path"]
                        document = frozen_parsed[name]
                    else:
                        path = args.source_dir / source["filename"]
                        document_path = args.source_dir / f"{name}.document.json"
                        if (hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]
                                or hashlib.sha256(document_path.read_bytes()).hexdigest() != source["document_sha256"]):
                            raise ValueError("Frozen source or extraction changed")
                        document = validate_document(json.loads(document_path.read_text(encoding="utf-8")))
                    documents[name] = document
                    mid = uuid.uuid4()
                    material_ids[name] = mid
                    filename = source.get("filename", path.name)
                    session.add(Material(id=mid, owner_id=owner, original_filename=filename,
                                         stored_filename=filename, storage_key="isolated-only",
                                         media_type="text/plain", size_bytes=path.stat().st_size,
                                         is_library=True, status="parsed"))
                    await session.flush()
                    await index_source(session, source_key=f"teacher-{mid}", scope="teacher", title=filename,
                                       version=f"public-{source['sha256'][:24]}",
                                       chunks=chunks_from_document(document, source_filename=filename)["chunks"],
                                       owner_id=owner, material_id=mid, allow_embedding=True, publish=True, review_status="approved",
                                       metadata={"source_sha256": source["sha256"], "license": source.get("license", source.get("usage_basis"))})
                    source_bindings[name] = {"source_id": name, "source_key": f"teacher-{mid}",
                        "version": f"public-{source['sha256'][:24]}", "document_sha256": source["document_sha256"]}
                await session.commit()
            for case in manifest["cases"]:
                if independent:
                    from evals.acceptance_bundle import case_constraints, case_sources

                    selected_sources = case_sources(case)
                    constraints = case_constraints(case)
                else:
                    selected_sources = [case["source_id"]]
                    constraints = {**case.get("constraints", {}), "knowledge_scope": "selected_materials", "eval_output_profile": "compact",
                                   "eval_max_frames": 3, "min_frames": 2, "max_frames": 3, "eval_deterministic": True}
                pid = uuid.uuid4()
                async with sessions() as session:
                    session.add(Project(id=pid, title=case["case_id"], owner_id=str(owner)))
                    await session.flush()
                    for sid in selected_sources:
                        await attach_material_to_project(session, project_id=pid, material_id=material_ids[sid], owner_id=owner)
                    await session.commit()
                print(f"START {case['case_id']} reserved={budget.reserved:.3f}", flush=True)
                case_started = time.perf_counter()
                stop = False
                try:
                    # The user-written task is visible; gold answers remain outside the prompt.
                    from evals.production_workflow import invoke_with_production_budget

                    state, workflow_budget = await invoke_with_production_budget(get_graph(), {"workflow_entry": "planner" if args.agentic_v3 or independent or unified else "knowledge", "project_id": str(pid),
                        "actor_id": str(owner), "user_input": case["question"], "enable_retrieval": True,
                        "enable_tools": unified,
                        "selected_modules": ["frames"] if independent else ["frames", "video"], "approval_mode": False, "coder_batch_mode": True,
                        "materials": [{"content_text": preview_from_document(documents[sid])["raw_text"]} for sid in selected_sources]
                                      if args.agentic_v3 or independent else [],
                        "teaching_plan": {"objectives": [case["question"]], "outline": [
                            {"title": "解释", "key_points": [case["question"]], "estimated_frames": 3}],
                            "estimated_total_frames": 3},
                        "constraints": constraints},
                        {"configurable": {"thread_id": uuid.uuid4().hex}})
                    from agents.nodes import _apply_material_citation_gate

                    # A scope refusal has no generated artifact to citation-check.
                    # Preserve its plan/review trace rather than fabricating a
                    # no-evidence frame or aborting the remaining cases.
                    try:
                        artifact = ({} if state.get("planning_failure") else
                                    _apply_material_citation_gate(state.get("dsl", {}), state, render=True))
                    except Exception as gate_error:
                        from evals.failure_snapshot import write_citation_failure_snapshot

                        try:
                            write_citation_failure_snapshot(output, case["case_id"], state, gate_error)
                        except Exception:
                            logging.exception("Citation failure snapshot could not be saved")
                        raise
                    source = next(source for source in manifest["sources"] if source["source_id"] == selected_sources[0])
                    result = {"artifact": artifact, "retrieval": state.get("retrieval", {}), "workflow_budget": workflow_budget,
                              "tool_calls": state.get("tool_calls", []),
                              "duration_ms": round((time.perf_counter() - case_started) * 1000, 3),
                              "teaching_plan": state.get("teaching_plan"), "teaching_evidence_pack": state.get("teaching_evidence_pack"),
                              "raw_coder_output": state.get("raw_coder_output"),
                              "source_sha256": source["sha256"], "manifest_sha256": digest(manifest),
                              "module_errors": state.get("module_errors", {}),
                              "planning_failure": state.get("planning_failure"),
                              "workflow_status": state.get("status")}
                    if getattr(budget, "provider_stop", None) is not None:
                        report["provider_stopped"] = True
                        report["provider_failure"] = dict(budget.provider_stop)
                        stop = True
                    failure = state.get("planning_failure") or {}
                    if str(failure.get("code", "")).startswith("provider_"):
                        report["provider_stopped"] = True
                        report["provider_failure"] = failure
                        stop = True
                    if independent:
                        trace = result["retrieval"].get("trace", {})
                        if args.stage == "baseline" and isinstance(trace.get("ranked_chunks"), list):
                            from evals.graders.evidence_spans import PROTOCOL

                            trace["case_ranking_protocol"] = PROTOCOL
                            trace["case_ranked_chunks"] = trace["ranked_chunks"]
                        result.update(revision=report["base_revision"], model_config_sha256=manifest["model_config_sha256"],
                            stage=args.stage, served_models=list(report.get("served_models", [])),
                            source_bindings=[source_bindings[sid] for sid in selected_sources])
                    (output / f"{case['case_id']}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                    report["results"][case["case_id"]] = {"case_result_sha256": digest(result), "artifact_sha256": digest(artifact),
                        "citation_audit": artifact.get("citation_audit"), "module_errors": state.get("module_errors", {})}
                    from evals.case_execution import (
                        record_case_execution,
                        stop_for_initial_recall_failure,
                        stop_for_known_quality_failure,
                        successful_model_retrieval,
                    )

                    stop = record_case_execution(report, case["case_id"], state,
                                                 budget_stopped=workflow_budget["exceeded"] or getattr(budget, "budget_stopped",
                                                                        getattr(budget, "stopped", False))) or stop
                    quality_mode = ("diagnostic" if production_retest else "formal"
                                    if manifest.get("module_acceptance_protocol") == "evidence-module-v1" else None)
                    stop = stop_for_known_quality_failure(report, case, result, mode=quality_mode,
                        positive_total=sum(c["kind"] == "positive" for c in manifest["cases"])) or stop
                    if independent and (quality_mode == "formal" or independent_diagnostic) and not stop:
                        total_required = sum(len(c["required_facts"]) for c in manifest["cases"] if c["kind"] == "positive")
                        stop = stop_for_initial_recall_failure(report, case, result, canonical_documents,
                                                              total_required=total_required)
                    if independent_diagnostic and not stop and not any(
                            successful_model_retrieval(call) for call in result["tool_calls"]):
                        report.update(quality_stopped=True, quality_stop_reason="diagnostic_model_retrieval_missing",
                                      run_complete=False)
                        stop = True
                except Exception as exc:
                    report["results"][case["case_id"]] = {"error_type": type(exc).__name__}
                    raise
                finally:
                    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                if stop:
                    break
    finally:
        if engine:
            await engine.dispose()
        if created:
            psql(f"DROP DATABASE {database}")
        report.update({"database_cleaned": created, "reserved_upper_cny": budget.reserved,
                       "budget_stopped": bool(getattr(budget, "budget_stopped", getattr(budget, "stopped", False))
                                              or report.get("budget_stopped")),
                       "estimated_cny": sum(row.get("estimated_cny", 0) for row in budget.requests),
                       "authorization": authorization.snapshot()})
        ledger_path = output / "cost-ledger.json"
        report["cost_ledger_sha256"] = digest(json.loads(ledger_path.read_text(encoding="utf-8"))) if ledger_path.is_file() else None
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({key: report[key] for key in ("database_cleaned", "reserved_upper_cny", "estimated_cny", "authorization")}, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--credential-material-id", required=True)
    parser.add_argument("--implementation", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--stage", choices=["baseline", "candidate", "development"], required=True)
    parser.add_argument("--agentic-v3", action="store_true", help="Current-code development diagnostic, with actual Planner and local reranking")
    parser.add_argument("--budget-cny", type=float, required=True)
    parser.add_argument("--pricing-checked", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    from datetime import UTC, datetime

    if not args.execute or not 0 < args.budget_cny <= 15 or args.pricing_checked != datetime.now(UTC).date().isoformat():
        parser.error("Explicit execution, current price verification and stage limit <=15 CNY required")
    logging.disable(logging.CRITICAL)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
