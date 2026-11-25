"""Local Unstructured adapter contract without requiring downloaded layout models."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pypdf import PdfWriter

from services.unstructured_material import (
    PARSER_VERSION,
    chunks_from_document,
    extract_document,
    load_document_artifact,
    preview_from_document,
    validate_document,
)


def element(text: str, *, page: int | None = None, category: str = "NarrativeText"):
    return SimpleNamespace(text=text, metadata=SimpleNamespace(page_number=page), category=category)


def test_python_index_keeps_exact_contiguous_source_for_function_ranking():
    from services.source_function_ranking import rank_function_scope
    from services.structured_material import from_text

    text = ("def target():\n" + "    # 教学说明\n\n" * 130 + "    return 42\n\n"
            + "def caller():\n    return target()\n")
    doc = from_text(text, format="txt")
    chunks = chunks_from_document(doc, source_filename="example.py")["chunks"]
    rows = []
    cursor = 0
    for index, chunk in enumerate(chunks):
        start, end = map(int, chunk["locator"].rsplit(":", 1)[1].split("-"))
        assert start <= cursor and text[start:end] == chunk["content"]
        cursor = end
        rows.append({**chunk, "source_key": "example", "version": "v1", "chunk_id": str(index)})
    assert cursor == len(text)
    _, scoped = rank_function_scope(rows, filename="example.py", topic="解释 target",
                                   goal={"description": "return", "queries": []})
    assert scoped["function"] == "target"
    assert scoped["scoped_chunk_count"] > 1


def test_markdown_headings_and_full_length_chunks(tmp_path: Path):
    path = tmp_path / "lesson.md"
    path.write_text("ignored", encoding="utf-8")
    body = "排序算法" * 30_000
    with patch("services.unstructured_material._partition", return_value=[
        element("第一章", category="Title"), element(body),
        element("第二章", category="Title"), element("哈希表"),
    ]):
        document = extract_document(path)
    assert document["parser_version"] == PARSER_VERSION
    assert [section["locator"] for section in document["sections"]] == ["section:1", "section:2"]
    assert len(chunks_from_document(document)["chunks"]) > 100
    assert len(preview_from_document(document)["raw_text"]) == 100_000


def test_pdf_page_ocr_only_for_short_page_and_never_crosses_page(tmp_path: Path):
    path = tmp_path / "mixed.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    with path.open("wb") as stream:
        writer.write(stream)
    calls: list[str] = []

    def partition_pdf(*, file=None, strategy=None, languages=None, **_):
        calls.append(strategy)
        assert file is not None and isinstance(file, io.BytesIO)
        assert languages == ["chi_sim", "eng"]
        return [element("扫描页中文内容")]

    fake = types.ModuleType("unstructured.partition.pdf")
    fake.partition_pdf = partition_pdf
    with patch.dict(sys.modules, {"unstructured.partition.pdf": fake}), patch(
        "services.unstructured_material._partition",
        return_value=[element("A" * 50, page=1), element("x", page=2)],
    ):
        document = extract_document(path)
    assert calls == ["ocr_only"]
    chunks = chunks_from_document(document)["chunks"]
    assert chunks[0]["locator"].startswith("page:1;")
    assert chunks[1]["locator"].startswith("page:2;")
    assert "扫描页中文内容" in chunks[1]["content"]


def test_pdf_unlocated_text_is_not_cited(tmp_path: Path):
    path = tmp_path / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    with path.open("wb") as stream:
        writer.write(stream)
    fake = types.ModuleType("unstructured.partition.pdf")
    fake.partition_pdf = lambda **_: []
    with patch.dict(sys.modules, {"unstructured.partition.pdf": fake}), patch(
        "services.unstructured_material._partition", return_value=[element("Unlocated text")]
    ):
        document = extract_document(path)
    assert document["sections"] == []
    assert "page:1:ocr_no_text" in document["warnings"]
    assert "pdf:unlocated_element_dropped" in document["warnings"]


def test_extraction_validation_rejects_tampering():
    document = {
        "parser_version": PARSER_VERSION,
        "sections": [{"section": "正文", "locator": "section:1", "content": "hello"}],
        "warnings": [], "total_chars": 5,
    }
    assert validate_document(document) == document
    assert validate_document({**document, "parser_version": "unstructured-v1"})["parser_version"] == "unstructured-v1"
    with pytest.raises(ValueError, match="count mismatch"):
        validate_document({**document, "total_chars": 4})
    with pytest.raises(ValueError, match="locator"):
        validate_document({**document, "sections": [{**document["sections"][0], "locator": "page:unknown"}]})


def test_pdf_list_preserver_keeps_every_fragment_and_restores_upstream():
    from services.unstructured_pdf_fast import preserve_pdf_elements

    rows = [element("List item"), element("first condition"), element("second condition")]
    def original(elements, coordinate_system):
        return elements[-1:]
    module = SimpleNamespace(_combine_list_elements=original)
    with preserve_pdf_elements(module):
        assert module._combine_list_elements(rows, None) is rows
    assert module._combine_list_elements is original
    assert module._combine_list_elements(rows, None) == rows[-1:]
    with pytest.raises(ValueError, match="bad pdf"), preserve_pdf_elements(module):
        raise ValueError("bad pdf")
    assert module._combine_list_elements is original


def test_pdf_list_preserver_refuses_unknown_upstream_api():
    from services.unstructured_material import ParserDependencyError
    from services.unstructured_pdf_fast import preserve_pdf_elements

    with pytest.raises(ParserDependencyError, match="list-combiner API"), preserve_pdf_elements(SimpleNamespace()):
        pytest.fail("unsupported implementation must not parse")


def test_reading_order_candidate_restores_generator_on_failure():
    from services.unstructured_pdf_fast import preserve_pdf_elements

    def original(*args):
        return iter([(None, object())])

    def combine(elements, coordinate_system):
        return elements
    module = SimpleNamespace(_combine_list_elements=combine, open_pdfminer_pages_generator=original)
    with patch("services.pdf_reading_order.reordered_pdfminer_layout", side_effect=ValueError("unsupported")):
        with pytest.raises(ValueError, match="unsupported"), preserve_pdf_elements(module, experimental_reading_order=True):
            list(module.open_pdfminer_pages_generator())
    assert module.open_pdfminer_pages_generator is original
    assert module._combine_list_elements is combine


def test_reading_order_default_does_not_change_generator():
    from services.unstructured_pdf_fast import preserve_pdf_elements

    def generator(*args):
        return iter(())
    module = SimpleNamespace(_combine_list_elements=lambda elements, coordinates: elements,
                             open_pdfminer_pages_generator=generator)
    with preserve_pdf_elements(module):
        assert module.open_pdfminer_pages_generator is generator


def test_candidate_rejection_cannot_be_swallowed_as_empty_document():
    from services.unstructured_pdf_fast import preserve_pdf_elements

    def generator(*args):
        yield None, object()

    def combine(elements, coordinate_system):
        return elements

    module = SimpleNamespace(_combine_list_elements=combine, open_pdfminer_pages_generator=generator)
    error = ValueError("Rotated PDF text needs separate review")
    with patch("services.pdf_reading_order.reordered_pdfminer_layout", side_effect=error):
        with pytest.raises(ValueError, match="Rotated") as caught:
            with preserve_pdf_elements(module, experimental_reading_order=True):
                # Reproduce partition_pdf's broad catch around extractable_elements.
                try:
                    list(module.open_pdfminer_pages_generator())
                except Exception:
                    pass
        assert caught.value is error
    assert module.open_pdfminer_pages_generator is generator
    assert module._combine_list_elements is combine


def test_candidate_keeps_generator_failure_even_after_partial_output():
    from services.unstructured_pdf_fast import preserve_pdf_elements

    def generator(*args):
        yield None, object()
        raise RuntimeError("PDF stream failed")

    def combine(elements, coordinates):
        return elements
    module = SimpleNamespace(_combine_list_elements=combine, open_pdfminer_pages_generator=generator)
    with patch("services.pdf_reading_order.reordered_pdfminer_layout", side_effect=lambda layout: layout):
        with pytest.raises(RuntimeError, match="PDF stream failed"):
            with preserve_pdf_elements(module, experimental_reading_order=True):
                pages = module.open_pdfminer_pages_generator()
                assert next(pages)[0] is None
                try:
                    next(pages)
                except RuntimeError:
                    pass
    assert module.open_pdfminer_pages_generator is generator
    assert module._combine_list_elements is combine


def test_reading_order_candidate_refuses_missing_generator():
    from services.unstructured_material import ParserDependencyError
    from services.unstructured_pdf_fast import preserve_pdf_elements

    def combine(elements, coordinate_system):
        return elements
    module = SimpleNamespace(_combine_list_elements=combine)
    with pytest.raises(ParserDependencyError, match="page-generator API"), preserve_pdf_elements(module, experimental_reading_order=True):
        pytest.fail("unsupported candidate")
    assert module._combine_list_elements is combine


def test_parser_benchmark_binds_source_and_reports_missing_page_phrase(tmp_path):
    from scripts.benchmark_material_parser import measure

    path = tmp_path / "retention.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    with path.open("wb") as stream:
        writer.write(stream)
    content = "Each edge appears twice if G is\nundirected. Θ(n + m)"
    document = {"parser_version": PARSER_VERSION,
                "sections": [{"section": "page", "locator": "page:1", "content": content}],
                "warnings": [], "total_chars": len(content)}
    with patch("scripts.benchmark_material_parser.extract_document", return_value=document):
        result = measure(path, expected_page_text={1: ["is undirected.", "Theta(n+m)"],
                                                   2: ["missing page"]})
    assert result["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(result["extraction_sha256"]) == 64
    assert result["page_text_checks"][0]["checks"][0]["present"] is True
    # No fuzzy math substitution or invented missing-page evidence.
    assert result["page_text_checks"][0]["checks"][1]["present"] is False
    assert result["page_text_checks"][1]["checks"][0]["present"] is False


def test_migration_identifiers_fit_alembic_version_column():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    configuration = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    assert all(len(revision.revision) <= 32 for revision in ScriptDirectory.from_config(configuration).walk_revisions())


def test_consecutive_headings_are_not_lost(tmp_path):
    path = tmp_path / "headings.md"
    path.write_text("ignored", encoding="utf-8")
    with patch("services.unstructured_material._partition", return_value=[
        element("Chapter", category="Title"), element("Section", category="Title"),
        element("Body text."), element("Final heading", category="Title"),
    ]):
        document = extract_document(path)
    assert [s["content"] for s in document["sections"]] == ["Chapter", "Section\nBody text.", "Final heading"]


def test_corrupt_pdf_is_not_published(tmp_path: Path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7\nnot really a PDF")
    with pytest.raises(Exception):
        extract_document(path)


@pytest.mark.asyncio
async def test_persisted_extraction_is_rechecked_before_indexing(tmp_path: Path):
    from services.artifact_store import LocalArtifactStore

    document = {
        "parser_version": PARSER_VERSION,
        "sections": [{"section": "正文", "locator": "section:1", "content": "中文课件"}],
        "warnings": [], "total_chars": 4,
    }
    source = tmp_path / "document.json"
    encoded = json.dumps(document, ensure_ascii=False).encode("utf-8")
    source.write_bytes(encoded)
    store = LocalArtifactStore(tmp_path / "artifacts")
    await store.put_file("extractions/test.json", source, "application/json")
    digest = hashlib.sha256(encoded).hexdigest()
    with patch("services.artifact_store.get_artifact_store", return_value=store):
        assert await load_document_artifact("extractions/test.json", digest, 4096) == document
        with pytest.raises(ValueError, match="digest mismatch"):
            await load_document_artifact("extractions/test.json", "0" * 64, 4096)
