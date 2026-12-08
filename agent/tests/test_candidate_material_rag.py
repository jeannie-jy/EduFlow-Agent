"""Offline preflight rejects business DBs, stale artifacts and replay."""
import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts.acceptance_candidate_material_rag import (
    disposable_url,
    load_candidate,
    require_execution_authorization,
)
from scripts.acceptance_citation_repair import bind_replay
from scripts.benchmark_material_parser import measure
from services.unstructured_material import PARSER_VERSION


@pytest.mark.parametrize("url,ack", [
    ("postgresql+asyncpg://localhost/eduflow", "1"),
    ("postgresql+asyncpg://localhost/goal95_candidate_test", None),
    ("postgresql://localhost/goal95_candidate_test", "1"),
    ("postgresql+asyncpg://localhost/goal95_candidate_test", "true"),
])
def test_candidate_requires_disposable_database(url, ack):
    with pytest.raises(ValueError):
        disposable_url(url, "postgresql+asyncpg://localhost/eduflow", ack)


def test_candidate_rejects_business_database_even_at_different_host():
    with pytest.raises(ValueError):
        disposable_url("postgresql+asyncpg://other/goal95_candidate_test",
                       "postgresql+asyncpg://localhost/goal95_candidate_test", "1")
    assert disposable_url("postgresql+asyncpg://localhost/goal95_candidate_test",
                          "postgresql+asyncpg://localhost/eduflow", "1") == "goal95_candidate_test"


def candidate_pair(tmp_path):
    source = tmp_path / "lecture.txt"
    source.write_text("A local diagnostic fixture", encoding="utf-8")
    content = "Literal evidence from the first page."
    document = {"parser_version": PARSER_VERSION, "sections": [
        {"section": "page", "locator": "page:1", "content": content}],
        "total_chars": len(content), "warnings": []}
    output, receipt = tmp_path / "document.json", tmp_path / "receipt.json"
    with patch("scripts.benchmark_material_parser.extract_document", return_value=document):
        measured = measure(source, document_output=output, receipt_output=receipt)
    return source, output, receipt, measured


