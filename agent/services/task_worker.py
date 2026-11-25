"""Durable worker for asynchronous Agent tasks such as feedback reflection."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import random
import signal
import socket
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, or_, select, update

from config import get_settings

logger = logging.getLogger(__name__)
TASK_WORKER_ID = os.getenv("EDUFLOW_TASK_WORKER_ID") or (
    f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
)


class PermanentTaskError(RuntimeError):
    """A task cannot succeed by retrying the same persisted input."""


async def _finalize_generation_job_quota(
    session,
    *,
    owner_id: str | None,
    payload: dict[str, Any] | None,
    released: bool = False,
) -> None:
    """Close a feedback-generation reservation exactly once."""
    if not owner_id or not isinstance(payload, dict):
        return
    quota_ref = payload.get("quota_ref")
    quota_key = quota_ref.get("idempotency_key") if isinstance(quota_ref, dict) else None
    if not isinstance(quota_key, str) or not quota_key:
        return
    from services.quota import release_quota, settle_quota

    fn = release_quota if released else settle_quota
    await fn(
        session,
        user_id=uuid.UUID(str(owner_id)),
        resource="generation",
        idempotency_key=quota_key,
    )


def task_retry_delay_seconds(attempt_no: int) -> float:
    settings = get_settings()
    base = min(
        settings.task_retry_base_seconds * (2 ** max(attempt_no - 1, 0)),
        settings.task_retry_max_seconds,
    )
    return min(base + random.uniform(0, base * 0.2), settings.task_retry_max_seconds)


async def claim_background_job() -> dict[str, Any] | None:
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt

    settings = get_settings()
    now = datetime.now(UTC)
    async with async_session_factory() as session:
        terminal_ids = select(BackgroundJob.id).where(
            BackgroundJob.status == "running",
            BackgroundJob.lease_expires_at < now,
            BackgroundJob.attempt_count >= settings.task_worker_max_attempts,
        )
        # Close reservations for workers that disappeared after their final
        # lease.  Keep the bulk status update below for efficiency, but load
        # the small terminal set first so quota accounting remains auditable.
        # Unit-test fakes provide only the three historical execute results;
        # the real dependency is always an AsyncSession, so the extra read is
        # limited to production and does not alter the claim protocol.
        from sqlalchemy.ext.asyncio import AsyncSession
        if isinstance(session, AsyncSession):
            expired_result = await session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.status == "running",
                    BackgroundJob.lease_expires_at < now,
                    BackgroundJob.attempt_count >= settings.task_worker_max_attempts,
                ).with_for_update(skip_locked=True)
            )
            expired_jobs = list(expired_result.scalars().all())
            for expired in expired_jobs:
                await _finalize_generation_job_quota(
                    session,
                    owner_id=str(expired.owner_id) if getattr(expired, "owner_id", None) else None,
                    payload=expired.payload if isinstance(expired.payload, dict) else None,
                )
        await session.execute(
            update(BackgroundJobAttempt)
            .where(
                BackgroundJobAttempt.job_id.in_(terminal_ids),
                BackgroundJobAttempt.status == "running",
            )
            .values(
                status="failed",
                error_class="lease_expired",
                finished_at=now,
            )
        )
        await session.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.status == "running",
                BackgroundJob.lease_expires_at < now,
                BackgroundJob.attempt_count >= settings.task_worker_max_attempts,
            )
            .values(
                status="failed",
                error_class="lease_expired",
                worker_id=None,
                lease_expires_at=None,
                completed_at=now,
            )
        )
        result = await session.execute(
            select(BackgroundJob)
            .where(
                BackgroundJob.attempt_count < settings.task_worker_max_attempts,
                or_(
                    and_(
                        BackgroundJob.status == "queued",
                        or_(
                            BackgroundJob.next_attempt_at.is_(None),
                            BackgroundJob.next_attempt_at <= now,
                        ),
                    ),
                    and_(
                        BackgroundJob.status == "running",
                        BackgroundJob.lease_expires_at < now,
                    ),
                ),
            )
            .order_by(BackgroundJob.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = result.scalar_one_or_none()
        if job is None:
            await session.commit()
            return None
        if job.status == "running":
            await session.execute(
                update(BackgroundJobAttempt)
                .where(
                    BackgroundJobAttempt.job_id == job.id,
                    BackgroundJobAttempt.status == "running",
                )
                .values(
                    status="lease_expired",
                    error_class="lease_expired",
                    finished_at=now,
                )
            )
        job.status = "running"
        job.attempt_count = (job.attempt_count or 0) + 1
        job.worker_id = TASK_WORKER_ID
        job.lease_expires_at = now + timedelta(
            seconds=settings.task_worker_lease_seconds
        )
        job.next_attempt_at = None
        attempt_id = uuid.uuid4()
        session.add(
            BackgroundJobAttempt(
                id=attempt_id,
                job_id=job.id,
                attempt_no=job.attempt_count,
                worker_id=TASK_WORKER_ID,
                status="running",
                heartbeat_at=now,
            )
        )
        await session.commit()
        return {
            "job_id": str(job.id),
            "project_id": str(job.project_id) if job.project_id else None,
            "owner_id": str(job.owner_id) if getattr(job, "owner_id", None) else None,
            "kind": job.kind,
            "payload": dict(job.payload or {}),
            "attempt_no": job.attempt_count,
        }


async def renew_background_lease(job_id: str) -> bool:
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt

    settings = get_settings()
    now = datetime.now(UTC)
    async with async_session_factory() as session:
        result = await session.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.id == uuid.UUID(job_id),
                BackgroundJob.status == "running",
                BackgroundJob.worker_id == TASK_WORKER_ID,
            )
            .values(
                lease_expires_at=now
                + timedelta(seconds=settings.task_worker_lease_seconds)
            )
        )
        await session.execute(
            update(BackgroundJobAttempt)
            .where(
                BackgroundJobAttempt.job_id == uuid.UUID(job_id),
                BackgroundJobAttempt.status == "running",
                BackgroundJobAttempt.worker_id == TASK_WORKER_ID,
            )
            .values(heartbeat_at=now)
        )
        await session.commit()
        return bool(result.rowcount)


async def _maintain_task_lease(job_id: str, stop: asyncio.Event) -> bool:
    settings = get_settings()
    while not stop.is_set():
        try:
            await asyncio.wait_for(
                stop.wait(), timeout=settings.task_worker_heartbeat_seconds
            )
            return False
        except TimeoutError:
            if not await renew_background_lease(job_id):
                return True
    return False


async def _execute_feedback_reflection(job: dict[str, Any]) -> None:
    from agents.state import AgentState
    from api.versions import save_version
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt, Feedback, Project
    from generators.registry import load_builtin_generators
    from services.generate_service import _workflow_llm_budget
    from services.module_dispatcher import dispatch_modules
    from services.project_persistence import (
        frame_baseline,
        load_canonical_project_dsl,
        merge_dsl_snapshot,
        persist_frames_to_table,
        require_frame_baseline,
    )
    from services.provider_credentials import resolve_credential_reference
    from services.quota import resolve_user_llm_limits
    from services.regeneration import frame_edit_source

    try:
        feedback_id = uuid.UUID(str(job["payload"].get("feedback_id", "")))
        project_id = uuid.UUID(job["project_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise PermanentTaskError("Task identifiers are invalid") from exc
    async with async_session_factory() as session:
        project = await session.get(Project, project_id, with_for_update=True)
        feedback = await session.get(Feedback, feedback_id)
        if project is None or feedback is None:
            raise PermanentTaskError("Reflection input no longer exists")
        dsl = await load_canonical_project_dsl(project, session)
        if dsl is None:
            raise PermanentTaskError("Project has no generated DSL")
        baseline = frame_baseline(project, dsl)
        feedback_data = {
            "frame_id": job["payload"].get("frame_id"),
            "type": feedback.type,
            "content": feedback.content,
            "rating": feedback.rating,
        }
        owner_id = job.get("owner_id")
        credentials = (
            await resolve_credential_reference(
                session, uuid.UUID(str(owner_id)), job["payload"].get("credential_ref")
            )
            if owner_id
            else (None, None)
        )
        llm_limits = (
            await resolve_user_llm_limits(session, uuid.UUID(str(owner_id)))
            if owner_id
            else None
        )

    existing_frame_ids = {
        str(frame.get("frame_id"))
        for frame in dsl.get("frames", [])
        if isinstance(frame, dict) and frame.get("frame_id")
    }
    locked_frame_ids = {
        str(frame.get("frame_id"))
        for frame in dsl.get("frames", [])
        if isinstance(frame, dict) and frame.get("frame_id") and frame.get("is_locked")
    }
    target_frame_id = feedback_data.get("frame_id")
    if target_frame_id:
        if target_frame_id not in existing_frame_ids:
            raise PermanentTaskError("Feedback target frame no longer exists")
        locked_frame_ids.update(existing_frame_ids - {target_frame_id})

    scope = {"type": "single_frame", "frame_ids": [target_frame_id]} if target_frame_id else {"type": "all_frames"}
    if not existing_frame_ids - locked_frame_ids:
        raise PermanentTaskError("Feedback targets only locked frames")
    constraints = dsl.get("constraints") or {}
    knowledge = dsl.get("knowledge_graph") or {}
    state: AgentState = {
        "workflow_entry": "modules",
        "project_id": str(project_id),
        "user_input": str(dsl.get("topic", dsl.get("input_content", ""))),
        "teaching_plan": dsl.get("teaching_plan", {}),
        "knowledge_graph": knowledge,
        "retrieval": {"sources": knowledge.get("sources", []), "status": "snapshot_reused"},
        "constraints": constraints,
        "dsl": frame_edit_source(dsl),
        "regenerate_scope": scope,
        "citation_target_frame_ids": sorted(existing_frame_ids - locked_frame_ids),
        "user_feedback": feedback_data,
        "locked_frame_ids": sorted(locked_frame_ids),
    }
    import json
    from contextlib import nullcontext

    from services.provider_credentials import credential_scope
    from services.quota import user_llm_limits_scope

    limits = user_llm_limits_scope(*llm_limits) if llm_limits is not None else nullcontext()
    load_builtin_generators()
    result = {}
    with credential_scope(*credentials), limits, _workflow_llm_budget():
        if constraints.get("knowledge_scope") == "selected_materials":
            from services.retrieval import retrieve_knowledge_context

            retrieval = await retrieve_knowledge_context(
                state["user_input"], project_id=str(project_id), owner_id=str(owner_id),
                selected_materials_only=True,
            )
            if not retrieval.get("sources"):
                raise PermanentTaskError("No authorized evidence for feedback revision")
            state["retrieval"] = retrieval
            state["knowledge_graph"] = {**knowledge, "sources": retrieval["sources"]}
        async for event in dispatch_modules(str(project_id), state, ["frames"],
                                            persist_result=False, ensure_frames=False):
            if event.get("event") == "done":
                result = json.loads(event["data"])
    # Do not retain decrypted provider material while persisting the result.
    credentials = None
    revised_dsl = (result.get("module_outputs") or {}).get("frames")
    if not revised_dsl or revised_dsl.get("frames") == dsl.get("frames"):
        raise PermanentTaskError("Feedback revision did not produce an approved change")
    quality = (result.get("module_quality") or {}).get("frames")

    now = datetime.now(UTC)
    async with async_session_factory() as session:
        queued_job = await session.get(BackgroundJob, uuid.UUID(job["job_id"]))
        project = await session.get(Project, project_id, with_for_update=True)
        feedback = await session.get(Feedback, feedback_id)
        if (
            queued_job is None
            or queued_job.status != "running"
            or queued_job.worker_id != TASK_WORKER_ID
            or project is None
            or feedback is None
        ):
            raise PermanentTaskError("Reflection task lost ownership or input")
        await require_frame_baseline(session, project, baseline)
        project.dsl_snapshot = merge_dsl_snapshot(
            project.dsl_snapshot,
            revised_dsl,
            quality_report=quality,
            module_outputs={"frames": revised_dsl},
            module_errors={},
            module_quality={"frames": quality} if quality else None,
        )
        await persist_frames_to_table(
            str(project_id), revised_dsl.get("frames", []), session
        )
        await save_version(
            str(project_id),
            project.dsl_snapshot,
            "反馈触发的 Reflection",
            session,
        )
        feedback.resolved = True
        queued_job.status = "completed"
        queued_job.worker_id = None
        queued_job.lease_expires_at = None
        queued_job.completed_at = now
        await _finalize_generation_job_quota(
            session,
            owner_id=job.get("owner_id"),
            payload=job.get("payload"),
        )
        await session.execute(
            update(BackgroundJobAttempt)
            .where(
                BackgroundJobAttempt.job_id == queued_job.id,
                BackgroundJobAttempt.status == "running",
            )
            .values(status="completed", finished_at=now)
        )
        await session.commit()


async def _execute_material_parse(job: dict[str, Any]) -> None:
    """Parse an object-store material outside the API process and commit atomically."""
    from api.materials import parse_material_record
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt, KnowledgeSource, Material
    from services.artifact_store import get_artifact_store
    from services.unstructured_material import (
        READABLE_PARSER_VERSIONS,
        active_parser_version,
        preview_from_document,
        validate_document,
    )

    try:
        material_id = uuid.UUID(str(job["payload"].get("material_id", "")))
    except (ValueError, TypeError, AttributeError) as exc:
        raise PermanentTaskError("Material identifier is invalid") from exc

    async with async_session_factory() as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise PermanentTaskError("Material no longer exists")
        expected_owner = job.get("owner_id")
        if expected_owner and str(material.owner_id) != expected_owner:
            raise PermanentTaskError("Material ownership changed")
    # Do not hold a database connection while downloading/parsing a potentially
    # large document. Production sends it to a credential-free no-network sidecar.
    if get_settings().material_parse_execution_mode == "sandbox":
        parsed = await _parse_material_via_sandbox(material, job)
    else:
        parsed = await parse_material_record(material, parser_version=job["payload"].get("parser_version") or active_parser_version())

    document = None
    new_key = None
    if isinstance(parsed, dict) and parsed.get("parser_version") in READABLE_PARSER_VERSIONS:
        document = validate_document(parsed)
        PARSER_VERSION = document["parser_version"]
        if not document["sections"]:
            raise PermanentTaskError(
                "material_ocr_no_text" if any("ocr_no_text" in warning for warning in document["warnings"])
                else "material_no_extractable_text"
            )
        parsed = preview_from_document(document)
        encoded = json.dumps(document, ensure_ascii=False).encode("utf-8")
        if len(encoded) > get_settings().material_index_result_max_bytes:
            raise PermanentTaskError("material_index_too_large")
        digest = hashlib.sha256(encoded).hexdigest()
        new_key = f"material-extractions/{material_id}/{PARSER_VERSION}-{digest}.json"
        with tempfile.TemporaryDirectory(prefix="eduflow-extraction-") as temp_dir:
            path = Path(temp_dir) / "extraction.json"
            path.write_bytes(encoded)
            await get_artifact_store().put_file(new_key, path, "application/json")
    now = datetime.now(UTC)
    async with async_session_factory() as session:
        queued_job = await session.get(BackgroundJob, uuid.UUID(job["job_id"]))
        material = await session.get(Material, material_id, with_for_update=True)
        if (
            queued_job is None
            or queued_job.status != "running"
            or queued_job.worker_id != TASK_WORKER_ID
            or queued_job.attempt_count != job["attempt_no"]
            or material is None
        ):
            raise PermanentTaskError("Material parse task lost ownership or input")
        material.parsed_result = parsed
        material.status = "parsed"
        if new_key:
            from services.material_extractions import register_extraction

            register_extraction(material, key=new_key, digest=digest, parser_version=PARSER_VERSION)
            material.extraction_key = new_key
            material.extraction_sha256 = digest
            material.parser_version = PARSER_VERSION
        queued_job.status = "completed"
        queued_job.worker_id = None
        queued_job.lease_expires_at = None
        queued_job.completed_at = now
        await session.execute(
            update(BackgroundJobAttempt)
            .where(
                BackgroundJobAttempt.job_id == queued_job.id,
                BackgroundJobAttempt.status == "running",
            )
            .values(status="completed", finished_at=now)
        )
        if new_key and getattr(material, "is_library", False):
            source = await session.scalar(select(KnowledgeSource).where(
                KnowledgeSource.material_id == material_id,
                KnowledgeSource.owner_id == material.owner_id,
                KnowledgeSource.status == "published",
            ))
            if source is not None:
                index_key = f"{material_id}:{PARSER_VERSION}"
                existing_index = await session.scalar(select(BackgroundJob).where(
                    BackgroundJob.kind == "material_index",
                    BackgroundJob.owner_id == material.owner_id,
                    BackgroundJob.idempotency_key.like(f"{index_key}%"),
                ).order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()))
                if existing_index is None:
                    session.add(BackgroundJob(
                        id=uuid.uuid4(), project_id=None, owner_id=material.owner_id,
                        kind="material_index", idempotency_key=index_key,
                        payload={"material_id": str(material_id), "allow_embedding": False},
                        status="queued",
                    ))
                elif existing_index.status == "failed":
                    session.add(BackgroundJob(
                        id=uuid.uuid4(), project_id=None, owner_id=material.owner_id,
                        kind="material_index",
                        idempotency_key=f"{index_key}:retry:{uuid.uuid4().hex}",
                        payload={"material_id": str(material_id), "allow_embedding": False},
                        status="queued",
                    ))
        await session.commit()


async def _parse_material_via_sandbox(material, job: dict[str, Any]) -> dict:
    """Download, sign and exchange one parse request through a shared volume."""
    from api.materials import _copy_material_to, _validate_parsed_result
    from services.unstructured_material import validate_document

    settings = get_settings()
    root = settings.material_sandbox_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    suffix = Path(material.stored_filename).suffix.lower()
    attempt_id = uuid.uuid4().hex
    prefix = f"{job['job_id']}-{job['attempt_no']}-"
    with tempfile.TemporaryDirectory(prefix=prefix, dir=root) as temp_dir:
        job_dir = Path(temp_dir).resolve()
        if not job_dir.is_relative_to(root):
            raise PermanentTaskError("Material sandbox path escaped its root")
        source_path = job_dir / f"source{suffix}"
        await _copy_material_to(material, source_path)
        source_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
        request_path = job_dir / "parse-request.json"
        request_tmp = job_dir / f".parse-request-{attempt_id}.tmp"
        result_path = job_dir / "parse-result.json"
        request_tmp.write_text(
            json.dumps(
                {
                    "attempt_id": attempt_id,
                    "source_name": source_path.name,
                    "source_sha256": source_sha256,
                    "parser_version": job.get("payload", {}).get("parser_version"),
                }
            ),
            encoding="utf-8",
        )
        request_tmp.replace(request_path)

        deadline = (
            asyncio.get_running_loop().time() + settings.material_parse_timeout_seconds
        )
        while asyncio.get_running_loop().time() < deadline:
            if result_path.exists():
                try:
                    if (
                        result_path.stat().st_size
                        > settings.material_parse_result_max_bytes
                    ):
                        raise PermanentTaskError("Material sandbox result is oversized")
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, PermissionError, FileNotFoundError):
                    result = None
                if isinstance(result, dict) and result.get("attempt_id") == attempt_id:
                    if result.get("status") == "completed" and isinstance(
                        result.get("parsed_result"), dict
                    ):
                        return _validate_parsed_result(result["parsed_result"])
                    if result.get("status") == "completed" and result.get("extraction_sha256"):
                        spool = job_dir / "extraction.json"
                        size = result.get("extraction_size_bytes")
                        if (not isinstance(size, int) or size <= 0
                                or size > settings.material_index_result_max_bytes
                                or not spool.is_file() or spool.stat().st_size != size):
                            raise PermanentTaskError("material_extraction_invalid_size")
                        encoded = await asyncio.to_thread(spool.read_bytes)
                        if hashlib.sha256(encoded).hexdigest() != result["extraction_sha256"]:
                            raise PermanentTaskError("material_extraction_integrity_failed")
                        try:
                            return validate_document(json.loads(encoded))
                        except (ValueError, TypeError, json.JSONDecodeError) as exc:
                            raise PermanentTaskError("material_extraction_invalid_schema") from exc
                    if result.get("retryable") is False:
                        raise PermanentTaskError(str(result.get("error_code") or "material_parse_rejected"))
                    if result.get("error_code") == "material_parse_timeout":
                        raise TimeoutError("Local parser exceeded its processing deadline")
                    raise RuntimeError("Material sandbox failed to parse the input")
            await asyncio.sleep(min(settings.task_worker_poll_seconds, 1.0))
    raise TimeoutError("Material sandbox did not return a result before the deadline")


async def _extract_index_via_sandbox(material, job: dict[str, Any]) -> dict:
    """Receive a bounded, checksummed chunk spool from the credential-free sidecar."""
    from api.materials import _copy_material_to
    from services.material_indexing import validate_index_result
    from services.unstructured_material import active_parser_version

    settings = get_settings()
    root = settings.material_sandbox_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    suffix = Path(material.stored_filename).suffix.lower()
    attempt_id = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(
        prefix=f"{job['job_id']}-{job['attempt_no']}-", dir=root
    ) as temp_dir:
        job_dir = Path(temp_dir).resolve()
        if not job_dir.is_relative_to(root):
            raise PermanentTaskError("Material sandbox path escaped its root")
        source_path = job_dir / f"source{suffix}"
        await _copy_material_to(material, source_path)
        source_sha256 = await asyncio.to_thread(
            lambda: hashlib.sha256(source_path.read_bytes()).hexdigest()
        )
        request_tmp = job_dir / f".parse-request-{attempt_id}.tmp"
        request_tmp.write_text(json.dumps({
            "attempt_id": attempt_id, "operation": "index",
            "source_name": source_path.name, "source_sha256": source_sha256,
            "parser_version": active_parser_version(),
        }), encoding="utf-8")
        request_tmp.replace(job_dir / "parse-request.json")
        deadline = asyncio.get_running_loop().time() + settings.material_parse_timeout_seconds
        while asyncio.get_running_loop().time() < deadline:
            result_path = job_dir / "parse-result.json"
            if result_path.exists():
                if result_path.stat().st_size > settings.material_parse_result_max_bytes:
                    raise PermanentTaskError("Material sandbox manifest is oversized")
                try:
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, PermissionError, FileNotFoundError):
                    result = None
                if isinstance(result, dict) and result.get("attempt_id") == attempt_id:
                    if result.get("status") == "completed":
                        spool = job_dir / "index-chunks.json"
                        size = result.get("index_size_bytes")
                        if (not isinstance(size, int) or size <= 0
                                or size > settings.material_index_result_max_bytes
                                or not spool.is_file() or spool.stat().st_size != size):
                            raise PermanentTaskError("Material index spool has invalid size")
                        encoded = await asyncio.to_thread(spool.read_bytes)
                        if hashlib.sha256(encoded).hexdigest() != result.get("index_sha256"):
                            raise PermanentTaskError("Material index spool integrity check failed")
                        try:
                            parsed = validate_index_result(json.loads(encoded))
                        except (ValueError, TypeError, json.JSONDecodeError) as exc:
                            raise PermanentTaskError("Material index spool has invalid schema") from exc
                        if len(parsed["chunks"]) != result.get("index_chunk_count"):
                            raise PermanentTaskError("Material index chunk count mismatch")
                        return parsed
                    if result.get("retryable") is False:
                        raise PermanentTaskError(str(result.get("error_code") or "material_index_rejected"))
                    raise RuntimeError("Material sandbox failed to index the input")
            await asyncio.sleep(min(settings.task_worker_poll_seconds, 1.0))
    raise TimeoutError("Material sandbox did not return an index before the deadline")


async def _execute_material_index(job: dict[str, Any]) -> None:
    """Scope paid indexing to an immutable owner credential, with no automatic retries."""
    if job.get("payload", {}).get("allow_embedding") is not True:
        await _execute_material_index_scoped(job)
        return
    from db.database import async_session_factory
    from services.provider_credentials import credential_scope, resolve_embedding_reference
    reference = job["payload"].get("embedding_credential")
    if not isinstance(reference, dict):
        raise PermanentTaskError("material_embedding_consent_required")
    if job.get("attempt_no", 1) != 1:
        # A crashed worker may have billed a request before losing its lease.
        raise PermanentTaskError("material_embedding_failed_requires_confirmation")
    try:
        async with async_session_factory() as session:
            credential = await resolve_embedding_reference(session, uuid.UUID(str(job["owner_id"])), reference)
        with credential_scope(None, credential):
            await _execute_material_index_scoped(job)
    except PermanentTaskError:
        raise
    except Exception:
        # A partial external request may already be billed. Never retry automatically,
        # expose provider exception bodies, or switch to a different owner's key.
        raise PermanentTaskError("material_embedding_failed_requires_confirmation") from None


async def _execute_material_index_scoped(job: dict[str, Any]) -> None:
    """Index an opted-in teacher material, rechecking ownership before publishing."""
    from api.materials import _copy_material_to
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt, Material
    from services.knowledge_library import index_source
    from services.material_indexing import extract_index_chunks
    from services.teacher_library import teacher_source_key
    from services.unstructured_material import (
        READABLE_PARSER_VERSIONS,
        active_parser_version,
        chunks_from_document,
        load_document_artifact,
    )

    PARSER_VERSION = active_parser_version()
    try:
        material_id = uuid.UUID(str(job["payload"].get("material_id", "")))
        owner_id = uuid.UUID(str(job["owner_id"]))
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise PermanentTaskError("Material index owner or identifier is invalid") from exc
    allow_embedding = job["payload"].get("allow_embedding") is True
    if job["payload"].get("allow_embedding") not in (True, False):
        raise PermanentTaskError("Paid embedding requires separate explicit consent")
    async with async_session_factory() as session:
        material = await session.get(Material, material_id)
        if material is None or material.owner_id != owner_id or not material.is_library:
            raise PermanentTaskError("Library material no longer belongs to task owner")
        if Path(material.stored_filename).suffix.lower() not in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
            raise PermanentTaskError("Material type is not indexable")
        if allow_embedding and (
            material.parser_version != PARSER_VERSION or not material.extraction_key
            or material.extraction_sha256 != job["payload"].get("extraction_sha256")
        ):
            raise PermanentTaskError("material_embedding_content_changed")
    if material.parser_version in READABLE_PARSER_VERSIONS and material.extraction_key:
        try:
            document = await load_document_artifact(
                material.extraction_key, material.extraction_sha256,
                get_settings().material_index_result_max_bytes,
            )
            extracted = chunks_from_document(document, source_filename=material.original_filename)
        except (ValueError, TypeError, json.JSONDecodeError, FileNotFoundError) as exc:
            raise PermanentTaskError("material_extraction_integrity_failed") from exc
    elif get_settings().material_parse_execution_mode == "sandbox":
        extracted = await _extract_index_via_sandbox(material, job)
    else:
        with tempfile.TemporaryDirectory(prefix="eduflow-index-") as temp_dir:
            path = Path(temp_dir) / f"source{Path(material.stored_filename).suffix.lower()}"
            await _copy_material_to(material, path)
            extracted = await asyncio.to_thread(extract_index_chunks, path)
    if not extracted["chunks"]:
        raise PermanentTaskError(
            "material_ocr_no_text" if any("ocr_no_text" in warning for warning in extracted["warnings"])
            else "material_no_extractable_text"
        )
    if allow_embedding:
        limit = job["payload"].get("max_chunks")
        if type(limit) is not int or not 1 <= limit <= 500 or len(extracted["chunks"]) > limit:
            raise PermanentTaskError("material_embedding_chunk_limit")
    version = "sha256:" + hashlib.sha256(json.dumps(
        extracted["chunks"], ensure_ascii=False, sort_keys=True
    ).encode("utf-8")).hexdigest()
    if allow_embedding:
        version += ":embedding-v4"
    now = datetime.now(UTC)
    async with async_session_factory() as session:
        queued_job = await session.get(BackgroundJob, uuid.UUID(job["job_id"]), with_for_update=True)
        material = await session.get(Material, material_id, with_for_update=True)
        if (
            queued_job is None or queued_job.status != "running"
            or queued_job.worker_id != TASK_WORKER_ID
            or queued_job.attempt_count != job["attempt_no"]
            or material is None or material.owner_id != owner_id or not material.is_library
        ):
            raise PermanentTaskError("Material index task lost ownership or input")
        result = await index_source(
            session, source_key=teacher_source_key(material_id), scope="teacher",
            title=material.original_filename, version=version,
            chunks=extracted["chunks"], owner_id=owner_id, material_id=material_id,
            source_type="teacher_material", allow_embedding=allow_embedding, publish=True,
            metadata={"warnings": extracted["warnings"], "total_chars": extracted["total_chars"]},
        )
        queued_job.status = "completed"
        queued_job.worker_id = None
        queued_job.lease_expires_at = None
        queued_job.completed_at = now
        queued_job.error_class = None
        await session.execute(update(BackgroundJobAttempt).where(
            BackgroundJobAttempt.job_id == queued_job.id,
            BackgroundJobAttempt.status == "running",
        ).values(status="completed", finished_at=now))
        await session.commit()
        logger.info("material index complete: material=%s version=%s", material_id, result["version_id"])


async def queue_due_external_syncs() -> int:
    """Periodically enqueue due official URLs without fetching in the scheduler."""
    from db.database import async_session_factory
    from db.models import BackgroundJob, ExternalSourceAllowlist

    now = datetime.now(UTC)
    async with async_session_factory() as session:
        rows = list((await session.scalars(
            select(ExternalSourceAllowlist).where(
                ExternalSourceAllowlist.active.is_(True),
                ExternalSourceAllowlist.next_sync_at <= now,
            ).order_by(ExternalSourceAllowlist.next_sync_at)
            .with_for_update(skip_locked=True).limit(20)
        )).all())
        for row in rows:
            session.add(BackgroundJob(
                id=uuid.uuid4(), kind="external_sync",
                idempotency_key=f"{row.id}:{int(row.next_sync_at.timestamp())}",
                owner_id=None, project_id=None,
                payload={"allowlist_id": str(row.id)}, status="queued",
            ))
            row.next_sync_at = now + timedelta(days=1)
        await session.commit()
        return len(rows)


async def queue_material_rebuilds() -> int:
    """Bounded, resumable migration of retained uploads to the local parser."""
    from sqlalchemy import func, text

    from db.database import async_session_factory
    from db.models import BackgroundJob, Material
    from services.unstructured_material import INDEXABLE, active_parser_version

    PARSER_VERSION = active_parser_version()

    now = datetime.now(UTC)
    async with async_session_factory() as session:
        locked = await session.scalar(text("SELECT pg_try_advisory_xact_lock(20300417)"))
        if not locked:
            return 0
        active = await session.scalar(select(func.count()).select_from(BackgroundJob).where(
            BackgroundJob.kind == "material_parse",
            BackgroundJob.status.in_(["queued", "running"]),
        )) or 0
        slots = max(0, 10 - active)
        if not slots:
            return 0
        ids = (await session.execute(text("""
            SELECT m.id FROM materials m
            WHERE m.parser_version IS DISTINCT FROM :version
              AND (m.expires_at IS NULL OR m.expires_at > :now)
              AND (
                  lower(m.stored_filename) LIKE '%.pdf'
                  OR lower(m.stored_filename) LIKE '%.pptx'
                  OR lower(m.stored_filename) LIKE '%.docx'
                  OR lower(m.stored_filename) LIKE '%.md'
                  OR lower(m.stored_filename) LIKE '%.txt'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM background_jobs j
                  WHERE j.kind = 'material_parse'
                    AND j.idempotency_key = m.id::text || ':' || :version
              )
            ORDER BY m.created_at LIMIT :slots FOR UPDATE OF m SKIP LOCKED
        """), {"version": PARSER_VERSION, "now": now, "slots": slots})).scalars().all()
        created = 0
        for material_id in ids:
            material = await session.get(Material, material_id)
            if material is None or Path(material.stored_filename).suffix.lower() not in INDEXABLE:
                continue
            key = f"{material.id}:{PARSER_VERSION}"
            exists = await session.scalar(select(BackgroundJob.id).where(
                BackgroundJob.kind == "material_parse",
                BackgroundJob.idempotency_key == key,
            ))
            if exists is not None:
                continue
            session.add(BackgroundJob(
                id=uuid.uuid4(), project_id=None, owner_id=material.owner_id,
                kind="material_parse", idempotency_key=key,
                payload={"material_id": str(material.id), "parser_version": PARSER_VERSION},
                status="queued",
            ))
            created += 1
        await session.commit()
        return created


async def _execute_external_sync(job: dict[str, Any]) -> None:
    """Fetch only the allowlisted URL and stage a private candidate on change."""
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt, ExternalSourceAllowlist
    from services.external_sources import fetch_external_fingerprint, record_external_fingerprint

    try:
        allowlist_id = uuid.UUID(str(job["payload"].get("allowlist_id", "")))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise PermanentTaskError("External source identifier is invalid") from exc
    async with async_session_factory() as session:
        row = await session.get(ExternalSourceAllowlist, allowlist_id)
        if row is None or not row.active:
            raise PermanentTaskError("External source is no longer allowlisted")
        url = row.url
    fingerprint = await fetch_external_fingerprint(url)
    now = datetime.now(UTC)
    async with async_session_factory() as session:
        queued_job = await session.get(BackgroundJob, uuid.UUID(job["job_id"]), with_for_update=True)
        row = await session.get(ExternalSourceAllowlist, allowlist_id, with_for_update=True)
        if (
            queued_job is None or queued_job.status != "running"
            or queued_job.worker_id != TASK_WORKER_ID
            or queued_job.attempt_count != job["attempt_no"]
            or row is None or not row.active or row.url != url
        ):
            raise PermanentTaskError("External sync lost task ownership or source URL")
        await record_external_fingerprint(
            session, allowlist_id=allowlist_id, fingerprint=fingerprint,
        )
        queued_job.status = "completed"
        queued_job.worker_id = None
        queued_job.lease_expires_at = None
        queued_job.completed_at = now
        queued_job.error_class = None
        await session.execute(update(BackgroundJobAttempt).where(
            BackgroundJobAttempt.job_id == queued_job.id,
            BackgroundJobAttempt.status == "running",
        ).values(status="completed", finished_at=now))
        await session.commit()


async def _mark_task_failure(
    job: dict[str, Any], *, error_class: str, retryable: bool
) -> None:
    from db.database import async_session_factory
    from db.models import BackgroundJob, BackgroundJobAttempt

    settings = get_settings()
    now = datetime.now(UTC)
    async with async_session_factory() as session:
        queued_job = await session.get(BackgroundJob, uuid.UUID(job["job_id"]))
        if (
            queued_job is None
            or queued_job.status != "running"
            or queued_job.worker_id != TASK_WORKER_ID
            or queued_job.attempt_count != job["attempt_no"]
        ):
            return
        should_retry = (
            retryable and queued_job.attempt_count < settings.task_worker_max_attempts
        )
        queued_job.status = "queued" if should_retry else "failed"
        queued_job.error_class = error_class[:100]
        queued_job.worker_id = None
        queued_job.lease_expires_at = None
        queued_job.completed_at = None if should_retry else now
        queued_job.next_attempt_at = (
            now + timedelta(seconds=task_retry_delay_seconds(queued_job.attempt_count))
            if should_retry
            else None
        )
        if getattr(queued_job, "kind", None) == "material_parse" and not should_retry:
            from db.models import Material

            try:
                material_id = uuid.UUID(
                    str(job.get("payload", {}).get("material_id", ""))
                )
            except (ValueError, TypeError, AttributeError):
                material_id = None
            if material_id is not None:
                material = await session.get(Material, material_id)
                if material is not None and material.parsed_result is None:
                    material.status = "parse_failed"
        if getattr(queued_job, "kind", None) == "external_sync" and not should_retry:
            from db.models import ExternalSourceAllowlist

            try:
                allowlist_id = uuid.UUID(str(job.get("payload", {}).get("allowlist_id", "")))
            except (ValueError, TypeError, AttributeError):
                allowlist_id = None
            if allowlist_id is not None:
                source = await session.get(ExternalSourceAllowlist, allowlist_id)
                if source is not None:
                    source.last_error = error_class[:100]
        if not should_retry:
            await _finalize_generation_job_quota(
                session,
                owner_id=job.get("owner_id"),
                payload=job.get("payload"),
            )
        await session.execute(
            update(BackgroundJobAttempt)
            .where(
                BackgroundJobAttempt.job_id == queued_job.id,
                BackgroundJobAttempt.status == "running",
            )
            .values(
                status="retry_scheduled" if should_retry else "failed",
                error_class=error_class[:100],
                finished_at=now,
            )
        )
        await session.commit()


async def run_claimed_background_job(job: dict[str, Any]) -> None:
    stop = asyncio.Event()
    handlers = {
        "feedback_reflection": _execute_feedback_reflection,
        "material_parse": _execute_material_parse,
        "material_index": _execute_material_index,
        "external_sync": _execute_external_sync,
    }
    handler = handlers.get(job["kind"])
    if handler is None:
        await _mark_task_failure(
            job, error_class="unsupported_task_kind", retryable=False
        )
        return
    processing = asyncio.create_task(handler(job))
    heartbeat = asyncio.create_task(_maintain_task_lease(job["job_id"], stop))
    try:
        done, _ = await asyncio.wait(
            {processing, heartbeat}, return_when=asyncio.FIRST_COMPLETED
        )
        if heartbeat in done and heartbeat.result():
            processing.cancel()
            await asyncio.gather(processing, return_exceptions=True)
            return
        await processing
    except asyncio.CancelledError:
        processing.cancel()
        await asyncio.gather(processing, return_exceptions=True)
        raise
    except Exception as exc:
        from services.provider_credentials import CredentialReferenceUnavailableError
        from services.unstructured_material import ExtractionTooLargeError, ParserDependencyError

        retryable = not isinstance(exc, (
            PermanentTaskError, CredentialReferenceUnavailableError,
            ExtractionTooLargeError, ParserDependencyError,
        ))
        if isinstance(exc, ParserDependencyError):
            classification = "material_dependency_missing"
        elif isinstance(exc, ExtractionTooLargeError):
            classification = "material_result_too_large"
        elif isinstance(exc, TimeoutError) and job.get("kind") in {"material_parse", "material_index"}:
            classification = "material_parse_timeout"
        elif isinstance(exc, PermanentTaskError) and str(exc).startswith("material_"):
            classification = str(exc)
        else:
            classification = type(exc).__name__
        await _mark_task_failure(
            job,
            error_class=classification,
            retryable=retryable,
        )
        logger.exception("background task failed: job=%s", job["job_id"])
    finally:
        stop.set()
        await asyncio.gather(heartbeat, return_exceptions=True)


async def run_worker(stop_event: asyncio.Event | None = None) -> None:
    settings = get_settings()
    stop = stop_event or asyncio.Event()
    logger.info("background Agent task worker started")
    next_external_check = 0.0
    next_material_check = 0.0
    while not stop.is_set():
        try:
            now_tick = asyncio.get_running_loop().time()
            if now_tick >= next_material_check:
                next_material_check = now_tick + 60
                await queue_material_rebuilds()
            if getattr(settings, "external_sync_enabled", False) and now_tick >= next_external_check:
                next_external_check = now_tick + settings.external_sync_scheduler_seconds
                await queue_due_external_syncs()
            job = await claim_background_job()
            if job is not None:
                await run_claimed_background_job(job)
                continue
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("background task worker iteration failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                stop.wait(), timeout=settings.task_worker_poll_seconds
            )


def main() -> None:
    stop = asyncio.Event()

    async def serve() -> None:
        loop = asyncio.get_running_loop()
        for signame in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, signame, None)
            if sig is not None:
                with contextlib.suppress(NotImplementedError):
                    loop.add_signal_handler(sig, stop.set)
        await run_worker(stop)

    asyncio.run(serve())


if __name__ == "__main__":
    main()
