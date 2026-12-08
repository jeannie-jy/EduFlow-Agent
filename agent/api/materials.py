"""素材 API 路由。

POST   /api/materials/upload                      上传课件文件
POST   /api/materials/{id}/parse                  解析为结构化内容
GET    /api/materials/{id}/preview                预览解析结果
"""

from __future__ import annotations

import asyncio
import io
import logging
import shutil
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from db.database import get_session
from db.models import Material, User
from services.artifact_store import get_artifact_store
from services.audit import record_audit

from .auth import get_current_user, is_admin, require_editor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/materials", tags=["materials"])


class MaterialEmbeddingRequest(BaseModel):
    consent: bool = False
    max_chunks: int = Field(default=128, ge=1, le=500)


@router.post("/{material_id}/embedding", status_code=202)
async def queue_material_embedding(
    material_id: str, request: MaterialEmbeddingRequest,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    """Explicit opt-in: send only this owned cached document to the selected model."""
    from sqlalchemy import select

    from db.models import BackgroundJob
    from services.knowledge_library import INDEX_EMBEDDING_MODEL
    from services.provider_credentials import selected_provider_credential
    from services.unstructured_material import active_parser_version

    PARSER_VERSION = active_parser_version()

    owner_id = _require_library_owner(current_user)
    material = await session.get(Material, _material_uuid(material_id), with_for_update=True)
    if material is None or material.owner_id != owner_id or not material.is_library:
        raise HTTPException(status_code=404, detail="Library material not found")
    if not request.consent:
        raise HTTPException(status_code=422, detail="请明确授权发送资料到 Embedding 服务并承担可能的费用")
    if material.parser_version != PARSER_VERSION or not material.extraction_key:
        raise HTTPException(status_code=409, detail="请先完成新版资料解析")
    credential = await selected_provider_credential(session, owner_id, "embedding")
    settings = get_settings()
    if (credential is None or credential.model != INDEX_EMBEDDING_MODEL
            or settings.knowledge_embedding_model != INDEX_EMBEDDING_MODEL
            or settings.embedding_dimension != 1024):
        raise HTTPException(status_code=422, detail="请在模型接入启用 text-embedding-v4（1024 维）")
    reference = {"id": str(credential.id), "version": credential.version}
    key = f"{material_id}:embedding:{material.extraction_sha256}:{credential.id}:{credential.version}"
    existing = await session.scalar(select(BackgroundJob).where(
        BackgroundJob.owner_id == owner_id, BackgroundJob.kind == "material_index",
        BackgroundJob.idempotency_key.startswith(key),
    ).order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()))
    if existing is not None and existing.status in {"failed", "cancelled"}:
        key += f":retry:{uuid.uuid4().hex}"
        existing = None
    if existing is None:
        existing = BackgroundJob(
            id=uuid.uuid4(), owner_id=owner_id, project_id=None,
            kind="material_index", idempotency_key=key, status="queued",
            payload={"material_id": material_id, "allow_embedding": True,
                     "embedding_credential": reference,
                     "extraction_sha256": material.extraction_sha256,
                     "max_chunks": request.max_chunks},
        )
        session.add(existing)
        record_audit(session, action="material.embedding_consented", resource_type="material",
                     resource_id=material_id, actor_id=owner_id,
                     details={"job_id": str(existing.id), "model": INDEX_EMBEDDING_MODEL,
                              "max_chunks": request.max_chunks})
        await session.flush()
    return {"id": material_id, "status": existing.status, "job_id": str(existing.id),
            "status_url": f"/api/background-jobs/{existing.id}"}

# 文件类型白名单（扩展名 → MIME）
ALLOWED_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".py": "text/x-python",
    ".c": "text/x-csrc",
    ".java": "text/x-java-source",
    ".cpp": "text/x-c++src",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_PPTX_MEMBERS = 5_000
MAX_PPTX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_PPTX_COMPRESSION_RATIO = 200


def _require_library_owner(user: User | None) -> uuid.UUID:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required for material library")
    return user.id


def _material_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc


