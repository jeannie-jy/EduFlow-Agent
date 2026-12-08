import uuid
from types import SimpleNamespace

import pytest

from services.material_extractions import extraction_keys, register_extraction


def test_versions_remain_registered_and_retries_are_idempotent():
    material = SimpleNamespace(id=uuid.uuid4(), extraction_key=None, extraction_history=[])
    for version, digest in (("unstructured-v2", "a" * 64), ("structured-v3", "b" * 64)):
        key = f"material-extractions/{material.id}/{version}-{digest}.json"
        register_extraction(material, key=key, digest=digest, parser_version=version)
        register_extraction(material, key=key, digest=digest, parser_version=version)
        material.extraction_key, material.extraction_sha256, material.parser_version = key, digest, version
    assert len(material.extraction_history) == len(extraction_keys(material)) == 2
    assert material.extraction_history[0]["sha256"] == "a" * 64


def test_legacy_current_key_is_retained_and_foreign_registration_rejected():
    material = SimpleNamespace(id=uuid.uuid4(), extraction_key="legacy.json")
    key = f"material-extractions/{material.id}/structured-v3-{'c' * 64}.json"
    register_extraction(material, key=key, digest="c" * 64, parser_version="structured-v3")
    assert extraction_keys(material) == ["legacy.json", key]
    with pytest.raises(ValueError, match="belong"):
        register_extraction(material, key=key.replace(str(material.id), str(uuid.uuid4())),
                            digest="c" * 64, parser_version="structured-v3")
    material.extraction_history[-1]["sha256"] = "d" * 64
    with pytest.raises(ValueError, match="overwritten"):
        register_extraction(material, key=key, digest="c" * 64, parser_version="structured-v3")
