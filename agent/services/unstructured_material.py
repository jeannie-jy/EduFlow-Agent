"""Local, credential-free document partitioning shared by preview and indexing."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import tempfile
import zipfile
from pathlib import Path

from services.knowledge_library import split_text
from services.material_indexing import MAX_INDEX_CHARS, MAX_INDEX_CHUNKS, validate_index_result

PARSER_VERSION = "unstructured-v2"
READABLE_PARSER_VERSIONS = frozenset({"unstructured-v1", PARSER_VERSION, "structured-v3"})
INDEXABLE = frozenset({".pdf", ".pptx", ".docx", ".md", ".txt"})


class ParserDependencyError(RuntimeError):
    pass


class ExtractionTooLargeError(ValueError):
    pass


def _partition(path: Path, *, strategy: str | None = None):
    try:
        suffix = path.suffix.lower()
        if suffix in {".docx", ".pptx"}:
            from api.materials import _pptx_archive_is_safe

            with zipfile.ZipFile(path) as archive:
                if not _pptx_archive_is_safe(archive):
                    raise ValueError("Office archive failed safety validation")
                if suffix == ".docx":
                    info = archive.getinfo("word/document.xml")
                    if info.file_size > 20 * 1024 * 1024:
                        raise ValueError("DOCX document XML exceeds the indexing limit")
                    payload = archive.read(info).upper()
                    if b"<!DOCTYPE" in payload or b"<!ENTITY" in payload:
                        raise ValueError("DOCX document XML declarations are not allowed")
        if suffix == ".pdf":
            # Static local plugin only; never accept an uploaded document's
            # choice of OCR code or a cloud OCR backend.
            os.environ["OCR_AGENT"] = "services.material_ocr.PageTextOCRAgent"
            os.environ["OCR_AGENT_MODULES_WHITELIST"] = "services.material_ocr"
            from unstructured.partition.utils.constants import OCR_AGENT_MODULES_WHITELIST

            # Startup verification may have imported this static whitelist
            # before partitioning. Register exactly our trusted local module.
            if "services.material_ocr" not in OCR_AGENT_MODULES_WHITELIST:
                OCR_AGENT_MODULES_WHITELIST.append("services.material_ocr")
            import unstructured.partition.pdf as pdf_module

            from services.unstructured_pdf_fast import preserve_pdf_elements

            with preserve_pdf_elements(pdf_module):
                return pdf_module.partition_pdf(
                    filename=str(path), strategy=strategy or "fast", languages=["chi_sim", "eng"],
                )
        if suffix == ".pptx":
            from unstructured.partition.pptx import partition_pptx

            return partition_pptx(filename=str(path))
        if suffix == ".docx":
            from unstructured.partition.docx import partition_docx

            return partition_docx(filename=str(path))
        if suffix == ".md":
            from unstructured.partition.md import partition_md

            return partition_md(filename=str(path))
        if suffix == ".txt":
            from unstructured.partition.text import partition_text

            return partition_text(filename=str(path))
    except (ImportError, ModuleNotFoundError) as exc:
        raise ParserDependencyError(f"Missing local document parser dependency: {exc.name}") from exc
    except LookupError as exc:
        raise ParserDependencyError("Missing local parser language resource") from exc
    raise ValueError(f"unsupported indexable material type: {path.suffix}")


def _element_text(element: object) -> str:
    return str(getattr(element, "text", "") or "").strip()


def _element_page(element: object) -> int | None:
    value = getattr(getattr(element, "metadata", None), "page_number", None)
    return value if isinstance(value, int) and value > 0 else None


def _append_element(section: dict, element: object) -> None:
    body = _element_text(element)
    if not body:
        return
    prefix = "\n" if section["content"] else ""
    start = len(section["content"]) + len(prefix)
    section["content"] += prefix + body
    span = {"start": start, "end": start + len(body), "category": getattr(element, "category", type(element).__name__)}
    depth = getattr(getattr(element, "metadata", None), "category_depth", None)
    if type(depth) is int and 0 <= depth < 8:
        span["heading_level"] = depth + 1
    coordinates = getattr(getattr(element, "metadata", None), "coordinates", None)
    if coordinates is not None and callable(getattr(coordinates, "to_dict", None)):
        data = coordinates.to_dict()
        points = data.get("points") if isinstance(data, dict) else None
        if (isinstance(points, (list, tuple)) and 2 <= len(points) <= 4
                and all(isinstance(point, (list, tuple)) and len(point) == 2
                        and all(isinstance(value, (int, float)) and math.isfinite(value) for value in point) for point in points)):
            span["coordinates"] = {"points": [[float(value) for value in point] for point in points],
                                   "system": str(data.get("system", "unknown"))[:80]}
            for key in ("layout_width", "layout_height"):
                value = data.get(key)
                if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
                    span["coordinates"][key] = float(value)
    section.setdefault("element_spans", []).append(span)


def _pdf_sections(path: Path, *, structured: bool = False) -> tuple[list[dict], list[str]]:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:
        raise ParserDependencyError("Missing pypdf") from exc
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF is not supported")
    page_count = len(reader.pages)
    by_page: dict[int, list[object]] = {page: [] for page in range(1, page_count + 1)}
    warnings: list[str] = []
    for element in _partition(path, strategy="fast"):
        text = _element_text(element)
        page = _element_page(element)
        if text and page is not None and page in by_page:
            by_page[page].append(element)
        elif text:
            warnings.append("pdf:unlocated_element_dropped")
    sections: list[dict[str, str]] = []
    for page in range(1, page_count + 1):
        elements = by_page[page]
        content = "\n".join(_element_text(item) for item in elements).strip()
        if structured and reader.pages[page - 1].rotation:
            warnings.append(f"page:{page}:rotated_text_review_required")
        if len("".join(content.split())) < 40:
            writer = PdfWriter()
            writer.add_page(reader.pages[page - 1])
            single = io.BytesIO()
            writer.write(single)
            single.seek(0)
            try:
                from unstructured.partition.pdf import partition_pdf

                ocr = partition_pdf(file=single, strategy="ocr_only", languages=["chi_sim", "eng"])
                ocr_content = "\n".join(filter(None, (_element_text(item) for item in ocr))).strip()
                if ocr_content:
                    content = ocr_content
                    elements = [item for item in ocr if _element_text(item)]
            except (ImportError, ModuleNotFoundError) as exc:
                raise ParserDependencyError(f"Missing OCR dependency: {exc.name}") from exc
        if content:
            section = {"section": f"第 {page} 页", "locator": f"page:{page}", "content": content}
            if structured:
                section["content"] = ""
                for element in elements:
                    _append_element(section, element)
                if "�" in section["content"]:
                    warnings.append(f"page:{page}:damaged_glyph_review_required")
            sections.append(section)
        else:
            warnings.append(f"page:{page}:ocr_no_text")
    return sections, warnings


def _office_sections(path: Path) -> tuple[list[dict], list[str]]:
    sections, warnings, current = [], [], None
    for element in _partition(path):
        body = _element_text(element)
        if not body:
            continue
        if path.suffix.lower() == ".pptx":
            page = _element_page(element)
            if page is None:
                warnings.append("slide:unknown:unlocated_element_dropped")
                continue
            locator, title = f"slide:{page}", f"幻灯片 {page}"
        else:
            title_element = getattr(element, "category", "") == "Title"
            locator = f"section:{len(sections) + 1}" if current is None or title_element else current["locator"]
            title = body[:500] if title_element else current["section"] if current else "正文"
        if current is None or current["locator"] != locator:
            current = {"section": title, "locator": locator, "content": ""}
            sections.append(current)
        _append_element(current, element)
    return sections, warnings


def active_parser_version() -> str:
    from config import get_settings

    return "structured-v3" if getattr(get_settings(), "structured_material_enabled", False) else PARSER_VERSION


def extract_document(path: Path, *, parser_version: str | None = None) -> dict:
    """Return a complete bounded, located extraction; never invoke a remote API."""
    suffix = path.suffix.lower()
    requested_version = parser_version or active_parser_version()
    if requested_version not in {PARSER_VERSION, "structured-v3"}:
        raise ValueError("Unsupported parser execution version")
    if suffix not in INDEXABLE:
        raise ValueError(f"unsupported indexable material type: {suffix}")
    if requested_version == "structured-v3" and suffix in {".md", ".txt"}:
        from services.structured_material import from_text

        raw = path.read_bytes()
        source_text = raw.decode("utf-8-sig")
        if len(source_text) > MAX_INDEX_CHARS:
            raise ExtractionTooLargeError("material text exceeds the indexing limit")
        format = "md" if suffix == ".md" else "rst" if re.search(r"^\.\.\s+[\w-]+::", source_text, re.M) else "txt"
        return validate_document(from_text(source_text, format=format, source_sha256=hashlib.sha256(raw).hexdigest()))
    if suffix == ".pdf":
        sections, warnings = _pdf_sections(path, structured=requested_version == "structured-v3")
    elif requested_version == "structured-v3":
        sections, warnings = _office_sections(path)
    else:
        sections, warnings = [], []
        heading = "正文"
        ordinal = 0
        current: dict[str, str] | None = None
        heading_pending = True
        pending_heading: str | None = None
        for element in _partition(path):
            content = _element_text(element)
            if not content:
                continue
            category = getattr(element, "category", type(element).__name__)
            page = _element_page(element)
            if suffix == ".pptx":
                if page is None:
                    warnings.append("slide:unknown:unlocated_element_dropped")
                    continue
                locator = f"slide:{page}"
                title = f"幻灯片 {page}"
            else:
                if category in {"Title", "Header"}:
                    if pending_heading:
                        ordinal += 1
                        sections.append({"section": heading, "locator": f"section:{ordinal}",
                                         "content": pending_heading})
                    heading = content[:500]
                    heading_pending = True
                    pending_heading = content
                    continue
                locator = f"section:{ordinal + 1}" if heading_pending or current is None else current["locator"]
                title = heading
            if current is None or current["locator"] != locator:
                ordinal += 1
                if suffix != ".pptx":
                    locator = f"section:{ordinal}"
                full_content = f"{pending_heading}\n{content}" if pending_heading and suffix != ".pptx" else content
                current = {"section": title, "locator": locator, "content": full_content}
                sections.append(current)
                heading_pending = False
                pending_heading = None
            else:
                current["content"] += "\n" + content
        if pending_heading and suffix != ".pptx":
            ordinal += 1
            sections.append({"section": heading, "locator": f"section:{ordinal}", "content": pending_heading})
    total = sum(len(section["content"]) for section in sections)
    if total > MAX_INDEX_CHARS:
        raise ExtractionTooLargeError("material text exceeds the indexing limit")
    if not sections:
        warnings.append("no_extractable_text")
    document = {"parser_version": PARSER_VERSION, "sections": sections, "warnings": warnings, "total_chars": total}
    if requested_version == "structured-v3":
        from services.structured_material import annotate_sections

        document = annotate_sections(document, source_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return validate_document(document)


def validate_document(value: object) -> dict:
    if not isinstance(value, dict) or value.get("parser_version") not in READABLE_PARSER_VERSIONS:
        raise ValueError("Invalid extraction version")
    sections = value.get("sections")
    warnings = value.get("warnings")
    total = value.get("total_chars")
    if not isinstance(sections, list) or len(sections) > MAX_INDEX_CHUNKS:
        raise ValueError("Invalid extraction sections")
    if not isinstance(warnings, list) or len(warnings) > 10_000 or any(
        not isinstance(item, str) or len(item) > 200 for item in warnings
    ):
        raise ValueError("Invalid extraction warnings")
    if not isinstance(total, int) or total < 0 or total > MAX_INDEX_CHARS:
        raise ValueError("Invalid extraction length")
    actual = 0
    for section in sections:
        if not isinstance(section, dict) or any(not isinstance(section.get(key), str) for key in ("section", "locator", "content")):
            raise ValueError("Invalid extraction section")
        if len(section["section"]) > 500 or len(section["locator"]) > 100 or not section["content"].strip():
            raise ValueError("Invalid extraction section boundary")
        if not re.fullmatch(r"(?:page|slide|section):[1-9][0-9]*", section["locator"]):
            raise ValueError("Invalid extraction locator")
        actual += len(section["content"])
    if actual != total:
        raise ValueError("Extraction character count mismatch")
    if value["parser_version"] == "structured-v3":
        from services.structured_material import validate_structure

        validate_structure(value)
    return value


def chunks_from_document(document: dict, *, source_filename: str = "") -> dict:
    if Path(source_filename).suffix.lower() == ".py" and len(document["sections"]) == 1:
        from services.source_function_ranking import python_function_ranges
        from services.structured_material import exact_slices

        section = document["sections"][0]
        content = section["content"]
        if python_function_ranges(content):
            parent = hashlib.sha256(f"{section['locator']}\0{content}".encode()).hexdigest()
            chunks = [{"section": section["section"][:500], "locator": f"{section['locator']};char:{start}-{end}",
                       "content": excerpt, "content_kind": "code", "parent_key": parent,
                       "block_id": parent, "heading_path": []}
                      for start, end, excerpt in exact_slices(content, 0, len(content), preserve_whitespace=True)]
            return validate_index_result({"chunks": chunks, "warnings": document["warnings"],
                                          "total_chars": document["total_chars"]})
    if document.get("parser_version") == "structured-v3":
        from services.structured_material import chunks_from_structure

        return chunks_from_structure(document)
    chunks: list[dict[str, str]] = []
    for section in document["sections"]:
        for part in split_text(section["content"]):
            if len(chunks) >= MAX_INDEX_CHUNKS:
                raise ExtractionTooLargeError("material chunk count exceeds the indexing limit")
            chunks.append({
                "section": section["section"][:500],
                "locator": f"{section['locator']};{part['locator']}",
                "content": part["content"],
            })
    return validate_index_result({"chunks": chunks, "warnings": document["warnings"], "total_chars": document["total_chars"]})


def preview_from_document(document: dict) -> dict:
    from api.materials import _extract_topics_from_text, _validate_parsed_result

    if document.get("source_package"):
        preview_parts = []
        for section in document["sections"]:
            for block in section["blocks"]:
                if block["indexable"]:
                    label = " / ".join(block["heading_path"])
                    preview_parts.append(f"章节定位（不是独立事实）：{label}\n" + section["content"][block["start"]:block["end"]])
        preview = "\n".join(preview_parts)[:100_000]
    else:
        preview = "\n".join(section["content"] for section in document["sections"])[:100_000]
    return _validate_parsed_result({"raw_text": preview, "topics": _extract_topics_from_text(preview)})


async def load_document_artifact(key: str, expected_sha256: str, max_bytes: int) -> dict:
    """Recheck persisted extraction integrity before using it for an index."""
    from services.artifact_store import get_artifact_store

    with tempfile.TemporaryDirectory(prefix="eduflow-index-cache-") as temp_dir:
        path = Path(temp_dir) / "extraction.json"
        await get_artifact_store().get_file(key, path)
        if path.stat().st_size > max_bytes:
            raise ValueError("Material extraction exceeds its limit")
        encoded = path.read_bytes()
    if hashlib.sha256(encoded).hexdigest() != expected_sha256:
        raise ValueError("Material extraction digest mismatch")
    return validate_document(json.loads(encoded))
