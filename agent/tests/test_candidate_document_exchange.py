import hashlib
import json
from unittest.mock import patch

import pytest

from scripts.candidate_document_exchange import decode_exchange, encode_exchange, load_exchange
from services.artifact_store import LocalArtifactStore
from services.unstructured_material import load_document_artifact, validate_document
from tests.test_candidate_document_pipeline import document

SOURCE = "a" * 64
IMPLEMENTATION = {"services.pdf_reading_order": "b" * 64}


def decode(encoded, **overrides):
    options = {"expected_sha256": hashlib.sha256(encoded).hexdigest(), "source_sha256": SOURCE,
               "implementation": IMPLEMENTATION, "max_bytes": 1_000_000}
    return decode_exchange(encoded, **{**options, **overrides})


def test_exchange_is_round_trip_only_and_not_production_eligible():
    encoded = encode_exchange(document(), SOURCE, IMPLEMENTATION)
    assert decode(encoded) == document()
    with pytest.raises(ValueError, match="version"):
        validate_document(json.loads(encoded))


@pytest.mark.parametrize("overrides", [{"source_sha256": "c" * 64},
    {"expected_sha256": "d" * 64}, {"implementation": {"services.pdf_reading_order": "e" * 64}},
    {"max_bytes": 1}])
def test_candidate_handoff_mismatch_is_rejected(overrides):
    with pytest.raises(ValueError, match="mismatch"):
        decode(encode_exchange(document(), SOURCE, IMPLEMENTATION), **overrides)


def test_modified_profile_and_document_are_rejected_even_with_new_outer_hash():
    original = json.loads(encode_exchange(document(), SOURCE, IMPLEMENTATION))
    for field in ("profile", "document_sha256"):
        changed = {**original, field: "tampered"}
        with pytest.raises(ValueError, match="mismatch"):
            decode(json.dumps(changed).encode())


@pytest.mark.asyncio
async def test_store_handoff_rejects_tampering_and_production_reader(tmp_path):
    source = tmp_path / "envelope.json"
    encoded = encode_exchange(document(), SOURCE, IMPLEMENTATION)
    source.write_bytes(encoded)
    store = LocalArtifactStore(tmp_path / "isolated-store")
    key = "candidate-exchanges/mst.json"
    stored = await store.put_file(key, source, "application/json")
    options = {"expected_sha256": stored.sha256, "source_sha256": SOURCE,
               "implementation": IMPLEMENTATION, "max_bytes": 1_000_000}
    assert await load_exchange(store, key, **options) == document()
    with patch("services.artifact_store.get_artifact_store", return_value=store):
        with pytest.raises(ValueError, match="version"):
            await load_document_artifact(key, stored.sha256, 1_000_000)
    (store.root / key).write_bytes(encoded + b" ")
    with pytest.raises(ValueError, match="mismatch"):
        await load_exchange(store, key, **options)
    await store.delete(key)
    with pytest.raises(FileNotFoundError):
        await load_exchange(store, key, **options)
