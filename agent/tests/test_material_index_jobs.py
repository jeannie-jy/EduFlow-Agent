"""Consent, owner scope, and durable index job contracts."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException


def _material(owner_id, *, library=True, suffix=".md"):
    return SimpleNamespace(
        id=uuid.uuid4(), owner_id=owner_id, is_library=library,
        stored_filename="source" + suffix, original_filename="课程" + suffix,
    )


@pytest.mark.asyncio
async def test_index_queue_requires_owner_and_opt_in_and_never_embeds():
    from api.materials import queue_material_index
    from db.models import BackgroundJob

    owner = SimpleNamespace(id=uuid.uuid4(), role="teacher")
    material = _material(owner.id)
    session = MagicMock()
    session.get = AsyncMock(return_value=material)
    session.scalar = AsyncMock(return_value=None)
    session.flush = AsyncMock()

    result = await queue_material_index(str(material.id), session, owner, owner)
    job = session.add.call_args.args[0]
    assert isinstance(job, BackgroundJob)
    assert job.kind == "material_index"
    assert job.owner_id == owner.id
    assert job.payload == {"material_id": str(material.id), "allow_embedding": False}
    assert result["status"] == "queued"

    session.add.reset_mock()
    material.owner_id = uuid.uuid4()
    with pytest.raises(HTTPException) as denied:
        await queue_material_index(str(material.id), session, owner, owner)
    assert denied.value.status_code == 404
    session.add.assert_not_called()

    material.owner_id = owner.id
    material.is_library = False
    with pytest.raises(HTTPException) as not_opted_in:
        await queue_material_index(str(material.id), session, owner, owner)
    assert not_opted_in.value.status_code == 404


@pytest.mark.asyncio
async def test_index_retry_only_resets_failed_owned_job():
    from api.materials import retry_material_index
    from db.models import BackgroundJob

    owner = SimpleNamespace(id=uuid.uuid4(), role="teacher")
    material = _material(owner.id)
    job = SimpleNamespace(
        id=uuid.uuid4(), status="failed", attempt_count=3,
        error_class="material_ocr_required", completed_at=object(), next_attempt_at=object(),
    )
    session = MagicMock()
    session.get = AsyncMock(return_value=material)
    session.scalar = AsyncMock(return_value=job)
    session.flush = AsyncMock()
    result = await retry_material_index(str(material.id), session, owner, owner)
    assert result["status"] == "queued"
    retry = session.add.call_args.args[0]
    assert isinstance(retry, BackgroundJob)
    assert retry.id != job.id and retry.payload["allow_embedding"] is False
    assert job.status == "failed" and job.attempt_count == 3
    assert job.error_class == "material_ocr_required"
    job.status = "running"
    with pytest.raises(HTTPException) as conflict:
        await retry_material_index(str(material.id), session, owner, owner)
    assert conflict.value.status_code == 409


@pytest.mark.asyncio
async def test_worker_rejects_paid_or_changed_owner_before_copy():
    from services.task_worker import PermanentTaskError, _execute_material_index

    owner_id = uuid.uuid4()
    material = _material(uuid.uuid4())
    session = MagicMock()
    session.get = AsyncMock(return_value=material)
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=session)
    context.__aexit__ = AsyncMock(return_value=None)
    job = {
        "job_id": str(uuid.uuid4()), "owner_id": str(owner_id), "attempt_no": 1,
        "payload": {"material_id": str(material.id), "allow_embedding": False},
    }
    with patch("db.database.async_session_factory", return_value=context), patch(
        "api.materials._copy_material_to", new_callable=AsyncMock
    ) as copier:
        with pytest.raises(PermanentTaskError, match="no longer belongs"):
            await _execute_material_index(job)
        copier.assert_not_awaited()
        job["payload"]["allow_embedding"] = True
        with pytest.raises(PermanentTaskError, match="consent_required"):
            await _execute_material_index(job)
        copier.assert_not_awaited()


@pytest.mark.asyncio
async def test_selected_material_generation_requires_explicit_model_processing_consent():
    from api.generate import _ensure_material_processing_consent

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    owner = SimpleNamespace(id=uuid.uuid4())
    with pytest.raises(HTTPException) as missing_toggle:
        await _ensure_material_processing_consent(
            session, owner, {"knowledge_scope": "selected_materials"},
        )
    assert missing_toggle.value.status_code == 428
    with pytest.raises(HTTPException) as missing_record:
        await _ensure_material_processing_consent(
            session, owner,
            {"knowledge_scope": "selected_materials", "allow_material_model_processing": True},
        )
    assert missing_record.value.status_code == 428
    session.scalar = AsyncMock(return_value=object())
    await _ensure_material_processing_consent(
        session, owner,
        {"knowledge_scope": "selected_materials", "allow_material_model_processing": True},
    )


@pytest.mark.asyncio
async def test_embedding_requires_separate_consent_and_pins_no_plaintext_credentials():
    from api.materials import MaterialEmbeddingRequest, queue_material_embedding
    from services.unstructured_material import PARSER_VERSION
    owner = SimpleNamespace(id=uuid.uuid4())
    material = _material(owner.id)
    material.parser_version = PARSER_VERSION
    material.extraction_key = "cache"
    material.extraction_sha256 = "a" * 64
    credential = SimpleNamespace(id=uuid.uuid4(), version=2, model="text-embedding-v4", api_key="must-not-persist")
    session = MagicMock()
    session.get = AsyncMock(return_value=material)
    session.scalar = AsyncMock(return_value=None)
    session.flush = AsyncMock()
    settings = SimpleNamespace(knowledge_embedding_model="text-embedding-v4", embedding_dimension=1024)
    with patch("api.materials.get_settings", return_value=settings), patch(
        "services.provider_credentials.selected_provider_credential", new=AsyncMock(return_value=credential)
    ) as selected, patch("api.materials.record_audit"):
        with pytest.raises(HTTPException) as denied:
            await queue_material_embedding(str(material.id), MaterialEmbeddingRequest(), session, owner, owner)
        assert denied.value.status_code == 422
        selected.assert_not_awaited()
        session.add.assert_not_called()
        await queue_material_embedding(str(material.id), MaterialEmbeddingRequest(consent=True), session, owner, owner)
        job = session.add.call_args.args[0]
        assert job.payload["embedding_credential"] == {"id": str(credential.id), "version": 2}
        assert job.payload["extraction_sha256"] == material.extraction_sha256
        assert job.payload["max_chunks"] == 128
        assert "must-not-persist" not in str(job.payload)
        session.add.reset_mock()
        session.scalar.return_value = job
        await queue_material_embedding(str(material.id), MaterialEmbeddingRequest(consent=True), session, owner, owner)
        session.add.assert_not_called()
        material.owner_id = uuid.uuid4()
        with pytest.raises(HTTPException) as denied:
            await queue_material_embedding(str(material.id), MaterialEmbeddingRequest(consent=True), session, owner, owner)
        assert denied.value.status_code == 404


@pytest.mark.asyncio
async def test_paid_worker_uses_pinned_embedding_only_and_never_retries_provider_errors():
    from contextlib import asynccontextmanager

    from services.provider_credentials import (
        current_embedding_credential,
        current_generation_credential,
    )
    from services.task_worker import PermanentTaskError, _execute_material_index
    credential = object()
    @asynccontextmanager
    async def factory():
        yield MagicMock()
    job = {"owner_id": str(uuid.uuid4()), "payload": {
        "allow_embedding": True, "embedding_credential": {"id": str(uuid.uuid4()), "version": 1}}}
    async def run(_):
        assert current_embedding_credential() is credential
        assert current_generation_credential() is None
        raise RuntimeError("provider body with secrets")
    with patch("db.database.async_session_factory", factory), patch(
        "services.provider_credentials.resolve_embedding_reference", new=AsyncMock(return_value=credential)
    ), patch("services.task_worker._execute_material_index_scoped", new=run):
        with pytest.raises(PermanentTaskError, match="requires_confirmation") as failure:
            await _execute_material_index(job)
        assert "secrets" not in str(failure.value)
        assert current_embedding_credential() is None


@pytest.mark.asyncio
async def test_paid_job_lease_recovery_never_reissues_billable_calls():
    from services.task_worker import PermanentTaskError, _execute_material_index
    job = {"attempt_no": 2, "payload": {"allow_embedding": True,
           "embedding_credential": {"id": str(uuid.uuid4()), "version": 1}}}
    with patch("services.provider_credentials.resolve_embedding_reference", new_callable=AsyncMock) as resolve:
        with pytest.raises(PermanentTaskError, match="requires_confirmation"):
            await _execute_material_index(job)
        resolve.assert_not_awaited()


def test_embedding_request_limits_are_bounded():
    from pydantic import ValidationError

    from api.materials import MaterialEmbeddingRequest
    for limit in (0, 501):
        with pytest.raises(ValidationError):
            MaterialEmbeddingRequest(consent=True, max_chunks=limit)


@pytest.mark.asyncio
async def test_embedding_reference_filters_owner_purpose_version_and_revocation():
    from services.provider_credentials import (
        CredentialReferenceUnavailableError,
        resolve_embedding_reference,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    owner_id, credential_id = uuid.uuid4(), uuid.uuid4()
    with patch("services.provider_credentials.decrypt_api_key", new_callable=AsyncMock) as decrypt:
        with pytest.raises(CredentialReferenceUnavailableError):
            await resolve_embedding_reference(session, owner_id, {"id": str(credential_id), "version": 7})
        query = session.scalar.call_args.args[0]
        params = query.compile().params
        assert owner_id in params.values() and credential_id in params.values()
        assert "embedding" in params.values() and 7 in params.values()
        assert ["unverified", "valid"] in params.values()
        decrypt.assert_not_awaited()


@pytest.mark.asyncio
async def test_paid_worker_rejects_changed_document_before_extraction_or_provider_call():
    from contextlib import asynccontextmanager

    from services.task_worker import PermanentTaskError, _execute_material_index_scoped
    owner_id = uuid.uuid4()
    material = _material(owner_id)
    material.parser_version = "unstructured-v1"
    material.extraction_key = "cache"
    material.extraction_sha256 = "changed"
    session = MagicMock()
    session.get = AsyncMock(return_value=material)
    @asynccontextmanager
    async def factory():
        yield session
    job = {"owner_id": str(owner_id), "payload": {"material_id": str(material.id),
           "allow_embedding": True, "extraction_sha256": "consented"}}
    with patch("db.database.async_session_factory", factory), patch(
        "services.unstructured_material.load_document_artifact", new_callable=AsyncMock
    ) as load:
        with pytest.raises(PermanentTaskError, match="content_changed"):
            await _execute_material_index_scoped(job)
        load.assert_not_awaited()
