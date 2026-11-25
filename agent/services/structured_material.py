"""Credential-free source blocks and exact citation slices for material v3.

Source directives are data: dependencies are recorded, never fetched/executed.
Headings and authoring metadata remain visible in the extraction but are not
independent retrieval candidates. Every leaf points into canonical source text.
"""

from __future__ import annotations

import hashlib
import math
import re

VERSION = "structured-v3"
KINDS = frozenset({"paragraph", "code", "formula", "table", "caption", "heading", "metadata", "directive"})
INDEX_KINDS = frozenset({"paragraph", "code", "formula", "table", "caption"})
_DIRECTIVE = re.compile(r"^\.\.\s+([\w-]+)::\s*(.*)$")
_FIELD = re.compile(r"^:(\w+):(?:\s|$)")
_METADATA_FIELDS = frozenset({"author", "title", "institution", "requires", "satisfies", "topic", "keyword",
                              "naturallanguage", "programminglanguage", "description", "type", "long_name",
                              "links", "scripts", "output", "tag", "align"})
_LICENSE = re.compile(r"^(?:Copyright\s*\(c\)|Permission is hereby granted|THE SOFTWARE IS PROVIDED|"
                      r"OpenDSA Project|Distributed under the MIT License)", re.I)


def _identity(*parts: object) -> str:
    return hashlib.sha256("\0".join(str(part) for part in parts).encode()).hexdigest()


def blocks_from_text(text: str, *, source_sha256: str, locator: str, format: str) -> tuple[list[dict], list[str]]:
    lines = text.splitlines(keepends=True)
    offsets, position = [], 0
    for line in lines:
        offsets.append(position)
        position += len(line)
    offsets.append(len(text))
    blocks, warnings, headings, adornments = [], [], [], []
    license_region = False

    def emit(first: int, last: int, kind: str, *, dependency: dict | None = None):
        start, end = offsets[first], offsets[last]
        raw = text[start:end]
        start += len(raw) - len(raw.lstrip("\r\n"))
        end -= len(raw) - len(raw.rstrip("\r\n"))
        if not text[start:end].strip():
            return
        path = [name for _, name in headings]
        block = {"block_id": _identity(source_sha256, locator, start, end, kind), "kind": kind,
                 "start": start, "end": end, "heading_path": path,
                 "parent_key": _identity(source_sha256, *path), "indexable": kind in INDEX_KINDS}
        if dependency:
            block["dependency"] = dependency
        blocks.append(block)

    def heading_at(index: int):
        line = lines[index].strip()
        if format == "md" and (match := re.match(r"^(#{1,6})\s+(.+)$", line)):
            return len(match[1]), match[2], index + 1
        if index + 1 < len(lines) and line and not line.startswith(("..", ":")):
            underline = lines[index + 1].strip()
            if re.fullmatch(r"([=~^*+#-])\1{2,}", underline) and len(underline) >= len(line):
                mark = underline[0]
                if mark not in adornments:
                    adornments.append(mark)
                return adornments.index(mark) + 1, line, index + 2
        return None

    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        heading = heading_at(index)
        if heading:
            license_region = False
            level, name, end = heading
            headings[:] = [(depth, title) for depth, title in headings if depth < level]
            headings.append((level, name[:200]))
            emit(index, end, "heading")
            index = end
            continue
        if format == "md" and (fence := re.match(r"^(`{3,}|~{3,})", line)):
            end = index + 1
            while end < len(lines) and not re.fullmatch(re.escape(fence[1]) + r"\s*", lines[end].strip()):
                end += 1
            if end == len(lines):
                warnings.append("unterminated_code_fence")
            else:
                end += 1
            emit(index, end, "code")
            index = end
            continue
        directive = _DIRECTIVE.match(line) if format == "rst" else None
        if directive or (format == "rst" and line.startswith("..")):
            end = index + 1
            while end < len(lines) and (not lines[end].strip() or lines[end][0].isspace()):
                end += 1
            name, target = (directive[1].casefold(), directive[2]) if directive else ("comment", "")
            kind = "formula" if name == "math" else "code" if name in {"code", "code-block"} else "metadata"
            dependency = None
            if name in {"codeinclude", "literalinclude", "include", "inlineav", "avembed", "image", "figure"}:
                kind = "directive"
                dependency = {"kind": name, "target": target[:300], "status": "missing"}
                warnings.append(f"dependency_missing:{name}:{target[:120]}")
            emit(index, end, kind, dependency=dependency)
            index = end
            continue
        field = _FIELD.match(line)
        if line == "|":
            emit(index, index + 1, "metadata")  # RST layout spacer, not a teaching fact.
            index += 1
            continue
        if format == "rst" and field and field[1] in _METADATA_FIELDS:
            emit(index, index + 1, "metadata")
            index += 1
            continue
        end = index + 1
        while end < len(lines) and lines[end].strip():
            if heading_at(end) or (format == "rst" and (lines[end].lstrip().startswith("..") or _FIELD.match(lines[end].strip()))):
                break
            if format == "md" and re.match(r"^(`{3,}|~{3,})", lines[end].strip()):
                break
            end += 1
        if _LICENSE.match(line):
            license_region = True
        kind = "metadata" if license_region else "table" if line.startswith("|") else "paragraph"
        emit(index, end, kind)
        index = end
    return blocks, warnings


