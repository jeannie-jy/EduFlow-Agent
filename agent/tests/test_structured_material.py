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


def test_privileged_index_boundary_rejects_partial_structure_and_invalid_span():
    from services.material_indexing import validate_chunk_structure
    from services.retrieval import _has_substantive_material_content

    chunk = chunks_from_structure(from_text("FIFO", format="txt"))["chunks"][0]
    assert _has_substantive_material_content(chunk)
    for change in ({"content_kind": "heading"}, {"locator": "section:1;char:0-900"}, {"parent_key": "outside"}):
        with pytest.raises(ValueError):
            validate_chunk_structure({**chunk, **change})
    del chunk["block_id"]
    with pytest.raises(ValueError):
        validate_chunk_structure(chunk)


def test_office_element_types_heading_depth_and_positions(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import patch

    from services.unstructured_material import extract_document

    path = tmp_path / "course.docx"
    path.write_bytes(b"fixture")
    def element(body, kind, depth=None):
        return SimpleNamespace(text=body, category=kind, metadata=SimpleNamespace(page_number=None, category_depth=depth))
    elements = [element("Graphs", "Title", 0), element("BFS", "Title", 1), element("FIFO", "NarrativeText"),
                element("enqueue(v)", "CodeSnippet"), element("d(v)=d(u)+1", "Formula"),
                element("s | 0", "Table"), element("School of Computing", "Header")]
    with patch("services.unstructured_material._partition", return_value=elements):
        document = extract_document(path, parser_version="structured-v3")
    chunks = chunks_from_structure(document)["chunks"]
    assert [chunk["content_kind"] for chunk in chunks] == ["paragraph", "code", "formula", "table"]
    assert all(chunk["heading_path"] == ["Graphs", "BFS"] for chunk in chunks)
    assert len({chunk["parent_key"] for chunk in chunks}) == 1


def test_pdf_keeps_physical_page_and_typed_formula_coordinates(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import patch

    from pypdf import PdfWriter

    from services.unstructured_material import extract_document

    path = tmp_path / "course.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200).rotate(90)
    with path.open("wb") as stream:
        writer.write(stream)
    coords = SimpleNamespace(to_dict=lambda: {"points": [[1, 2], [10, 20]], "system": "PixelSpace", "layout_width": 200, "layout_height": 200})
    elements = [SimpleNamespace(text="Dijkstra", category="Title", metadata=SimpleNamespace(page_number=1)),
                SimpleNamespace(text="All edge weights must be non-negative, and the source distance is zero.",
                                category="NarrativeText", metadata=SimpleNamespace(page_number=1)),
                SimpleNamespace(text="d(v)=min(d(v),d(u)+w(u,v))", category="Formula",
                                metadata=SimpleNamespace(page_number=1, coordinates=coords))]
    with patch("services.unstructured_material._partition", return_value=elements):
        document = extract_document(path, parser_version="structured-v3")
    formula = next(block for block in document["sections"][0]["blocks"] if block["kind"] == "formula")
    assert formula["coordinates"]["points"] == [[1.0, 2.0], [10.0, 20.0]]
    assert formula["coordinates"]["layout_height"] == 200
    assert document["sections"][0]["locator"] == "page:1"
    assert "page:1:rotated_text_review_required" in document["warnings"]
