"""Privileged worker ↔ credential-free sandbox indexing handshake."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.material_sandbox import process_one_request
from services.task_worker import (
    PermanentTaskError,
    _extract_index_via_sandbox,
    _parse_material_via_sandbox,
)
from services.unstructured_material import chunks_from_document


def _publish_with_optional_tamper(root: Path, tamper: bool, spool_name: str):
    original_replace = Path.replace

    def replace_before_ready(path: Path, destination):
        target = Path(destination)
        if tamper and target.name == "parse-result.json" and target.parent.parent == root:
            # The original receipt already binds the valid spool's checksum.
            # Corrupt the spool BEFORE publishing readiness, not after the
            # consumer may legitimately have read and validated it.
            spool = target.parent / spool_name
            data = bytearray(spool.read_bytes())
            assert data[0] == ord("{")
            data[0] = ord("[")
            spool.write_bytes(data)
        return original_replace(path, destination)

    return replace_before_ready


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", [False, True])
async def test_long_index_spool_exchange_and_integrity_rejection(tmp_path: Path, tamper: bool):
    text = "# 开始\n原创长讲义。\n" + "段落材料。" * 25_000 + "\n# 末章\n末尾独特定位词。\n"
    material = SimpleNamespace(stored_filename="lecture.md")
    settings = SimpleNamespace(
        material_sandbox_dir=tmp_path,
        material_parse_timeout_seconds=5,
        task_worker_poll_seconds=0.01,
        material_parse_result_max_bytes=4096,
        material_index_result_max_bytes=4 * 1024 * 1024,
        upload_max_size_bytes=4 * 1024 * 1024,
    )

    async def copy_fixture(_material, destination: Path) -> None:
        destination.write_text(text, encoding="utf-8")

    async def sidecar() -> None:
        for _ in range(200):
            completed = await asyncio.to_thread(process_one_request, tmp_path)
            if completed:
                return
            await asyncio.sleep(0.01)
        raise AssertionError("sandbox request never arrived")

    job = {"job_id": str(uuid.uuid4()), "attempt_no": 1}
    document = {
        "parser_version": "unstructured-v1",
        "sections": [
            {"section": "开始", "locator": "section:1", "content": "段落材料。" * 25_000},
            {"section": "末章", "locator": "section:2", "content": "末尾独特定位词。"},
        ],
        "warnings": [], "total_chars": len("段落材料。" * 25_000) + len("末尾独特定位词。"),
    }
    with (
        patch("services.task_worker.get_settings", return_value=settings),
        patch("services.material_sandbox.get_settings", return_value=settings),
        patch("api.materials._copy_material_to", side_effect=copy_fixture),
        patch("services.material_indexing.extract_index_chunks", return_value=chunks_from_document(document)),
        patch.object(Path, "replace", _publish_with_optional_tamper(tmp_path, tamper, "index-chunks.json")),
    ):
        consumer = asyncio.create_task(sidecar())
        try:
            if tamper:
                with pytest.raises(PermanentTaskError, match="integrity check failed"):
                    await _extract_index_via_sandbox(material, job)
            else:
                result = await _extract_index_via_sandbox(material, job)
                assert result["total_chars"] > 100_000
                assert len(result["chunks"]) > 100
                assert any("末尾独特定位词" in chunk["content"] for chunk in result["chunks"])
        finally:
            await consumer


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", [False, True])
async def test_parse_extraction_spool_is_checksums_and_version_validated(tmp_path: Path, tamper: bool):
    material = SimpleNamespace(stored_filename="lecture.md")
    settings = SimpleNamespace(
        material_sandbox_dir=tmp_path, material_parse_timeout_seconds=5,
        task_worker_poll_seconds=0.01, material_parse_result_max_bytes=4096,
        material_index_result_max_bytes=4096, upload_max_size_bytes=4096,
    )
    document = {
        "parser_version": "unstructured-v1",
        "sections": [{"section": "正文", "locator": "section:1", "content": "中文课件内容"}],
        "warnings": [], "total_chars": 6,
    }

    async def copy_fixture(_material, destination: Path) -> None:
        destination.write_text("中文课件内容", encoding="utf-8")

    async def sidecar() -> None:
        for _ in range(200):
            completed = await asyncio.to_thread(process_one_request, tmp_path)
            if completed:
                return
            await asyncio.sleep(0.01)
        raise AssertionError("sandbox request never arrived")

    with (
        patch("services.task_worker.get_settings", return_value=settings),
        patch("services.material_sandbox.get_settings", return_value=settings),
        patch("api.materials._copy_material_to", side_effect=copy_fixture),
        patch("services.unstructured_material.extract_document", return_value=document),
        patch.object(Path, "replace", _publish_with_optional_tamper(tmp_path, tamper, "extraction.json")),
    ):
        consumer = asyncio.create_task(sidecar())
        try:
            if tamper:
                with pytest.raises(PermanentTaskError, match="integrity_failed"):
                    await _parse_material_via_sandbox(material, {"job_id": str(uuid.uuid4()), "attempt_no": 1})
            else:
                result = await _parse_material_via_sandbox(material, {"job_id": str(uuid.uuid4()), "attempt_no": 1})
                assert result == document
        finally:
            await consumer
