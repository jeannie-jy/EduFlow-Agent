"""Structured extraction objects follow material deletion, not only DB cascades."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.asyncio
async def test_owned_material_delete_removes_source_and_extraction():
    from api.materials import delete_material

    owner = uuid.uuid4()
    material_id = uuid.uuid4()
    material = SimpleNamespace(
        id=material_id, owner_id=owner,
        storage_key=f"materials/{material_id}/source.pdf",
        extraction_key=f"material-extractions/{material_id}/unstructured-v1.json",
        extraction_history=[
            {"storage_key": f"material-extractions/{material_id}/previous.json"},
            {"storage_key": f"material-extractions/{material_id}/unstructured-v1.json"},
        ],
    )
    session = MagicMock()
    session.get = AsyncMock(return_value=material)
    session.delete = AsyncMock()
    store = MagicMock(delete=AsyncMock())
    user = SimpleNamespace(id=owner)

    with patch("api.materials.get_artifact_store", return_value=store):
        await delete_material(str(material_id), session, user, user)

    assert [call.args[0] for call in store.delete.await_args_list] == [
        material.storage_key, material.extraction_key,
        f"material-extractions/{material_id}/previous.json",
    ]
    session.delete.assert_awaited_once_with(material)
