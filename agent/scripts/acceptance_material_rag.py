"""Explicitly authorized real-material acceptance; reserve CNY before every I/O.

Uses existing owner-scoped credentials, index worker and production graph.
No keys or prompts are written to the ledger. This is an acceptance harness,
not provider-side billing enforcement; prices must be checked before use.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import select, text


class AcceptanceBudgetError(RuntimeError):
    code = "budget_exceeded"


async def verify_material_source_digest(storage_key: str | None, expected: str, store) -> None:
    """Bind a billable holdout case to the exact reviewed source PDF."""
    if not storage_key or len(expected) != 64:
        raise RuntimeError("Frozen source SHA-256 and object key required")
    with tempfile.TemporaryDirectory(prefix="eduflow-rag-eval-") as temporary:
        path = Path(temporary) / "source.pdf"
        await store.get_file(storage_key, path)
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise RuntimeError("Material source differs from frozen reviewed PDF")


def grade_case(gold: set[str], sources: list[dict], cited: list[dict],
               artifact: dict, retrieval_status: str | None) -> dict[str, bool | str]:
    """Separate page recall from an actually delivered, citable answer."""
    retrieved_pages = {str(item.get("locator", "")).split(";")[0] for item in sources}
    cited_pages = {str(item.get("locator", "")).split(";")[0] for item in cited}
    cited_chunks = {(str(item.get("chunk_id", "")), str(item.get("locator", ""))) for item in cited}
    retrieved_chunks = {(str(item.get("chunk_id", "")), str(item.get("locator", ""))) for item in sources}
    retrieval_passed = (
        bool(gold & retrieved_pages)
    ) if gold else (not sources and not cited and retrieval_status == "no_evidence")
    frames = artifact.get("frames") or []
    boundary_only = bool(frames) and all(
        isinstance(frame, dict) and
        (frame.get("state_snapshot") or {}).get("evidence_status")
        in {"no_evidence", "citation_unverified"}
        for frame in frames
    )
    citation_status = str((artifact.get("citation_audit") or {}).get("status") or "none")
    delivered = (
        retrieval_passed and not boundary_only
        and citation_status in {"locator_checked_not_semantically_verified", "structure_checked"}
        and bool(gold & cited_pages) and bool(cited_chunks)
        and cited_chunks <= retrieved_chunks
    ) if gold else (retrieval_passed and boundary_only)
    return {
        "retrieval_passed": retrieval_passed,
        "delivered_passed": delivered,
        "boundary_only": boundary_only,
        "citation_status": citation_status,
    }


class ReservedBudget:
    def __init__(self, path: Path, limit: float, *, max_output_tokens: int = 8192):
        if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 32768:
            raise ValueError("Invalid provider output ceiling")
        self.path = path
        self.limit = limit
        self.max_output_tokens = max_output_tokens
        self.reserved = 0.0
        self.requests: list[dict] = []
        if path.exists():
            raise AcceptanceBudgetError("Existing ledger: do not replay a billable run")

    def save(self):
        self.path.write_text(json.dumps({"limit_cny": self.limit, "reserved_upper_cny": self.reserved,
            "requests": self.requests}, ensure_ascii=False, indent=2), encoding="utf-8")

    async def call(self, operation: str, call, kwargs: dict):
        # One UTF-8 byte per input token plus 2048 tokens of framing allowance.
        # DeepSeek peak $0.30/$1.20 per million, conservatively converted at 10 CNY/USD.
        # Beijing text-embedding-v4 is 0.5 CNY per million input tokens.
        if operation == "embedding":
            payload = kwargs.get("input", "")
            output_cap, input_price, output_price = 0, 0.5, 0.0
        else:
            payload = {k: v for k, v in kwargs.items() if k not in {"model", "max_tokens", "max_completion_tokens"}}
            output_cap = min(int(kwargs.get("max_tokens", 8192)), self.max_output_tokens)
            kwargs["max_tokens"] = output_cap
            kwargs["extra_body"] = {**kwargs.get("extra_body", {}), "thinking": {"type": "disabled"}}
            input_price, output_price = 3.0, 12.0
        input_cap = len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + 2048
        bound = (input_cap * input_price + output_cap * output_price) / 1_000_000
        if self.reserved + bound > self.limit:
            raise AcceptanceBudgetError("Next request would exceed reserved budget")
        self.reserved += bound
        row = {"operation": operation, "upper_cny": bound, "status": "reserved"}
        self.requests.append(row)
        self.save()  # Leave the full reservation charged if interrupted or ambiguous.
        try:
            response = await call(**kwargs)
            usage = getattr(response, "usage", None)
            prompt = getattr(usage, "prompt_tokens", None)
            completion = 0 if operation == "embedding" else getattr(usage, "completion_tokens", None)
            total = getattr(usage, "total_tokens", None)
            row["usage_complete"] = (all(type(value) is int for value in (prompt, completion, total))
                                     and prompt > 0 and completion >= 0 and total == prompt + completion)
            row.update(status="completed", input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                       output_tokens=int(getattr(usage, "completion_tokens", 0) or 0))
            row["estimated_cny"] = (row["input_tokens"] * input_price + row["output_tokens"] * output_price) / 1_000_000
            if row["input_tokens"] > input_cap or row["output_tokens"] > output_cap:
                raise AcceptanceBudgetError("Provider usage exceeded conservative token bound")
            return response
        except Exception as exc:
            row.update(status="failed", error_class=type(exc).__name__)
            raise
        finally:
            self.save()


async def execute(args):
    from agents import llm_client
    from agents import nodes as agent_nodes
    from config import get_settings
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt, Material, Project
    from services.artifact_store import get_artifact_store
    from services.audit import record_audit
    from services.generate_service import run_generation_sync_with_usage
    from services.provider_credentials import credential_scope, resolve_user_credentials
    from services.task_worker import TASK_WORKER_ID, _execute_material_index, _mark_task_failure
    from services.teacher_library import attach_material_to_project
    from services.unstructured_material import (
        READABLE_PARSER_VERSIONS,
        chunks_from_document,
        load_document_artifact,
    )

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    budget = ReservedBudget(output / "cost-ledger.json", args.budget_cny)
    report = {"material_id": args.material_id, "cases": [], "errors": [],
              "pricing_checked": getattr(args, "pricing_checked", None),
              "pricing_sources": ["https://api-docs.deepseek.com/quick_start/pricing/",
                                  "https://help.aliyun.com/zh/model-studio/text-embedding-v4"]}
    project_id = uuid.uuid4()
    report["acceptance_project_id"] = str(project_id)
    async with async_session_factory() as s:
        material = await s.get(Material, uuid.UUID(args.material_id))
        if not material or not material.owner_id or not material.is_library or material.parser_version not in READABLE_PARSER_VERSIONS:
            raise RuntimeError("Owned parsed library material required")
        if args.cases_file:
            manifest = json.loads(args.cases_file.read_text(encoding="utf-8"))
            selected = manifest.get(material.original_filename)
            if not isinstance(selected, list) or not selected:
                raise RuntimeError("No evaluation cases for this material filename")
            cases = [
                (str(item["name"]), str(item["question"]),
                 {f"page:{int(page)}" for page in item["gold_pages"]})
                for item in selected
            ]
            if len(cases) > 3 or len({name for name, _, _ in cases}) != len(cases):
                raise RuntimeError("Expected 1–3 uniquely named cases per material")
            selected_names = getattr(args, "case_name", None)
            if selected_names:
                if len(set(selected_names)) != len(selected_names) or not set(selected_names) <= {name for name, _, _ in cases}:
                    raise RuntimeError("Unknown/duplicate frozen case selection")
                cases = [case for case in cases if case[0] in selected_names]
            expected_digest = (manifest.get("_meta") or {}).get("source_sha256", {}).get(material.original_filename)
            if expected_digest:
                await verify_material_source_digest(material.storage_key, expected_digest, get_artifact_store())
                report["verified_source_sha256"] = expected_digest
        else:
            cases = [
                ("original", "根据课件解释 Breadth-First Search (BFS) 如何使用 FIFO Queue 按层访问顶点，只依据课件并保留来源页码。", {"page:9", "page:10", "page:11"}),
                ("paraphrase", "根据课件讲解：遇到分岔先沿一条路走到底，走不通再退回来探索其他分支，这种图遍历如何工作？只依据课件，注明页码。", {"page:19", "page:20", "page:21", "page:22", "page:23", "page:38"}),
                ("outside", "仅依据课件解释未收录的量子纠错表面码阈值定理；证据不足请明确提示补充资料，不能编造引用。", set()),
            ]
        generation, embedding = await resolve_user_credentials(s, material.owner_id)
        if (generation.provider != "deepseek" or generation.model not in {"deepseek-v4-flash", "deepseek-flash"}
                or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"
                or not embedding or embedding.model != "text-embedding-v4"
                or embedding.endpoint.rstrip("/") != "https://dashscope.aliyuncs.com/compatible-mode/v1"):
            raise RuntimeError("Model/endpoint not covered by verified pricing")
        report["models"] = {"generation": generation.model, "embedding": embedding.model}
        document = await load_document_artifact(material.extraction_key, material.extraction_sha256,
                                               get_settings().material_index_result_max_bytes)
        chunks = chunks_from_document(document)["chunks"]
        if len(chunks) > 128:
            raise RuntimeError("Material exceeds approved chunk count")
        report["pages"] = len(document["sections"])
        report["chunks"] = len(chunks)
        active = await s.scalar(text("SELECT v.embedding_model FROM knowledge_sources s JOIN knowledge_versions v ON v.source_id=s.id AND v.is_current WHERE s.material_id=:id"), {"id": material.id})
        running = await s.scalar(select(BackgroundJob.id).where(BackgroundJob.kind == "material_index",
            BackgroundJob.owner_id == material.owner_id, BackgroundJob.status.in_(("queued", "running")),
            BackgroundJob.payload["material_id"].as_string() == args.material_id))
        if running:
            raise RuntimeError("Index already queued/running; do not duplicate")
        s.add(Project(id=project_id, title="RAG课件闭环验收（不修改原推演）", owner_id=str(material.owner_id)))
        await s.flush()
        await attach_material_to_project(s, project_id=project_id, material_id=material.id, owner_id=material.owner_id)
        await s.commit()

    raw_embedding_factory = llm_client._get_embedding_client
    raw_chat_factory = llm_client._get_llm_client
    def embedding_factory():
        client = raw_embedding_factory()
        async def create(**kwargs):
            return await budget.call("embedding", client.embeddings.create, kwargs)
        return SimpleNamespace(embeddings=SimpleNamespace(create=create))
    def chat_factory(kind="primary"):
        if kind != "primary":
            raise RuntimeError("Acceptance may not switch to a backup")
        client = raw_chat_factory(kind)
        async def create(**kwargs):
            if kwargs.get("model") != generation.model:
                raise RuntimeError("Unpriced generation model")
            return await budget.call("generation", client.chat.completions.create, kwargs)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    original_citation_gate = agent_nodes._apply_material_citation_gate
    active_case: str | None = None
    rejected_drafts: dict[str, list[dict]] = {}

    def capture_citation_rejection(dsl, state, *, render=False):
        checked = original_citation_gate(dsl, state, render=render)
        audit = checked.get("citation_audit") or {}
        if active_case and audit.get("status") == "unverified":
            rows = rejected_drafts.setdefault(active_case, [])
            if len(rows) < 4:
                rows.append({"issue_codes": audit.get("issue_codes", []), "frames": [
                    {"frame_id": str(frame.get("frame_id") or "")[:80],
                     "title": str(frame.get("title") or "")[:80],
                     "narration": str(frame.get("narration") or "")[:600],
                     "citation_support": [
                         {"sentence": proof.get("sentence"), "tag": str(proof.get("tag") or "")[:20],
                          **({"sentence_text": str(proof["sentence_text"])[:200]} if "sentence_text" in proof else {}),
                          **({"quote": str(proof["quote"])[:600]} if "quote" in proof else {}),
                          **({"quote_id": str(proof["quote_id"])[:65]} if "quote_id" in proof else {})}
                         for proof in (frame.get("citation_support") or [])[:12]
                         if isinstance(proof, dict)
                     ] if isinstance(frame.get("citation_support"), list) else []}
                    for frame in (dsl.get("frames") or [])[:12] if isinstance(frame, dict)
                ], "repair_audit": {key: dsl.get("citation_repair_audit", {}).get(key)
                    for key in ("status", "changed_frame_ids", "original_issue_codes", "remaining_issue_codes")
                    if key in (dsl.get("citation_repair_audit") or {})}})
        return checked

    try:
        with (credential_scope(generation, embedding),
              patch("agents.llm_client._get_embedding_client", embedding_factory),
              patch("agents.llm_client._get_llm_client", chat_factory),
              patch("agents.nodes._apply_material_citation_gate", capture_citation_rejection)):
            if active != "text-embedding-v4":
                job_id = uuid.uuid4()
                payload = {"material_id": args.material_id, "allow_embedding": True,
                           "embedding_credential": {"id": str(embedding.credential_id), "version": embedding.version},
                           "extraction_sha256": material.extraction_sha256, "max_chunks": 128}
                async with async_session_factory() as s:
                    s.add(BackgroundJob(id=job_id, kind="material_index", owner_id=material.owner_id,
                        project_id=None, idempotency_key=f"{material.id}:acceptance:{job_id}", payload=payload,
                        status="running", worker_id=TASK_WORKER_ID, attempt_count=1,
                        lease_expires_at=datetime.now(UTC)+timedelta(minutes=20)))
                    s.add(BackgroundJobAttempt(id=uuid.uuid4(), job_id=job_id, attempt_no=1,
                        worker_id=TASK_WORKER_ID, status="running"))
                    record_audit(s, action="material.embedding_consented", resource_type="material",
                        resource_id=args.material_id, actor_id=material.owner_id,
                        details={"job_id": str(job_id), "authorization": "explicit chat authorization", "budget_cny": args.budget_cny})
                    await s.commit()
                job = {"job_id": str(job_id), "owner_id": str(material.owner_id), "attempt_no": 1, "payload": payload}
                try:
                    await _execute_material_index(job)
                except Exception:
                    await _mark_task_failure(job, error_class="material_acceptance_failed", retryable=False)
                    raise
                report["embedding_job_id"] = str(job_id)
            else:
                report["embedding_reused"] = True

            for name, query, gold in cases:
                print("case-start", name, flush=True)
                active_case = name
                state, usage = await run_generation_sync_with_usage(str(project_id), query,
                    actor_id=str(material.owner_id), thread_id=f"acceptance:{project_id}:{name}",
                    constraints={"knowledge_scope": "selected_materials", "allow_material_model_processing": True,
                                 "eval_output_profile": "compact", "eval_max_frames": 3, "eval_deterministic": True,
                                 "min_frames": 1, "max_frames": 3})
                retrieval = state.get("retrieval") or {}
                sources = retrieval.get("sources", [])
                artifact = state.get("dsl") or {}
                cited = [ref for frame in artifact.get("frames", []) if isinstance(frame, dict)
                         for ref in frame.get("citation_refs") or [] if isinstance(ref, dict)]
                locators = [str(x.get("locator", "")) for x in sources]
                grade = grade_case(gold, sources, cited, artifact, retrieval.get("status"))
                item = {"name": name, "question": query, "passed": grade["delivered_passed"],
                        **grade, "retrieval_status": retrieval.get("status"),
                        "retrieved": sources, "cited": cited, "usage": usage, "frames": len(artifact.get("frames", []))}
                report["cases"].append(item)
                (output / f"{name}-artifact.json").write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
                if rejected_drafts.get(name):
                    (output / f"{name}-rejected-drafts.json").write_text(
                        json.dumps(rejected_drafts[name], ensure_ascii=False, indent=2), encoding="utf-8")
                (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                print("case-finish", name, "delivery", grade["delivered_passed"],
                      "retrieval", grade["retrieval_passed"], "pages", locators, flush=True)
                active_case = None
    except Exception as exc:
        report["errors"].append(type(exc).__name__)
        print("acceptance-stopped", type(exc).__name__, flush=True)
    finally:
        async with async_session_factory() as s:
            project = await s.get(Project, project_id)
            if (project and project.owner_id == str(material.owner_id)
                    and project.title == "RAG课件闭环验收（不修改原推演）"
                    and project.dsl_snapshot is None):
                await s.delete(project)
                await s.commit()
                report["acceptance_project_deleted"] = True
            else:
                report["acceptance_project_deleted"] = False
        report["budget"] = {"reserved_upper_cny": budget.reserved,
            "estimated_cny": sum(x.get("estimated_cny", 0) for x in budget.requests),
            "limit_cny": budget.limit, "provider_invoice_checked": False}
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("summary", json.dumps({"cases": len(report["cases"]), "errors": report["errors"], "budget": report["budget"]}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--material-id", required=True)
    parser.add_argument("--budget-cny", type=float, default=5)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--cases-file", type=Path)
    parser.add_argument("--case-name", action="append", help="Optional subset of existing frozen cases")
    parser.add_argument("--pricing-checked", help="Actual date of external price verification, not an automatic check")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute or not 0 < args.budget_cny <= 5:
        parser.error("Explicit --execute and budget in (0, 5] required")
    logging.disable(logging.CRITICAL)
    asyncio.run(execute(args))