def from_text(text: str, *, format: str, source_sha256: str | None = None) -> dict:
    if format not in {"rst", "md", "txt"}:
        raise ValueError("Unsupported structured text format")
    if source_sha256 is None:
        source_sha256 = hashlib.sha256(text.encode()).hexdigest()
    blocks, warnings = blocks_from_text(text, source_sha256=source_sha256, locator="section:1", format=format)
    return {"parser_version": VERSION, "source_sha256": source_sha256,
            "sections": [{"section": "正文", "locator": "section:1", "content": text, "blocks": blocks}] if text.strip() else [],
            "warnings": warnings, "total_chars": len(text) if text.strip() else 0}


def annotate_sections(document: dict, *, source_sha256: str) -> dict:
    """Add structural ranges to located PDF/Office extraction without changing text."""
    sections, warnings = [], list(document["warnings"])
    heading_path, heading_levels = [], []
    categories = {"Title": "heading", "Header": "metadata", "Footer": "metadata",
                  "CodeSnippet": "code", "Formula": "formula", "Equation": "formula",
                  "Table": "table", "FigureCaption": "caption", "ImageCaption": "caption"}
    for section in document["sections"]:
        elements = section.get("element_spans")
        if elements is None:
            blocks, extra = blocks_from_text(section["content"], source_sha256=source_sha256,
                                            locator=section["locator"], format="txt")
        else:
            blocks, extra = [], []
            for element in elements:
                start, end = element["start"], element["end"]
                body = section["content"][start:end]
                kind = categories.get(element["category"], "paragraph")
                if _LICENSE.match(body) or (kind == "heading" and re.search(r"^.*(?:School of|学院).*$", body, re.I)):
                    kind = "metadata"
                if kind == "heading":
                    level = element.get("heading_level", 1)
                    heading_levels = [(depth, title) for depth, title in heading_levels if depth < level]
                    heading_levels.append((level, body[:200]))
                    heading_path = [title for _, title in heading_levels]
                blocks.append({"block_id": _identity(source_sha256, section["locator"], start, end, kind),
                               "kind": kind, "start": start, "end": end, "heading_path": list(heading_path),
                               "parent_key": _identity(source_sha256, *heading_path), "indexable": kind in INDEX_KINDS,
                               **({"coordinates": element["coordinates"]} if element.get("coordinates") else {})})
        clean = {key: value for key, value in section.items() if key != "element_spans"}
        sections.append({**clean, "blocks": blocks})
        warnings.extend(extra)
    return {**document, "parser_version": VERSION, "source_sha256": source_sha256,
            "sections": sections, "warnings": warnings}


