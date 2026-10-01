"""Credential-free material parser sandbox contract tests."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml


def _write_request(
    job_dir: Path, source: bytes, *, digest: str | None = None,
    operation: str = "parse",
) -> None:
    source_path = job_dir / "source.md"
    source_path.write_bytes(source)
    payload = {
        "attempt_id": "attempt-1",
        "source_name": source_path.name,
        "source_sha256": digest or hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "operation": operation,
    }
    (job_dir / "parse-request.json").write_text(json.dumps(payload), encoding="utf-8")


def _settings(**overrides):
    values = {
        "upload_max_size_bytes": 1024,
        "material_parse_result_max_bytes": 4096,
        "material_index_result_max_bytes": 4096,
    }
    values.update(overrides)
    return MagicMock(**values)


def _document(content: str) -> dict:
    sections = [{"section": "第一章", "locator": "section:1", "content": content}] if content else []
    return {"parser_version": "unstructured-v1", "sections": sections,
            "warnings": [] if content else ["no_extractable_text"], "total_chars": len(content)}


def test_material_sandbox_parses_signed_source_and_writes_bounded_result(tmp_path):
    from services.material_sandbox import process_one_request

    job_dir = tmp_path / "job-1"
    job_dir.mkdir()
    _write_request(job_dir, "队列先进先出".encode())
    parsed = _document("队列先进先出")

    with (
        patch("services.material_sandbox.get_settings", return_value=_settings()),
        patch("services.unstructured_material.extract_document", return_value=parsed),
    ):
        assert process_one_request(tmp_path) is True

    result = json.loads((job_dir / "parse-result.json").read_text(encoding="utf-8"))
    assert result["status"] == "completed"
    encoded = (job_dir / "extraction.json").read_bytes()
    assert result["extraction_sha256"] == hashlib.sha256(encoded).hexdigest()
    assert json.loads(encoded) == parsed


def test_material_sandbox_rejects_source_modified_after_download(tmp_path):
    from services.material_sandbox import process_one_request

    job_dir = tmp_path / "job-tampered"
    job_dir.mkdir()
    _write_request(job_dir, b"modified", digest=hashlib.sha256(b"approved").hexdigest())

    with (
        patch("services.material_sandbox.get_settings", return_value=_settings()),
        patch("services.unstructured_material.extract_document") as parser,
    ):
        assert process_one_request(tmp_path) is True

    result = json.loads((job_dir / "parse-result.json").read_text(encoding="utf-8"))
    assert result["error_code"] == "material_integrity_failed"
    assert result["retryable"] is False
    parser.assert_not_called()


def test_material_sandbox_rejects_oversized_parser_output(tmp_path):
    from services.material_sandbox import process_one_request

    job_dir = tmp_path / "job-output"
    job_dir.mkdir()
    _write_request(job_dir, b"safe")
    parsed = _document("x" * 200)

    with (
        patch(
            "services.material_sandbox.get_settings",
            return_value=_settings(material_index_result_max_bytes=100),
        ),
        patch("services.unstructured_material.extract_document", return_value=parsed),
    ):
        assert process_one_request(tmp_path) is True

    result = json.loads((job_dir / "parse-result.json").read_text(encoding="utf-8"))
    assert result["error_code"] == "material_index_too_large"
    assert result["retryable"] is False


def test_material_sandbox_spools_full_index_chunks_with_digest(tmp_path):
    from services.material_sandbox import process_one_request

    job_dir = tmp_path / "job-index"
    job_dir.mkdir()
    _write_request(job_dir, "# 第一章\n二分查找需要有序数组".encode(), operation="index")
    with (patch("services.material_sandbox.get_settings", return_value=_settings()),
          patch("services.material_indexing.extract_index_chunks", return_value={
              "chunks": [{"section": "第一章", "locator": "section:1;char:0-12", "content": "二分查找需要有序数组"}],
              "warnings": [], "total_chars": 12,
          })):
        assert process_one_request(tmp_path) is True
    result = json.loads((job_dir / "parse-result.json").read_text(encoding="utf-8"))
    encoded = (job_dir / "index-chunks.json").read_bytes()
    assert result["status"] == "completed"
    assert result["index_sha256"] == hashlib.sha256(encoded).hexdigest()
    assert result["index_size_bytes"] == len(encoded)
    assert result["index_chunk_count"] == 1
    chunks = json.loads(encoded)["chunks"]
    assert chunks[0]["section"] == "第一章"
    assert chunks[0]["locator"].startswith("section:1;char:")
    assert "parsed_result" not in result


def test_material_sandbox_reports_missing_text_without_spooling(tmp_path):
    from services.material_sandbox import process_one_request

    job_dir = tmp_path / "job-empty"
    job_dir.mkdir()
    _write_request(job_dir, b"", operation="index")
    with (patch("services.material_sandbox.get_settings", return_value=_settings()),
          patch("services.material_indexing.extract_index_chunks", return_value={
              "chunks": [], "warnings": ["no_extractable_text"], "total_chars": 0,
          })):
        assert process_one_request(tmp_path) is True
    result = json.loads((job_dir / "parse-result.json").read_text(encoding="utf-8"))
    assert result["error_code"] == "material_no_extractable_text"
    assert result["retryable"] is False
    assert not (job_dir / "index-chunks.json").exists()


def test_material_sandbox_rejects_oversized_index_result(tmp_path):
    from services.material_sandbox import process_one_request

    job_dir = tmp_path / "job-index-large"
    job_dir.mkdir()
    _write_request(job_dir, b"x" * 500, operation="index")
    with (patch("services.material_sandbox.get_settings", return_value=_settings(material_index_result_max_bytes=100)),
          patch("services.material_indexing.extract_index_chunks", return_value={
              "chunks": [{"section": "第一章", "locator": "section:1;char:0-500", "content": "x" * 500}],
              "warnings": [], "total_chars": 500,
          })):
        assert process_one_request(tmp_path) is True
    result = json.loads((job_dir / "parse-result.json").read_text(encoding="utf-8"))
    assert result["error_code"] == "material_index_too_large"
    assert not (job_dir / "index-chunks.json").exists()


def test_compose_material_sandbox_has_no_network_credentials_or_extra_mounts():
    compose = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(
            encoding="utf-8"
        )
    )
    sandbox = compose["services"]["material-sandbox"]
    environment = "\n".join(sandbox.get("environment", []))
    mounts = sandbox.get("volumes", [])

    assert sandbox["network_mode"] == "none"
    assert sandbox["read_only"] is True
    assert sandbox["cap_drop"] == ["ALL"]
    assert sandbox["pids_limit"] <= 64
    assert sandbox["mem_limit"] == "2g"
    assert sandbox["cpus"] == 2.0
    assert "/tmp:size=1g,mode=1777" in sandbox["tmpfs"]
    assert "API_KEY" not in environment
    assert "DATABASE_URL" not in environment
    assert "REDIS_URL" not in environment
    assert mounts == ["material_parse_data:/app/data/material-sandbox"]


def test_material_volume_initialization_precedes_non_root_services():
    root = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((root / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    init = services["material-volume-init"]
    assert init["user"] == "0:0"
    assert init["network_mode"] == "none"
    assert init["read_only"] is True
    assert init["cap_drop"] == ["ALL"]
    assert set(init["cap_add"]) == {"CHOWN", "FOWNER"}
    assert init.get("environment") is None
    assert init["volumes"] == ["material_parse_data:/app/data/material-sandbox"]
    assert "os.chown(p, 10001, 10001)" in init["command"][-1]
    assert "os.chmod(p, 0o700)" in init["command"][-1]
    for name in ("task-worker", "material-sandbox"):
        assert services[name]["depends_on"]["material-volume-init"]["condition"] == "service_completed_successfully"
        assert services[name].get("user") != "0:0"
    assert "/app/data/material-sandbox" in (root / "agent/Dockerfile").read_text(encoding="utf-8")


def test_deadline_stops_parser_and_records_retryable_failure(tmp_path):
    from services.material_sandbox import process_with_deadline

    job = tmp_path / "timeout"
    job.mkdir()
    _write_request(job, b"slow input")
    process = MagicMock(pid=2345)
    process.wait.side_effect = [subprocess.TimeoutExpired("parser", 600), 0]
    with patch("services.material_sandbox.subprocess.Popen", return_value=process), patch(
        "services.material_sandbox.os.killpg", create=True,
    ) as kill:
        assert process_with_deadline(tmp_path, 600)
    import os

    if os.name == "posix":
        kill.assert_called_once()
    else:
        process.kill.assert_called_once()
    result = json.loads((job / "parse-result.json").read_text())
    assert result["error_code"] == "material_parse_timeout" and result["retryable"]
    assert not (job / "parse-request.json").exists()


def test_empty_parse_is_reported_as_no_text_not_completed(tmp_path):
    from services.material_sandbox import process_one_request

    job = tmp_path / "empty"
    job.mkdir()
    _write_request(job, b" ")
    with patch("services.material_sandbox.get_settings", return_value=_settings()), patch(
        "services.unstructured_material.extract_document", return_value=_document(""),
    ):
        assert process_one_request(tmp_path)
    result = json.loads((job / "parse-result.json").read_text())
    assert result["status"] == "failed"
    assert result["error_code"] == "material_no_extractable_text"
