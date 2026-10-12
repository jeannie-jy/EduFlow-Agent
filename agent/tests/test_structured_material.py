import hashlib
from copy import deepcopy

import pytest

from services.structured_material import (
    chunks_from_structure,
    exact_slices,
    from_text,
    validate_structure,
)


def test_rst_headings_remain_whole_and_authoring_instructions_are_not_candidates():
    text = """.. avmetadata::
   :requires: queue

Breadth-First Search
--------------------

BFS uses a queue.

.. codeinclude:: Graphs/BFS
   :tag: BFS

.. TODO::
   This slideshow should show a heap.

.. math::
   d(v) = d(u) + 1
"""
    document = from_text(text, format="rst")
    chunks = chunks_from_structure(document)["chunks"]
    assert [chunk["content_kind"] for chunk in chunks] == ["paragraph", "formula"]
    assert chunks[0]["heading_path"] == ["Breadth-First Search"]
    assert chunks[0]["content"] == "BFS uses a queue."
    assert document["warnings"] == ["dependency_missing:codeinclude:Graphs/BFS"]
    assert "This slideshow" not in " ".join(chunk["content"] for chunk in chunks)


def test_exact_offsets_do_not_drift_with_trailing_spaces_or_overlap():
    text = "  premise with spaces  \n" + ("state = state + 1  \n" * 100)
    slices = list(exact_slices(text, 0, len(text)))
    assert len(slices) > 1
    for start, end, content in slices:
        assert text[start:end] == content
    document = from_text(text, format="txt")
    for chunk in chunks_from_structure(document)["chunks"]:
        start, end = map(int, chunk["locator"].split("char:")[1].split("-"))
        assert text[start:end] == chunk["content"]


def test_markdown_code_has_exact_ranges_and_is_not_parsed_as_rst():
    text = "# BFS\n\n```python\n.. codeinclude:: ignored\nqueue.append(v)\n```\n\n| v | dist |\n| a | 1 |\n"
    chunks = chunks_from_structure(from_text(text, format="md"))["chunks"]
    assert [chunk["content_kind"] for chunk in chunks] == ["code", "table"]
    assert chunks[0]["parent_key"] == chunks[1]["parent_key"]


def test_short_definition_is_indexable_but_title_is_not():
    text = "Queue\n=====\n\nFIFO.\n"
    chunks = chunks_from_structure(from_text(text, format="rst"))["chunks"]
    assert len(chunks) == 1 and chunks[0]["content"] == "FIFO."


def test_structure_rejects_forged_roles_ranges_and_parent_identity():
    document = from_text("BFS uses a queue.", format="txt")
    validate_structure(document)
    for field, value in [("indexable", False), ("end", 1000), ("parent_key", "other-source"), ("block_id", "invented")]:
        changed = deepcopy(document)
        changed["sections"][0]["blocks"][0][field] = value
        with pytest.raises(ValueError):
            validate_structure(changed)


def test_dependencies_are_recorded_without_following_uploaded_paths():
    document = from_text(".. include:: ../../private.txt\n\nBFS uses a queue.\n", format="rst")
    assert document["sections"][0]["blocks"][0]["dependency"]["status"] == "missing"
    assert chunks_from_structure(document)["chunks"][0]["content"] == "BFS uses a queue."
    assert document["source_sha256"] == hashlib.sha256(b".. include:: ../../private.txt\n\nBFS uses a queue.\n").hexdigest()


def test_license_paragraphs_do_not_become_algorithm_facts():
    text = "BFS uses a queue.\n\nOpenDSA Project\nDistributed under the MIT License\n\nThe above copyright notice shall remain.\n"
    chunks = chunks_from_structure(from_text(text, format="rst"))["chunks"]
    assert len(chunks) == 1 and chunks[0]["content"] == "BFS uses a queue."


def test_explicit_v3_extraction_flows_into_existing_projection_and_preserves_bytes(tmp_path):
    from services.unstructured_material import (
        chunks_from_document,
        extract_document,
        validate_document,
    )

    path = tmp_path / "course.txt"
    raw = b".. avmetadata::\n   :topic: Graphs\n\nBreadth-First Search\n--------------------\n\nBFS uses a queue.  \n"
    path.write_bytes(raw)
    document = validate_document(extract_document(path, parser_version="structured-v3"))
    assert document["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert document["sections"][0]["content"] == raw.decode()
    chunks = chunks_from_document(document)["chunks"]
    assert len(chunks) == 1
    assert chunks[0]["heading_path"] == ["Breadth-First Search"]