def test_candidate_export_and_loader_bind_exact_bytes_and_source(tmp_path):
    source, output, receipt, measured = candidate_pair(tmp_path)
    assert measured["extraction_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    document, checked = load_candidate(output, receipt, source.name, measured["source_sha256"], 100_000)
    assert document["parser_version"] == PARSER_VERSION and checked == measured
    with pytest.raises(ValueError, match="distinct new files"):
        measure(source, document_output=output, receipt_output=receipt)
    with pytest.raises(ValueError, match="together"):
        measure(source, document_output=tmp_path / "new.json")


@pytest.mark.parametrize("field,value", [
    ("source_sha256", "0" * 64), ("extraction_sha256", "0" * 64),
    ("filename", "other.pdf"), ("parser_version", "unstructured-v1"),
    ("total_chars", 0), ("chunk_count", 0),
])
def test_candidate_rejects_receipt_tampering(tmp_path, field, value):
    source, output, receipt, measured = candidate_pair(tmp_path)
    altered = {**measured, field: value}
    receipt.write_text(json.dumps(altered), encoding="utf-8")
    with pytest.raises(ValueError):
        load_candidate(output, receipt, source.name, measured["source_sha256"], 100_000)


def test_candidate_rejects_payload_tampering_and_size_limit(tmp_path):
    source, output, receipt, measured = candidate_pair(tmp_path)
    with pytest.raises(ValueError, match="limit"):
        load_candidate(output, receipt, source.name, measured["source_sha256"], 1)
    output.write_bytes(output.read_bytes() + b" ")
    with pytest.raises(ValueError, match="digest"):
        load_candidate(output, receipt, source.name, measured["source_sha256"], 100_000)


def test_benchmark_detects_source_change_before_export(tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("original", encoding="utf-8")

    def changing(path):
        path.write_text("changed", encoding="utf-8")
        return {"parser_version": PARSER_VERSION, "sections": [], "total_chars": 0, "warnings": []}

    output, receipt = tmp_path / "result.json", tmp_path / "receipt.json"
    with patch("scripts.benchmark_material_parser.extract_document", side_effect=changing):
        with pytest.raises(ValueError, match="Source changed"):
            measure(source, document_output=output, receipt_output=receipt)
    assert not output.exists() and not receipt.exists()


def test_replay_binds_evidence_to_candidate_and_frozen_question():
    chunks = [{"locator": "page:1;char:0-20", "content": "An exact local passage"}]
    source = {**chunks[0], "chunk_id": "c", "scope": "teacher", "source_key": "teacher-material",
              "version": "candidate-" + "a" * 32}
    cases = [{"name": "case", "question": "Frozen question"}]
    row = {"name": "case", "question": "Frozen question", "retrieved": [source]}
    assert bind_replay({"cases": [row]}, "case", cases, chunks, "teacher-material", "a" * 64) == row
    for altered in [{**source, "content": "Changed evidence"}, {**source, "source_key": "teacher-other"},
                    {**source, "version": "candidate-old"}, {**source, "scope": "external"}]:
        with pytest.raises(ValueError, match="evidence"):
            bind_replay({"cases": [{**row, "retrieved": [altered]}]}, "case", cases, chunks,
                        "teacher-material", "a" * 64)
    with pytest.raises(ValueError, match="question"):
        bind_replay({"cases": [{**row, "question": "Modified question"}]}, "case", cases, chunks,
                    "teacher-material", "a" * 64)


def exchange_pair(tmp_path):
    from scripts.candidate_document_exchange import encode_exchange, implementation_hashes
    from scripts.verify_candidate_document_pipeline import check_pipeline

    document = {"parser_version": PARSER_VERSION, "sections": [
        {"section": "第1页", "locator": "page:1", "content": "Literal source evidence."}],
        "total_chars": len("Literal source evidence."), "warnings": []}
    implementation = implementation_hashes()
    encoded = encode_exchange(document, "a" * 64, implementation)
    digest = hashlib.sha256(encoded).hexdigest()
    output, receipt_path = tmp_path / "exchange.json", tmp_path / "diagnostic.json"
    output.write_bytes(encoded)
    receipt = {**check_pipeline(document), "schema": "candidate-pipeline-diagnostic-v1",
               "source_sha256": "a" * 64, "candidate_exchange_sha256": digest,
               "implementation_sha256": implementation, "candidate_enabled": True,
               "published_parser_changed": False, "semantic_accuracy_measured": False, "model_calls": 0}
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    return output, receipt_path, digest, receipt


def test_explicit_profile_preflight_and_legacy_rejection(tmp_path):
    output, receipt, digest, _ = exchange_pair(tmp_path)
    document, checked = load_candidate(output, receipt, "owned.pdf", "a" * 64, 100_000,
                                       candidate_exchange_sha256=digest)
    assert document["sections"][0]["locator"] == "page:1"
    assert checked["candidate_profile"] == "pdf-reading-order-candidate-v1"
    assert checked["filename"] == "owned.pdf" and checked["logical_filename_bound_by_source_sha"]
    with pytest.raises(ValueError, match="version"):
        load_candidate(output, receipt, "owned.pdf", "a" * 64, 100_000)


@pytest.mark.parametrize("field,value", [
    ("candidate_exchange_sha256", "b" * 64), ("candidate_enabled", False),
    ("source_sha256", "b" * 64), ("implementation_sha256", {}),
    ("published_parser_changed", True), ("semantic_accuracy_measured", True),
    ("total_chars", 0), ("chunks", 0), ("pages", 0), ("model_calls", 1),
])
def test_explicit_profile_rejects_diagnostic_tampering(tmp_path, field, value):
    output, receipt, digest, report = exchange_pair(tmp_path)
    receipt.write_text(json.dumps({**report, field: value}), encoding="utf-8")
    with pytest.raises(ValueError, match="mismatch"):
        load_candidate(output, receipt, "owned.pdf", "a" * 64, 100_000,
                       candidate_exchange_sha256=digest)


@pytest.mark.parametrize("execute,budget", [(False, 1), (True, 0), (True, 6), (True, float("nan"))])
def test_imported_runner_cannot_bypass_execute_or_budget(execute, budget):
    with pytest.raises(ValueError, match="execute"):
        require_execution_authorization(SimpleNamespace(execute=execute, budget_cny=budget,
            pricing_checked=datetime.now(UTC).date().isoformat()))


def test_pricing_date_checked_before_indexing_not_only_generation():
    today = datetime.now(UTC).date()
    args = SimpleNamespace(execute=True, budget_cny=1, pricing_checked=today.isoformat())
    require_execution_authorization(args)
    for date in ("unchecked", (today-timedelta(days=1)).isoformat(), (today+timedelta(days=1)).isoformat()):
        args.pricing_checked = date
        with pytest.raises(ValueError, match="pricing"):
            require_execution_authorization(args)