@router.get("/library")
async def list_teacher_library(
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> dict:
    """List only the signed-in owner's persistent materials."""
    from sqlalchemy import text

    from services.unstructured_material import active_parser_version

    PARSER_VERSION = active_parser_version()

    owner_id = _require_library_owner(current_user)
    rows = (await session.execute(text("""
        SELECT m.id, m.original_filename, m.status AS parse_status, m.parser_version,
               m.size_bytes, s.status AS source_status, j.status AS job_status,
               j.error_class AS index_error, p.status AS rebuild_status,
               p.error_class AS rebuild_error
        FROM materials m
        JOIN knowledge_sources s ON s.material_id = m.id
            AND s.owner_id = :owner_id AND s.scope = 'teacher'
        LEFT JOIN LATERAL (
            SELECT status, error_class FROM background_jobs
            WHERE kind = 'material_index' AND owner_id = :owner_id
              AND payload ->> 'material_id' = m.id::text
            ORDER BY created_at DESC, id DESC LIMIT 1
        ) j ON true
        LEFT JOIN LATERAL (
            SELECT status, error_class FROM background_jobs
            WHERE kind = 'material_parse' AND owner_id = :owner_id
              AND payload ->> 'material_id' = m.id::text
              AND payload ->> 'parser_version' = :parser_version
            ORDER BY created_at DESC, id DESC LIMIT 1
        ) p ON true
        WHERE m.owner_id = :owner_id AND m.is_library
        ORDER BY m.created_at DESC
    """), {"owner_id": owner_id, "parser_version": PARSER_VERSION})).mappings().all()
    return {"items": [
        {
            "id": str(row["id"]), "filename": row["original_filename"],
            "parse_status": row["parse_status"],
            "index_status": row["source_status"], "size_bytes": row["size_bytes"],
            "job_status": row["job_status"], "index_error": row["index_error"],
            "parser_version": row["parser_version"],
            "rebuild_status": row["rebuild_status"], "rebuild_error": row["rebuild_error"],
        }
        for row in rows
    ]}


@router.get("/projects/{project_id}")
async def list_project_library_materials(
    project_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> dict:
    """List only persistent materials selected for the owner's project."""
    from services.teacher_library import list_project_materials

    owner_id = _require_library_owner(current_user)
    try:
        items = await list_project_materials(
            session, project_id=_material_uuid(project_id), owner_id=owner_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    return {"items": items}


@router.post("/{material_id}/library")
async def add_material_to_library(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    """Opt an owned upload into retention and reuse, but do not index it yet."""
    from services.teacher_library import enable_library_material

    owner_id = _require_library_owner(current_user)
    try:
        result = await enable_library_material(
            session, material_id=_material_uuid(material_id), owner_id=owner_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    record_audit(
        session, action="material.library_enabled", resource_type="material",
        resource_id=material_id, actor_id=owner_id,
    )
    return {**result, "index_status": "draft"}


@router.put("/{material_id}/projects/{project_id}")
async def attach_library_material(
    material_id: str,
    project_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    """Make a persistent material source available to one owned project."""
    from services.teacher_library import attach_material_to_project

    owner_id = _require_library_owner(current_user)
    try:
        source_id = await attach_material_to_project(
            session, project_id=_material_uuid(project_id),
            material_id=_material_uuid(material_id), owner_id=owner_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Project or library material not found") from exc
    record_audit(
        session, action="material.project_attached", resource_type="material",
        resource_id=material_id, actor_id=owner_id,
        details={"project_id": project_id},
    )
    return {"material_id": material_id, "project_id": project_id, "source_id": str(source_id)}


@router.delete("/{material_id}/projects/{project_id}", status_code=204)
async def detach_library_material(
    material_id: str,
    project_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> None:
    """Remove one project authorization; other projects remain linked."""
    from services.teacher_library import detach_material_from_project

    owner_id = _require_library_owner(current_user)
    await detach_material_from_project(
        session, project_id=_material_uuid(project_id),
        material_id=_material_uuid(material_id), owner_id=owner_id,
    )
    record_audit(
        session, action="material.project_detached", resource_type="material",
        resource_id=material_id, actor_id=owner_id,
        details={"project_id": project_id},
    )


@router.get("")
async def list_materials(
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> dict:
    """列出当前用户可选入项目的课件材料，不返回材料正文。"""
    from sqlalchemy import select

    query = select(Material).order_by(Material.created_at.desc())
    if current_user is None:
        # Keep anonymous local-development materials isolated from accounts.
        query = query.where(Material.owner_id.is_(None))
    else:
        query = query.where(Material.owner_id == current_user.id)

    rows = list((await session.scalars(query)).all())
    return {
        "items": [
            {
                "id": str(row.id),
                "filename": row.original_filename,
                "type": Path(row.stored_filename).suffix.lower().lstrip("."),
                "size_bytes": row.size_bytes,
                "status": row.status,
                "is_library": row.is_library,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }


@router.post("/upload", status_code=201)
async def upload_material(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    """上传课件文件。

    支持: PDF, PPTX, DOCX, Markdown, TXT, Python/C/Java/C++ 代码。
    最大: 50 MB。
    """
    settings = get_settings()

    # 文件名安全检查
    original_name = file.filename or "unknown"
    suffix = Path(original_name).suffix.lower()

    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {suffix}。支持: {', '.join(ALLOWED_EXTENSIONS.keys())}",
        )

    # Read incrementally so an oversized request cannot be fully buffered first.
    contents = await _read_upload_bounded(file, settings.upload_max_size_bytes)
    if not _matches_file_signature(suffix, contents):
        raise HTTPException(
            status_code=400, detail="文件内容与扩展名不匹配或文件已损坏"
        )
    if current_user is not None:
        from services.quota import QuotaExceededError, ensure_material_capacity
        try:
            await ensure_material_capacity(
                session, user_id=current_user.id, incoming_bytes=len(contents)
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=413,
                detail={"error": {"code": "QUOTA_EXCEEDED", "message": "Material storage quota exceeded",
                        "details": {"resource": exc.resource, "limit": exc.limit}}},
            ) from exc

    material_id = uuid.uuid4()
    safe_filename = f"uploaded_{material_id.hex[:8]}{suffix}"
    storage_key = f"materials/{material_id}/source{suffix}"
    store = get_artifact_store()
    with tempfile.TemporaryDirectory(prefix="eduflow-material-") as temp_dir:
        file_path = Path(temp_dir) / safe_filename
        await asyncio.to_thread(file_path.write_bytes, contents)
        await store.put_file(storage_key, file_path, ALLOWED_EXTENSIONS[suffix])

    material = Material(
        id=material_id,
        owner_id=current_user.id if current_user is not None else None,
        original_filename=original_name[:500],
        stored_filename=safe_filename,
        storage_key=storage_key,
        media_type=ALLOWED_EXTENSIONS[suffix],
        size_bytes=len(contents),
        status="uploaded",
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.material_retention_days),
    )
    session.add(material)
    record_audit(
        session,
        action="material.upload",
        resource_type="material",
        resource_id=str(material_id),
        actor_id=current_user.id if current_user is not None else None,
        details={"size_bytes": len(contents), "media_type": ALLOWED_EXTENSIONS[suffix]},
    )
    try:
        await session.flush()
        await session.commit()
    except Exception:
        # Object stores are not transactional; compensate if metadata cannot persist.
        await session.rollback()
        try:
            await store.delete(storage_key)
        except Exception:
            logger.exception("material upload compensation failed: key=%s", storage_key)
        raise

    logger.info(
        "文件上传: id=%s | name=%s | size=%d | type=%s",
        material_id,
        original_name,
        len(contents),
        suffix,
    )

    return {
        "id": str(material_id),
        "filename": original_name,
        "type": suffix.lstrip("."),
        "size_bytes": len(contents),
    }


def parse_material_file(material_id: str) -> dict | None:
    """解析已上传素材文件，返回 {topics, raw_text}。找不到文件返回 None。

    供 parse 端点与生成流程复用（file_upload 素材接线）。
    """
    settings = get_settings()
    upload_dir = settings.upload_dir / material_id
    if not upload_dir.exists():
        return None

    files = list(upload_dir.glob("uploaded_*"))
    if not files:
        return None

    return _parse_material_path(files[0])


def _parse_material_path(file_path: Path) -> dict:
    """Parse one trusted local copy of an uploaded material."""
    suffix = file_path.suffix.lower()

    if suffix in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
        from services.unstructured_material import extract_document, preview_from_document

        return preview_from_document(extract_document(file_path))

    if suffix in (".py", ".c", ".java", ".cpp"):
        raw_text = file_path.read_text(encoding="utf-8")
    else:
        raise ValueError(f"Unsupported material format: {suffix}")

    return _validate_parsed_result({
        "topics": _extract_topics_from_text(raw_text), "raw_text": raw_text[:100000],
    })


def _validate_parsed_result(value: object) -> dict[str, object]:
    """Validate the credential-free parser result before database persistence."""
    if not isinstance(value, dict):
        raise ValueError("Material parse result must be an object")
    raw_text = value.get("raw_text")
    topics = value.get("topics")
    if not isinstance(raw_text, str) or len(raw_text) > 100_000:
        raise ValueError("Material raw text exceeds its schema boundary")
    if (
        not isinstance(topics, list)
        or len(topics) > 100
        or any(not isinstance(topic, str) or len(topic) > 200 for topic in topics)
    ):
        raise ValueError("Material topics exceed their schema boundary")
    return {"topics": topics, "raw_text": raw_text}


async def _copy_material_to(material: Material, destination: Path) -> None:
    """Materialize an object-store source, with a bounded legacy local fallback."""
    if material.storage_key:
        await get_artifact_store().get_file(material.storage_key, destination)
        return

    settings = get_settings()
    root = settings.upload_dir.resolve()
    legacy = (root / str(material.id) / material.stored_filename).resolve()
    if not legacy.is_relative_to(root) or not legacy.is_file():
        raise FileNotFoundError(str(material.id))
    await asyncio.to_thread(shutil.copy2, legacy, destination)


async def parse_material_record(material: Material, *, parser_version: str | None = None) -> dict:
    """Download a material to an isolated temp directory and parse off-loop."""
    suffix = Path(material.stored_filename).suffix.lower()
    with tempfile.TemporaryDirectory(prefix="eduflow-parse-") as temp_dir:
        local_path = Path(temp_dir) / f"source{suffix}"
        await _copy_material_to(material, local_path)
        if suffix in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
            from services.unstructured_material import extract_document

            return await asyncio.to_thread(extract_document, local_path, parser_version=parser_version)
        return await asyncio.to_thread(_parse_material_path, local_path)


@router.post("/{material_id}/parse", status_code=202)
async def parse_material(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    """Queue durable parsing; CPU-heavy parsing never runs in the API process."""
    from sqlalchemy import select

    from db.models import BackgroundJob

    material = await _authorize_material(material_id, current_user, session)
    if material is None:
        raise HTTPException(status_code=404, detail="Material not found")
    from services.unstructured_material import INDEXABLE, active_parser_version

    PARSER_VERSION = active_parser_version()

    indexable = Path(getattr(material, "stored_filename", "")).suffix.lower() in INDEXABLE
    if (material.status == "parsed" and material.parsed_result is not None
            and (not indexable or getattr(material, "parser_version", None) == PARSER_VERSION)):
        return {
            "id": material_id,
            "status": "done",
            "job_id": None,
            "status_url": None,
            "parsed_result": material.parsed_result,
        }

    parse_key = f"{material_id}:{PARSER_VERSION}" if indexable else material_id
    existing = await session.scalar(select(BackgroundJob).where(
        BackgroundJob.kind == "material_parse",
        BackgroundJob.owner_id == material.owner_id,
        BackgroundJob.payload["material_id"].as_string() == material_id,
        BackgroundJob.idempotency_key.like(f"{parse_key}%"),
    ).order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()))
    if existing is None:
        existing = BackgroundJob(
            id=uuid.uuid4(),
            project_id=None,
            owner_id=material.owner_id,
            kind="material_parse",
            idempotency_key=parse_key,
            payload={"material_id": material_id, "parser_version": PARSER_VERSION if indexable else None},
            status="queued",
        )
        session.add(existing)
        if material.parsed_result is None:
            material.status = "parse_queued"
        record_audit(
            session,
            action="material.parse_queued",
            resource_type="material",
            resource_id=material_id,
            actor_id=current_user.id if current_user is not None else None,
            details={"job_id": str(existing.id)},
        )
        await session.flush()
    elif (
        existing.status == "cancelled"
        and existing.attempt_count < get_settings().task_worker_max_attempts
    ):
        existing.status = "queued"
        existing.completed_at = None
        existing.error_class = None
        existing.next_attempt_at = None
        if material.parsed_result is None:
            material.status = "parse_queued"
    elif existing.status == "failed":
        existing = BackgroundJob(
            id=uuid.uuid4(), project_id=None, owner_id=material.owner_id,
            kind="material_parse", idempotency_key=f"{parse_key}:retry:{uuid.uuid4().hex}",
            payload={"material_id": material_id, "parser_version": PARSER_VERSION if indexable else None},
            status="queued",
        )
        session.add(existing)
        if material.parsed_result is None:
            material.status = "parse_queued"
        await session.flush()

    logger.info("文件解析已排队: material=%s | job=%s", material_id, existing.id)

    return {
        "id": material_id,
        "status": existing.status,
        "job_id": str(existing.id),
        "status_url": f"/api/background-jobs/{existing.id}",
        "parsed_result": None,
    }


@router.get("/{material_id}/parse")
async def get_material_parse_status(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> dict:
    from sqlalchemy import select

    from db.models import BackgroundJob
    from services.unstructured_material import active_parser_version

    PARSER_VERSION = active_parser_version()

    material = await _authorize_material(material_id, current_user, session)
    if material is None:
        raise HTTPException(status_code=404, detail="Material not found")
    query = select(BackgroundJob).where(
        BackgroundJob.kind == "material_parse",
        BackgroundJob.owner_id == material.owner_id,
        BackgroundJob.payload["material_id"].as_string() == material_id,
    )
    if Path(material.stored_filename).suffix.lower() in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
        query = query.where(BackgroundJob.payload["parser_version"].as_string() == PARSER_VERSION)
    job = await session.scalar(query.order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()))
    return {
        "id": material_id, "parser_version": material.parser_version,
        "status": job.status if job else "completed" if material.status == "parsed" else "not_started",
        "job_id": str(job.id) if job else None,
        "error_code": job.error_class if job and job.status == "failed" else None,
    }


@router.post("/{material_id}/index", status_code=202)
async def queue_material_index(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    """Explicit, free keyword-only indexing of an owned library material."""
    from sqlalchemy import select

    from db.models import BackgroundJob

    owner_id = _require_library_owner(current_user)
    material = await session.get(Material, _material_uuid(material_id), with_for_update=True)
    if material is None or material.owner_id != owner_id or not material.is_library:
        raise HTTPException(status_code=404, detail="Library material not found")
    if Path(material.stored_filename).suffix.lower() not in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
        raise HTTPException(status_code=422, detail="Material type is not indexable")
    existing = await session.scalar(select(BackgroundJob).where(
        BackgroundJob.kind == "material_index",
        BackgroundJob.owner_id == owner_id,
        BackgroundJob.payload["material_id"].as_string() == material_id,
    ).order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()))
    if existing is None:
        existing = BackgroundJob(
            id=uuid.uuid4(), project_id=None, owner_id=owner_id,
            kind="material_index", idempotency_key=material_id,
            payload={"material_id": material_id, "allow_embedding": False},
            status="queued",
        )
        session.add(existing)
        await session.flush()
    return {
        "id": material_id, "status": existing.status,
        "job_id": str(existing.id),
        "status_url": f"/api/background-jobs/{existing.id}",
        "error_class": existing.error_class,
    }


@router.get("/{material_id}/index")
async def get_material_index_status(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> dict:
    from sqlalchemy import select

    from db.models import BackgroundJob, KnowledgeSource

    owner_id = _require_library_owner(current_user)
    material = await session.get(Material, _material_uuid(material_id))
    if material is None or material.owner_id != owner_id or not material.is_library:
        raise HTTPException(status_code=404, detail="Library material not found")
    job = await session.scalar(select(BackgroundJob).where(
        BackgroundJob.kind == "material_index",
        BackgroundJob.owner_id == owner_id,
        BackgroundJob.payload["material_id"].as_string() == material_id,
    ).order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()))
    source = await session.scalar(select(KnowledgeSource).where(
        KnowledgeSource.material_id == material.id,
        KnowledgeSource.owner_id == owner_id,
        KnowledgeSource.scope == "teacher",
    ))
    return {
        "id": material_id,
        "status": job.status if job else "not_requested",
        "job_id": str(job.id) if job else None,
        "error_class": job.error_class if job else None,
        "attempt_count": job.attempt_count if job else 0,
        "source_status": source.status if source else None,
    }


@router.post("/{material_id}/index/retry", status_code=202)
async def retry_material_index(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> dict:
    from sqlalchemy import select

    from db.models import BackgroundJob

    owner_id = _require_library_owner(current_user)
    material = await session.get(Material, _material_uuid(material_id), with_for_update=True)
    if material is None or material.owner_id != owner_id or not material.is_library:
        raise HTTPException(status_code=404, detail="Library material not found")
    job = await session.scalar(select(BackgroundJob).where(
        BackgroundJob.kind == "material_index",
        BackgroundJob.owner_id == owner_id,
        BackgroundJob.payload["material_id"].as_string() == material_id,
    ).order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()).with_for_update())
    if job is None or job.status != "failed":
        raise HTTPException(status_code=409, detail="No failed index job to retry")
    retry = BackgroundJob(
        id=uuid.uuid4(), project_id=None, owner_id=owner_id,
        kind="material_index", idempotency_key=f"{material_id}:{uuid.uuid4().hex}",
        payload={"material_id": material_id, "allow_embedding": False},
        status="queued",
    )
    session.add(retry)
    await session.flush()
    return {"id": material_id, "status": "queued", "job_id": str(retry.id)}


@router.get("/{material_id}/preview")
async def preview_material(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> dict:
    """预览文件解析结果（只读，不触发重新解析）。"""
    material = await _authorize_material(material_id, current_user, session)
    if material is None:
        settings = get_settings()
        upload_dir = settings.upload_dir / material_id
        files = list(upload_dir.glob("uploaded_*")) if upload_dir.exists() else []
        if not files:
            raise HTTPException(status_code=404, detail="Material not found")
        file_path = files[0]
        filename = file_path.name
        suffix = file_path.suffix.lower()
        size_bytes = file_path.stat().st_size
        preview_text = (
            file_path.read_text(encoding="utf-8")[:5000]
            if suffix in (".txt", ".md", ".py", ".c", ".java", ".cpp")
            else f"Binary file: {filename} ({suffix})"
        )
    else:
        filename = material.original_filename
        suffix = Path(material.stored_filename).suffix.lower()
        size_bytes = material.size_bytes
        parsed = material.parsed_result or {}
        preview_text = str(parsed.get("raw_text", ""))[:5000]
        if not preview_text:
            preview_text = (
                f"{suffix.lstrip('.').upper()} file; parse it to preview text"
            )

    return {
        "id": material_id,
        "filename": filename,
        "type": suffix.lstrip("."),
        "size_bytes": size_bytes,
        "preview": preview_text,
    }


@router.delete("/{material_id}", status_code=204)
async def delete_material(
    material_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
    _editor: Annotated[User | None, Depends(require_editor)] = None,
) -> None:
    """Delete owned material metadata and its bounded storage directory."""
    material = await _authorize_material(material_id, current_user, session)
    settings = get_settings()
    if material is not None and material.storage_key:
        await get_artifact_store().delete(material.storage_key)
    else:
        root = settings.upload_dir.resolve()
        target = (root / material_id).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(status_code=403, detail="Access denied")
        if target.exists():
            shutil.rmtree(target)
    if material is not None:
        from services.material_extractions import extraction_keys

        for key in extraction_keys(material):
            await get_artifact_store().delete(key)
    if material is not None:
        await session.delete(material)
    record_audit(
        session,
        action="material.delete",
        resource_type="material",
        resource_id=material_id,
        actor_id=current_user.id if current_user is not None else None,
    )


async def _authorize_material(
    material_id: str,
    current_user: User | None,
    session: AsyncSession,
) -> Material | None:
    """Return metadata for the owner; anonymous compatibility mode uses legacy files."""
    try:
        material_uuid = uuid.UUID(material_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    material = await session.get(Material, material_uuid)
    if current_user is None or is_admin(current_user):
        return material
    if material is None or material.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Material not found")
    return material


async def _read_upload_bounded(file: UploadFile, max_bytes: int) -> bytes:
    contents = bytearray()
    while True:
        chunk = await file.read(min(1024 * 1024, max_bytes + 1))
        if not chunk:
            return bytes(contents)
        contents.extend(chunk)
        if len(contents) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"文件过大（最大 {max_bytes // 1048576} MB）",
            )


def _matches_file_signature(suffix: str, contents: bytes) -> bool:
    if not contents:
        return False
    if suffix == ".pdf":
        return contents.startswith(b"%PDF-")
    if suffix in {".pptx", ".docx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(contents)) as archive:
                if not _pptx_archive_is_safe(archive):
                    return False
                names = set(archive.namelist())
            required_part = "ppt/presentation.xml" if suffix == ".pptx" else "word/document.xml"
            return "[Content_Types].xml" in names and required_part in names
        except zipfile.BadZipFile:
            return False
    if b"\x00" in contents[:8192]:
        return False
    try:
        contents.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _pptx_archive_is_safe(archive: zipfile.ZipFile) -> bool:
    """Reject traversal, encrypted entries and bounded ZIP-bomb patterns."""
    infos = archive.infolist()
    if len(infos) > MAX_PPTX_MEMBERS:
        return False
    total_uncompressed = 0
    for info in infos:
        normalized = info.filename.replace("\\", "/")
        parts = [part for part in normalized.split("/") if part]
        if normalized.startswith("/") or ".." in parts or info.flag_bits & 0x1:
            return False
        total_uncompressed += max(info.file_size, 0)
        if total_uncompressed > MAX_PPTX_UNCOMPRESSED_BYTES:
            return False
        if info.file_size > 0:
            if info.compress_size <= 0:
                return False
            if info.file_size / info.compress_size > MAX_PPTX_COMPRESSION_RATIO:
                return False
    return True


# ============================================================================
# 解析器实现
# ============================================================================


def _extract_topics_from_text(text: str) -> list[str]:
    """从文本中提取候选知识主题（基于 CS 关键词匹配）。

    MVP: 简单的关键词密度匹配。
    完整版: 使用 LLM 的 extract_concepts Tool。
    """
    if not text.strip():
        return []

    # CS 关键词库
    cs_keywords = [
        # 数据结构
        "数组",
        "链表",
        "栈",
        "队列",
        "哈希表",
        "堆",
        "二叉树",
        "AVL",
        "红黑树",
        "B树",
        "B+树",
        "图",
        "邻接表",
        "邻接矩阵",
        # 算法
        "排序",
        "冒泡",
        "快速排序",
        "归并排序",
        "二分",
        "递归",
        "动态规划",
        "贪心",
        "BFS",
        "DFS",
        "Dijkstra",
        "最小生成树",
        "拓扑排序",
        "最短路径",
        "松弛操作",
        # 操作系统
        "进程",
        "线程",
        "调度",
        "同步",
        "互斥",
        "死锁",
        "分页",
        "缓存",
        "虚拟内存",
        "TLB",
        "缺页",
        "信号量",
        "管程",
        # 网络
        "TCP",
        "UDP",
        "IP",
        "HTTP",
        "DNS",
        "路由",
        "拥塞控制",
        "三次握手",
        "四次挥手",
        "OSI",
        "子网",
        # 数据库
        "索引",
        "事务",
        "锁",
        "隔离级别",
        "B+树",
        "查询优化",
        "ACID",
        "连接",
        "SQL",
        # 软件工程
        "设计模式",
        "架构",
        "微服务",
        "CI/CD",
        "测试",
        "敏捷",
    ]

    # 计算每个关键词在文本中出现的次数
    scored = []
    for kw in cs_keywords:
        count = text.count(kw)
        if count > 0:
            scored.append((kw, count))

    # 按出现频率排序，取前 10
    scored.sort(key=lambda x: x[1], reverse=True)
    return [s[0] for s in scored[:10]]
