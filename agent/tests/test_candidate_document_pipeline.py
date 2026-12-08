"""Offline shared-adapter checks must not turn into publishable receipts."""
import copy
from unittest.mock import patch

import pytest

from scripts.verify_candidate_document_pipeline import check_pipeline
from services.unstructured_material import PARSER_VERSION


def document():
    sections = [{"section": "第 1 页", "locator": "page:1", "content": "first page " * 1000},
                {"section": "第 2 页", "locator": "page:2", "content": "last page tail"}]
    return {"parser_version": PARSER_VERSION, "sections": sections, "warnings": [],
            "total_chars": sum(len(s["content"]) for s in sections)}


def test_real_chunk_offsets_and_last_page_survive_round_trip():
    value = document()
    original = copy.deepcopy(value)
    result = check_pipeline(value)
    assert result["pages"] == 2 and result["chunks"] > 10
    assert result["artifact_round_trip"] and result["page_boundary_and_offset_checks"]
    assert value == original


@pytest.mark.parametrize("chunks", [
    [{"section": "第 1 页", "locator": "page:3;char:0-5", "content": "first"}],
    [{"section": "第 1 页", "locator": "page:1;char:0-5", "content": "wrong"}],
    [{"section": "第 1 页", "locator": "page:1;char:0-5", "content": "first"}],
])
def test_missing_page_wrong_content_or_missing_tail_are_rejected(chunks):
    with patch("scripts.verify_candidate_document_pipeline.chunks_from_document",
               return_value={"chunks": chunks}), pytest.raises(ValueError):
        check_pipeline(document())


def test_duplicate_physical_page_is_rejected():
    value = document()
    value["sections"][1]["locator"] = "page:1"
    with pytest.raises(ValueError, match="unique"):
        check_pipeline(value)


def test_empty_extraction_cannot_pass_pipeline_checks():
    value = {"parser_version": PARSER_VERSION, "sections": [], "warnings": [], "total_chars": 0}
    with pytest.raises(ValueError, match="unique"):
        check_pipeline(value)


def test_preview_must_derive_from_the_same_complete_document():
    with patch("scripts.verify_candidate_document_pipeline.preview_from_document",
               return_value={"raw_text": "unrelated"}), pytest.raises(ValueError, match="Preview"):
        check_pipeline(document())
