"""Read-only by default; bounded real Tavily source-chain smoke after approval.

This checks empty local retrieval -> public Search/Extract -> source screen ->
local reranker -> project-private snapshots. It does not generate a lesson,
consume held-out questions, or grant independent/enablement acceptance.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import subprocess
import uuid
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from evals.acceptance_bundle import shared_workspace
from evals.tavily_budget import CNY_PER_CREDIT, MAX_CREDITS, model_allowance
from scripts.rag_next_stage_preflight import audit_ledger
from services.query_plan import build_query_plan
from services.teaching_evidence import digest

TOPIC = "说明BFS队列的处理顺序"


def usage_upper(requests, web_requests):
    return (sum((Decimal(str(row.get("confirmed_upper_cny", row["upper_cny"])))
                 for row in requests), Decimal(0)) + CNY_PER_CREDIT * len(web_requests)
            ).quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)


def isolated_user(owner):
    from db.models import User

    return User(id=owner, email=f"{owner}@isolated.invalid", nickname="联网来源隔离验收",
                password_hash="!isolated-no-login", is_active=False)


async def read_credential_context(session, material_id):
    """Read only the reference owner; never flush credential last-used changes."""
    from sqlalchemy import select, text

    from db.models import Material, UserQuotaPolicy
    from services.provider_credentials import resolve_user_credentials
    from services.quota import resolve_user_llm_limits

    try:
        with session.no_autoflush:
            await session.execute(text("SET TRANSACTION READ ONLY"))
            owner = await session.scalar(select(Material.owner_id).where(Material.id == uuid.UUID(material_id)))
            if not owner:
                raise ValueError("owned_credential_reference_required")
            generation, embedding = await resolve_user_credentials(session, owner)
            policy = await session.get(UserQuotaPolicy, owner)
            if policy and policy.is_suspended:
                raise PermissionError("suspended_owner")
            limits = await resolve_user_llm_limits(session, owner)
            overrides = dict(policy.limits) if policy else None
            return owner, generation, embedding, limits, overrides
    finally:
        await session.rollback()


def smoke_plan():
    return build_query_plan([{"description": "BFS队列的处理顺序", "kind": "material",
        "requirements": ["BFS队列按什么顺序安排待处理顶点"], "premises": [],
        "queries": ["BFS queue order"]}], TOPIC)


def smoke_readiness(*, total, accounting, key_present, cache_present, clean):
    allowance = model_allowance(total)
    issues = []
    if not accounting.get("available"):
        issues.append("existing_authorization_ledger_required")
    if Decimal(str(accounting.get("remaining_cny", {}).get("development", 0))) < total:
        issues.append("development_stage_balance_insufficient")
    if not key_present:
        issues.append("tavily_credential_missing")
    if not cache_present:
        issues.append("local_reranker_cache_missing")
    if not clean:
        issues.append("clean_frozen_backend_required")
    return {"passed": not issues, "issues": issues, "model_and_embedding_limit_cny": str(allowance),
            "provider_calls": 0, "authorization_granted": False,
            "full_agentic_acceptance": False, "supplier_credentials_verified": False}


def proposal(root: Path, total: Decimal):
    from config import Settings
    from services.web_query_generation import QUERY_TOKEN_ENVELOPE, query_input

    workspace = shared_workspace(root)
    settings = Settings(_env_file=str(workspace / ".env"))
    ledger = workspace / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"
    accounting = audit_ledger(ledger)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=normal", "--", "agent"], cwd=root, text=True)
    cache = workspace / "agent/.cache/models/bge-reranker-v2-m3"
    suite = json.loads((root / "agent/evals/datasets/teaching_enablement_retest_20261028_deliveryfix/suite.json").read_text(encoding="utf-8"))
    plan = smoke_plan()
    _, query_input_sha = query_input(plan, ["g1"], ["g1.c1"])
    return {"schema_version": "web-source-smoke-proposal-v1", "revision": revision, "query_plan": plan,
        "public_query": None, "query_generation_pending": True,
        "query_input_sha256": query_input_sha, "query_generation_envelope": {**QUERY_TOKEN_ENVELOPE, "max_calls": 1}, "model_config_sha256": suite["model_config_sha256"],
        "authorization_ledger_sha256": hashlib.sha256(ledger.read_bytes()).hexdigest() if ledger.is_file() else None,
        "original_accounting": accounting, "combined_limit_cny": str(total),
        "network_limits": {"search": 1, "extract": 1, "max_urls": 5, "credits": MAX_CREDITS},
        "tavily_credit_upper_cny": str(CNY_PER_CREDIT), "pricing_checked_at": datetime.now(UTC).date().isoformat(),
        "pricing_sources": ["https://docs.tavily.com/documentation/api-credits",
                            "https://api-docs.deepseek.com/quick_start/pricing/",
                            "https://help.aliyun.com/zh/model-studio/text-embedding-v4"],
        "conversion": "conservative fixed10 CNY/USD; not market FX or supplier invoice",
        "readiness": smoke_readiness(total=total, accounting=accounting, key_present=bool(settings.tavily_api_key),
                                     cache_present=cache.is_dir(), clean=not dirty.strip()),
        "requires_explicit_user_authorization": True, "authorization_granted": False,
        "additional_authorization_cny": "0", "allocation_changes": False,
        "new_independent_sources_consumed": False, "default_configuration_changed": False}


async def run(args, bound):
    import sys

    import config
    from scripts.benchmark_settings import install_benchmark_settings

    root = Path(__file__).resolve().parents[2]
    workspace = shared_workspace(root)
    settings = config.Settings(_env_file=str(workspace / ".env"))
    settings.web_search_enabled = True
    settings.reranker_model_dir = workspace / "agent/.cache/models/bge-reranker-v2-m3"
    settings = install_benchmark_settings(settings)

    from sqlalchemy import func, select
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from agents import llm_client
    from db.database import async_session_factory
    from db.models import Project, UserQuotaPolicy, WebEvidenceSnapshot
    from evals.acceptance_bundle import model_configuration, pin_served_model
    from evals.cny_budget import CNYAuthorization
    from evals.provider_budget import AuthorizedProviderBudget
    from evals.tavily_budget import GuardedTavilyTransport, TavilyRequestBudget
    from services.agentic_retrieval import retrieve_agentic_context
    from services.gap_retrieval import retrieve_gap_evidence
    from services.provider_credentials import credential_scope
    from services.quota import user_llm_limits_scope
    from services.web_retrieval import WebRetriever, validate_web_source

    async with async_session_factory() as session:
        owner, generation, embedding, limits, quota_overrides = await read_credential_context(
            session, args.credential_material_id)
    if (not generation or not embedding or digest(model_configuration(generation, embedding)) != bound["model_config_sha256"]
            or generation.provider != "deepseek" or generation.model not in {"deepseek-flash", "deepseek-v4-flash"}
            or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"
            or embedding.model != "text-embedding-v4"
            or embedding.endpoint.rstrip("/") != "https://dashscope.aliyuncs.com/compatible-mode/v1"):
        raise ValueError("unreviewed_model_configuration")
    database = "web_smoke_" + uuid.uuid4().hex[:16]
    original_url = make_url(settings.database_url)
    if original_url.host not in {"localhost", "127.0.0.1"}:
        raise ValueError("local_disposable_database_required")
    url = original_url.set(database=database).render_as_string(hide_password=False)
    output = args.output_dir.resolve()
    if output.exists() or not output.is_relative_to(root):
        raise ValueError("new_output_inside_checkout_required")
    output.mkdir(parents=True)
    authorization = CNYAuthorization(workspace / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3")
    model_budget = AuthorizedProviderBudget(output / "model-cost-ledger.json", float(model_allowance(args.budget_cny)),
        authorization=authorization, stage="development", pricing_checked=args.pricing_checked, max_output_tokens=8192)
    model_budget.save()
    web_budget = TavilyRequestBudget(output / "web-cost-ledger.json", authorization=authorization,
                                     allowed_query="generated-after-authorization")
    transport = GuardedTavilyTransport(web_budget)
    report = {"schema_version": "web-source-smoke-report-v1", "proposal_sha256": digest(bound),
        "revision": bound["revision"], "supplier_source_chain_verified": False,
        "full_agentic_acceptance": False, "quality_acceptance_passed": False,
        "independent_acceptance": False, "new_independent_sources_consumed": False,
        "business_database_written": False, "database_cleaned": False, "snapshot_count": 0,
        "isolated_quota_counters": True}
    raw_chat, raw_embedding = llm_client._get_llm_client, llm_client._get_embedding_client

    def client_factory(operation, credential, original):
        client = original().with_options(max_retries=0)

        async def create(**kwargs):
            if (model_budget.stopped or web_budget.stopped or report.get("model_identity_failed")
                    or kwargs.get("model") != credential.model):
                from services.model_budget import ModelBudgetExceeded

                raise ModelBudgetExceeded("web_smoke_stopped_or_unpriced_model")
            call = client.chat.completions.create if operation == "generation" else client.embeddings.create
            response = await model_budget.call(operation, call, kwargs)
            if operation == "generation":
                pin_served_model(report, getattr(response, "model", None))
                with (output / f"model-response-{len(model_budget.requests):04d}.json").open("x", encoding="utf-8") as handle:
                    json.dump(response.model_dump(mode="json"), handle, ensure_ascii=False, indent=2)
            return response
        return (SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))) if operation == "generation"
                else SimpleNamespace(embeddings=SimpleNamespace(create=create)))

    def chat_factory(kind="primary"):
        if kind != "primary":
            raise ValueError("unpriced_fallback")
        return client_factory("generation", generation, raw_chat)

    def embedding_factory():
        return client_factory("embedding", embedding, raw_embedding)

    def psql(sql):
        subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "agent", "-d", "eduflow",
                        "-v", "ON_ERROR_STOP=1", "-c", sql], cwd=workspace, check=True, stdout=subprocess.DEVNULL)

    created, engine = False, None
    try:
        psql(f"CREATE DATABASE {database}")
        created = True
        with (output / "migration.log").open("x", encoding="utf-8") as log:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root / "agent",
                env={**os.environ, "DATABASE_URL": url}, check=True, stdout=log, stderr=subprocess.STDOUT)
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        project = uuid.uuid4()
        constraints = {"knowledge_scope": "open", "allow_web_search": True}
        with (credential_scope(generation, embedding), user_llm_limits_scope(limits),
              patch("db.database.async_session_factory", sessions),
              patch("agents.llm_client._get_llm_client", chat_factory),
              patch("agents.llm_client._get_embedding_client", embedding_factory)):
            async with sessions() as session:
                session.add(isolated_user(owner))
                await session.flush()
                session.add(Project(id=project, title="public BFS supplier smoke", owner_id=str(owner)))
                if quota_overrides is not None:
                    session.add(UserQuotaPolicy(user_id=owner, limits=quota_overrides, is_suspended=False))
                await session.commit()
            web = WebRetriever(project_id=str(project), owner_id=str(owner), constraints=constraints, transport=transport, query_limit=1)
            original_post = web._post

            async def recorded_post(operation, body):
                if operation == "search" and not web_budget.requests:
                    generated = [row for batch in web.query_cache.values() for row in batch]
                    if len(generated) != 1 or body.get("query") != generated[0]["query"]:
                        raise ValueError("one_validated_generated_query_required_for_smoke")
                    web_budget.allowed_query = body["query"]
                try:
                    response = await original_post(operation, body)
                    web_budget.record_returned(operation, response)
                    with (output / f"tavily-{operation}.json").open("x", encoding="utf-8") as handle:
                        json.dump(response, handle, ensure_ascii=False, indent=2)
                    return response
                except Exception:
                    web_budget.stopped = True
                    web_budget.save()
                    raise
            web._post = recorded_post

            async def local(plan, focus):
                result = await retrieve_agentic_context(TOPIC, plan, project_id=str(project), owner_id=str(owner),
                    focus_goal_ids=focus, selected_materials_only=False, include_project_materials=False)
                report["initial_local_status"] = result["status"]
                report["initial_local_source_count"] = len(result.get("sources", []))
                return result

            result = await retrieve_gap_evidence(smoke_plan(), ["g1"], ["g1.c1"], [], local=local, web=web,
                                                 max_chars=settings.retrieval_context_max_chars)
            with (output / "gap-result.json").open("x", encoding="utf-8") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=2)
            for source in result.get("sources", []):
                validate_web_source(source)
            async with sessions() as session:
                report["snapshot_count"] = await session.scalar(select(func.count()).select_from(WebEvidenceSnapshot)
                                                                .where(WebEvidenceSnapshot.project_id == project))
            report["result_status"] = result["status"]
            report["web_usage"] = web.usage
            report["web_retrieval"] = result.get("web_retrieval", {})
            report["gap_assessment"] = result.get("gap_assessment", {})
            report["source_count"] = len(result.get("sources", []))
            report["supplier_source_chain_verified"] = bool(
                report.get("initial_local_status") == "no_evidence" and result["status"] == "ok"
                and report["snapshot_count"] and report["source_count"] and len(web_budget.requests) == 2
                and report["web_retrieval"].get("reranker", {}).get("model_id") == "BAAI/bge-reranker-v2-m3"
                and not web_budget.stopped and not model_budget.stopped)
    except Exception as error:
        report["error_type"] = type(error).__name__  # Never persist arbitrary provider exception text.
    finally:
        # A close error must not skip database deletion or erase the receipt.
        try:
            await transport.finish()
        except Exception as error:
            report["transport_cleanup_error_type"] = type(error).__name__
        try:
            if engine:
                await engine.dispose()
        except Exception as error:
            report["engine_cleanup_error_type"] = type(error).__name__
        try:
            if created:
                psql(f"DROP DATABASE {database}")
                report["database_cleaned"] = True
        except Exception as error:
            report["database_cleanup_error_type"] = type(error).__name__
        if not report["database_cleaned"] or any("cleanup_error" in key for key in report):
            report["supplier_source_chain_verified"] = False
        upper = usage_upper(model_budget.requests, web_budget.requests)
        report.update(conservative_usage_upper_cny=str(upper), combined_limit_cny=str(args.budget_cny),
                      authorization=authorization.snapshot(), supplier_invoice_checked=False)
        if upper > args.budget_cny:
            report["supplier_source_chain_verified"] = False
            report["budget_accounting_error"] = True
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-cny", type=Decimal, default=Decimal("0.35"))
    parser.add_argument("--prepare", type=Path, help="Write a new reviewable proposal only; zero provider calls")
    parser.add_argument("--proposal", type=Path)
    parser.add_argument("--credential-material-id")
    parser.add_argument("--pricing-checked")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    bound = proposal(root, args.budget_cny)
    if args.prepare:
        if args.execute:
            parser.error("Preparation and execution must be separate")
        with args.prepare.open("x", encoding="utf-8") as handle:
            json.dump(bound, handle, ensure_ascii=False, indent=2)
    print(json.dumps(bound, ensure_ascii=False, indent=2))
    if not args.execute:
        return 0 if bound["readiness"]["passed"] else 1
    if (not args.proposal or not args.output_dir or not args.credential_material_id
            or args.pricing_checked != datetime.now(UTC).date().isoformat()
            or not bound["readiness"]["passed"]):
        parser.error("Approved frozen proposal, current pricing, credential reference and new output required")
    if json.loads(args.proposal.read_text(encoding="utf-8")) != bound:
        parser.error("Frozen proposal or ledger changed; no automatic revision/reallocation")
    logging.disable(logging.CRITICAL)
    try:
        report = asyncio.run(run(args, bound))
    except Exception as error:
        # Credential/schema failures happen before output creation and before
        # any budget or provider client. Preserve a sanitized terminal receipt.
        output = args.output_dir.resolve()
        report = {"schema_version": "web-source-smoke-report-v1", "revision": bound["revision"],
                  "proposal_sha256": digest(bound), "supplier_source_chain_verified": False,
                  "error_type": type(error).__name__, "full_agentic_acceptance": False,
                  "quality_acceptance_passed": False, "independent_acceptance": False}
        if output.is_relative_to(root) and not output.exists():
            output.mkdir(parents=True)
            report.update(failure_phase="local_preflight", provider_calls=0,
                          conservative_usage_upper_cny="0", temporary_database_created=False)
            (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: report.get(key) for key in ("supplier_source_chain_verified", "database_cleaned",
                                                     "conservative_usage_upper_cny", "error_type")}))
    return 0 if report["supplier_source_chain_verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
