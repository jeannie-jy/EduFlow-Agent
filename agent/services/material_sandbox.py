"""Credential-free filesystem consumer for untrusted material parsing."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

from pypdf.errors import PdfReadError

from api.materials import (
    ALLOWED_EXTENSIONS,
    _parse_material_path,
    _validate_parsed_result,
)
from config import get_settings
from services.unstructured_material import ExtractionTooLargeError, ParserDependencyError

logger = logging.getLogger(__name__)
SANDBOX_ID = os.getenv("EDUFLOW_MATERIAL_SANDBOX_ID") or socket.gethostname()


class MaterialIntegrityError(RuntimeError):
    """The downloaded source changed after the privileged worker approved it."""


class MaterialIndexNoTextError(MaterialIntegrityError):
    """No extractable text was found; OCR or another source is required."""


class MaterialIndexTooLargeError(MaterialIntegrityError):
    """The extracted text exceeds the bounded sandbox exchange."""


def verify_parser_runtime() -> None:
    """Fail at sandbox startup rather than on the first user upload."""
    import nltk
    import unstructured.partition.pdf as pdf_module
    from pypdf import PdfReader  # noqa: F401
    from unstructured.partition.docx import partition_docx  # noqa: F401
    from unstructured.partition.md import partition_md  # noqa: F401
    from unstructured.partition.pdf import partition_pdf  # noqa: F401
    from unstructured.partition.pptx import partition_pptx  # noqa: F401

    from services.unstructured_pdf_fast import preserve_pdf_elements

    # The narrowly pinned fast-parser shim must be compatible before we claim
    # that this sandbox can safely preserve uploaded PDF source text.
    with preserve_pdf_elements(pdf_module):
        pass

    for executable in ("pdfinfo", "tesseract"):
        if shutil.which(executable) is None:
            raise ParserDependencyError(f"Missing parser executable: {executable}")
    languages = subprocess.run(
        ["tesseract", "--list-langs"], capture_output=True, text=True, check=True,
        timeout=10,
    ).stdout
    if not {"chi_sim", "eng"}.issubset(set(languages.splitlines())):
        raise ParserDependencyError("Missing Tesseract chi_sim/eng language packs")
    nltk.data.find("tokenizers/punkt_tab")
    nltk.data.find("taggers/averaged_perceptron_tagger_eng")


def process_one_request(root: Path, *, job_dir: Path | None = None) -> bool:
    """Claim, validate and parse one request without external service access."""
    resolved_root = root.resolve()
    requests = [job_dir / "parse-request.json"] if job_dir is not None else root.glob("*/parse-request.json")
    for request_path in requests:
        job_dir = request_path.parent.resolve()
        if not job_dir.is_relative_to(resolved_root):
            continue
        claimed = job_dir / f"parse-request.claimed-{SANDBOX_ID}.json"
        try:
            request_path.replace(claimed)
        except OSError:
            continue

        attempt_id = "unknown"
        try:
            request = json.loads(claimed.read_text(encoding="utf-8"))
            attempt_id = str(request["attempt_id"])
            source_name = str(request["source_name"])
            if Path(source_name).name != source_name:
                raise MaterialIntegrityError("Unsafe material source path")
            source_path = (job_dir / source_name).resolve()
            if (
                not source_path.is_relative_to(job_dir)
                or source_path.suffix.lower() not in ALLOWED_EXTENSIONS
                or not source_path.is_file()
            ):
                raise MaterialIntegrityError(
                    "Material source is missing or unsupported"
                )
            settings = get_settings()
            if source_path.stat().st_size > settings.upload_max_size_bytes:
                raise MaterialIntegrityError("Material source exceeds the upload limit")
            expected_sha256 = str(request.get("source_sha256", ""))
            actual_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
            if len(expected_sha256) != 64 or expected_sha256 != actual_sha256:
                raise MaterialIntegrityError("Material source integrity check failed")
            operation = request.get("operation", "parse")
            if operation == "parse":
                if source_path.suffix.lower() in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
                    from services.unstructured_material import extract_document, validate_document

                    document = validate_document(extract_document(source_path, parser_version=request.get("parser_version")))
                    if not document["sections"]:
                        raise MaterialIndexNoTextError("No extractable text")
                    encoded = json.dumps(document, ensure_ascii=False).encode("utf-8")
                    if len(encoded) > settings.material_index_result_max_bytes:
                        raise MaterialIndexTooLargeError("Material extraction exceeds its limit")
                    output_tmp = job_dir / f".extraction-{attempt_id}.tmp"
                    output_tmp.write_bytes(encoded)
                    output_tmp.replace(job_dir / "extraction.json")
                    result = {
                        "attempt_id": attempt_id, "status": "completed",
                        "extraction_sha256": hashlib.sha256(encoded).hexdigest(),
                        "extraction_size_bytes": len(encoded), "retryable": False,
                    }
                else:
                    parsed = _validate_parsed_result(_parse_material_path(source_path))
                    encoded = json.dumps(parsed, ensure_ascii=False).encode("utf-8")
                    if len(encoded) > settings.material_parse_result_max_bytes:
                        raise MaterialIntegrityError("Material parse result exceeds its limit")
                    result = {
                        "attempt_id": attempt_id, "status": "completed",
                        "parsed_result": parsed, "error": None, "retryable": False,
                    }
            elif operation == "index":
                from services.material_indexing import extract_index_chunks

                if source_path.suffix.lower() not in {".pdf", ".pptx", ".docx", ".md", ".txt"}:
                    raise MaterialIntegrityError("Material type is not indexable")
                index_data = extract_index_chunks(source_path, parser_version=request.get("parser_version"))
                if not index_data["chunks"]:
                    raise MaterialIndexNoTextError("No extractable text")
                encoded = json.dumps(index_data, ensure_ascii=False).encode("utf-8")
                if len(encoded) > settings.material_index_result_max_bytes:
                    raise MaterialIndexTooLargeError("Material index result exceeds its limit")
                output_tmp = job_dir / f".index-chunks-{attempt_id}.tmp"
                output_tmp.write_bytes(encoded)
                output_tmp.replace(job_dir / "index-chunks.json")
                result = {
                    "attempt_id": attempt_id,
                    "status": "completed",
                    "index_sha256": hashlib.sha256(encoded).hexdigest(),
                    "index_size_bytes": len(encoded),
                    "index_chunk_count": len(index_data["chunks"]),
                    "error": None,
                    "retryable": False,
                }
            else:
                raise MaterialIntegrityError("Unsupported material operation")
        except MaterialIndexNoTextError:
            result = {
                "attempt_id": attempt_id, "status": "failed", "parsed_result": None,
                "error": "Material has no extractable text",
                "error_code": (
                    "material_ocr_no_text" if source_path.suffix.lower() == ".pdf"
                    else "material_no_extractable_text"
                ), "retryable": False,
            }
        except MaterialIndexTooLargeError:
            result = {
                "attempt_id": attempt_id, "status": "failed", "parsed_result": None,
                "error": "Extracted material exceeds the indexing limit",
                "error_code": "material_index_too_large", "retryable": False,
            }
        except ParserDependencyError as exc:
            result = {
                "attempt_id": attempt_id, "status": "failed", "error": str(exc)[:200],
                "error_code": "material_dependency_missing", "retryable": False,
            }
        except ExtractionTooLargeError:
            result = {
                "attempt_id": attempt_id, "status": "failed",
                "error": "Extracted material exceeds the supported limit",
                "error_code": "material_result_too_large", "retryable": False,
            }
        except (ImportError, ModuleNotFoundError) as exc:
            result = {
                "attempt_id": attempt_id, "status": "failed", "error": str(exc),
                "error_code": "material_dependency_missing", "retryable": False,
            }
        except (ValueError, zipfile.BadZipFile, PdfReadError) as exc:
            result = {
                "attempt_id": attempt_id, "status": "failed", "error": str(exc)[:200],
                "error_code": "material_corrupt_or_oversized", "retryable": False,
            }
        except MaterialIntegrityError as exc:
            logger.warning(
                "material sandbox request rejected: job=%s reason=%s",
                job_dir.name,
                type(exc).__name__,
            )
            result = {
                "attempt_id": attempt_id,
                "status": "failed",
                "parsed_result": None,
                "error": "Material sandbox input failed integrity checks",
                "error_code": "material_integrity_failed",
                "retryable": False,
            }
        except Exception:
            logger.exception("material sandbox parse failed: job=%s", job_dir.name)
            result = {
                "attempt_id": attempt_id,
                "status": "failed",
                "parsed_result": None,
                "error": "Material sandbox parsing failed",
                "error_code": "material_parse_failed",
                "retryable": True,
            }

        result_tmp = job_dir / f".parse-result-{attempt_id}.tmp"
        result_tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        result_tmp.replace(job_dir / "parse-result.json")
        claimed.unlink(missing_ok=True)
        return True
    return False


def process_with_deadline(root: Path, timeout: float) -> bool:
    """One disposable process per file; kill OCR descendants at the deadline."""
    request_path = next(root.glob("*/parse-request.json"), None)
    if request_path is None:
        return False
    job_dir = request_path.parent.resolve()
    if not job_dir.is_relative_to(root.resolve()):
        return False
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        attempt_id = str(request.get("attempt_id", "unknown"))[:200]
    except (OSError, ValueError, AttributeError):
        attempt_id = "unknown"
    process = subprocess.Popen(
        [sys.executable, "-m", "services.material_sandbox", "--process-one", str(root), str(job_dir)],
        start_new_session=os.name == "posix",
    )
    error_code = None
    try:
        returncode = process.wait(timeout=timeout)
        if returncode != 0:
            error_code = "material_parse_failed"
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait(timeout=10)
        error_code = "material_parse_timeout"
    if error_code and job_dir.is_dir():
        result = {"attempt_id": attempt_id, "status": "failed", "error_code": error_code,
                  "error": "Local parser stopped before completing the document", "retryable": True}
        try:
            # The privileged worker may already have removed an expired attempt.
            temporary = job_dir / ".deadline-result.tmp"
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(job_dir / "parse-result.json")
            (job_dir / f"parse-request.claimed-{SANDBOX_ID}.json").unlink(missing_ok=True)
            request_path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    return True


async def run_sandbox() -> None:
    verify_parser_runtime()
    settings = get_settings()
    root = settings.material_sandbox_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    logger.info("credential-free material parser sandbox started")
    while True:
        if not await asyncio.to_thread(process_with_deadline, root, settings.material_parse_timeout_seconds):
            await asyncio.sleep(settings.task_worker_poll_seconds)


def main() -> None:
    if len(sys.argv) == 4 and sys.argv[1] == "--process-one":
        process_one_request(Path(sys.argv[2]), job_dir=Path(sys.argv[3]))
        return
    asyncio.run(run_sandbox())


if __name__ == "__main__":
    main()