def validate_structure(document: dict) -> None:
    source = document.get("source_sha256")
    if not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source):
        raise ValueError("Invalid structured source checksum")
    seen = set()
    count = 0
    for section in document["sections"]:
        origin = section.get("source_origin")
        if origin is not None:
            encoded = section["content"].encode("utf-8")
            if (not isinstance(document.get("source_package"), dict) or not isinstance(origin, dict)
                    or origin.get("sha256") != hashlib.sha256(encoded).hexdigest()
                    or type(origin.get("bytes")) is not int or origin["bytes"] != len(encoded)
                    or not isinstance(origin.get("path"), str) or not origin["path"]):
                raise ValueError("Invalid package source origin")
        if not isinstance(section.get("blocks"), list):
            raise ValueError("Structured blocks required")
        previous_end = 0
        for block in section["blocks"]:
            count += 1
            if count > 100_000 or not isinstance(block, dict):
                raise ValueError("Invalid block count")
            kind, start, end, path = (block.get(key) for key in ("kind", "start", "end", "heading_path"))
            if (not isinstance(kind, str) or kind not in KINDS or type(start) is not int or type(end) is not int
                    or not previous_end <= start < end <= len(section["content"])
                    or not isinstance(path, list) or len(path) > 8
                    or any(not isinstance(name, str) or not name or len(name) > 200 for name in path)
                    or block.get("indexable") is not (kind in INDEX_KINDS)):
                raise ValueError("Invalid structured block range or role")
            expected_id = _identity(source, section["locator"], start, end, kind)
            if block.get("block_id") != expected_id or expected_id in seen or block.get("parent_key") != _identity(source, *path):
                raise ValueError("Invalid structured identity")
            dependency = block.get("dependency")
            if dependency is not None and (kind != "directive" or not isinstance(dependency, dict)
                                           or dependency.get("status") not in {"missing", "partial", "resolved"}
                                           or not isinstance(dependency.get("target"), str) or len(dependency["target"]) > 300):
                raise ValueError("Invalid dependency receipt")
            if dependency is not None and dependency.get("status") != "missing":
                package = document.get("source_package")
                if (not isinstance(package, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(package.get("manifest_sha256", "")))
                        or dependency.get("package_manifest_sha256") != package["manifest_sha256"]
                        or package.get("script_execution") is not False):
                    raise ValueError("Resolved dependency requires an approved offline package")
            coordinates = block.get("coordinates")
            if coordinates is not None:
                points = coordinates.get("points") if isinstance(coordinates, dict) else None
                if (not isinstance(points, list) or not 2 <= len(points) <= 4
                        or not isinstance(coordinates.get("system"), str) or len(coordinates["system"]) > 80
                        or any(not isinstance(point, list) or len(point) != 2
                               or any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in point) for point in points)
                        or any(not isinstance(coordinates[key], (int, float)) or not math.isfinite(coordinates[key]) or coordinates[key] <= 0
                               for key in ("layout_width", "layout_height") if key in coordinates)):
                    raise ValueError("Invalid element coordinates")
            seen.add(expected_id)
            previous_end = end


def exact_slices(text: str, start: int, end: int, *, max_chars: int = 900, overlap: int = 100,
                 preserve_whitespace: bool = False):
    """Never normalize whitespace before deriving canonical char offsets."""
    if not 0 <= start <= end <= len(text) or not 0 <= overlap < max_chars <= 1200:
        raise ValueError("Invalid exact slice bounds")
    while start < end:
        stop = min(start + max_chars, end)
        if stop < end:
            boundary = text.rfind("\n", start + max_chars // 2, stop)
            if boundary > start:
                stop = boundary + 1
        first, last = start, stop
        if not preserve_whitespace:
            while first < last and text[first].isspace():
                first += 1
            while last > first and text[last - 1].isspace():
                last -= 1
        if text[first:last].strip():
            yield first, last, text[first:last]
        if stop == end:
            break
        start = max(start + 1, stop - overlap)


def chunks_from_structure(document: dict) -> dict:
    from services.material_indexing import validate_index_result

    validate_structure(document)
    chunks = []
    for section in document["sections"]:
        for block in section["blocks"]:
            if not block["indexable"]:
                continue
            for start, end, content in exact_slices(section["content"], block["start"], block["end"]):
                chunks.append({"section": " / ".join(block["heading_path"])[:500] or section["section"],
                               "locator": f"{section['locator']};char:{start}-{end}", "content": content,
                               "content_kind": block["kind"], "parent_key": block["parent_key"],
                               "heading_path": block["heading_path"], "block_id": block["block_id"]})
    return validate_index_result({"chunks": chunks, "warnings": document["warnings"], "total_chars": document["total_chars"]})
