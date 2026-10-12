"""Offline extraction from an explicitly approved, byte-addressed source package.

Uploaded directives never invoke this API. The caller supplies a reviewed
manifest digest; files must be inside the package. No script is executed.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path, PurePosixPath

from services.structured_material import INDEX_KINDS, VERSION, _identity, blocks_from_text
from services.unstructured_material import validate_document


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _local_path(root: Path, path: str) -> Path:
    if (not isinstance(path, str) or not path or len(path) > 400 or "\\" in path or ":" in path
            or "\0" in path or PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts):
        raise ValueError("Invalid package-relative path")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("Package path escapes reviewed root")
    return resolved


def load_package(root: Path, expected_manifest_sha256: str) -> tuple[dict, dict[str, str]]:
    with (root / "package.json").open("rb") as stream:
        manifest_bytes = stream.read(500_001)
    if len(manifest_bytes) > 500_000 or _sha(manifest_bytes) != expected_manifest_sha256:
        raise ValueError("Approved package manifest mismatch")
    manifest = json.loads(manifest_bytes)
    if (manifest.get("schema_version") != "approved-source-package-v1" or manifest.get("download_complete") is not True
            or not isinstance(manifest.get("files"), list) or not 1 <= len(manifest["files"]) <= 50
            or not isinstance(manifest.get("roots"), dict) or not 1 <= len(manifest["roots"]) <= 20
            or not isinstance(manifest.get("bindings"), list) or len(manifest["bindings"]) > 100):
        raise ValueError("Invalid reviewed package")
    files, total = {}, 0
    for item in manifest["files"]:
        path = item["path"]
        if path in files:
            raise ValueError("Duplicate package file")
        if type(item.get("bytes")) is not int or not 0 < item["bytes"] <= 2_000_000:
            raise ValueError("Reviewed package file size invalid")
        with _local_path(root, path).open("rb") as stream:
            payload = stream.read(2_000_001)
        total += len(payload)
        if len(payload) > 2_000_000 or total > 20_000_000 or len(payload) != item["bytes"] or _sha(payload) != item["sha256"]:
            raise ValueError("Reviewed package file mismatch")
        files[path] = payload.decode("utf-8")
    if manifest.get("license_file") not in files:
        raise ValueError("Reviewed license missing")
    for name, path in manifest["roots"].items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name) or path not in files:
            raise ValueError("Invalid package lesson root")
    return manifest, files


def tagged_code_range(text: str, tag: str) -> tuple[int, int]:
    if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", tag):
        raise ValueError("Invalid code tag")
    def marker(label):
        return list(re.finditer(r"^[ \t]*/\*\s*\*{3}\s*" + label + r":\s*" + re.escape(tag)
                               + r"\s+\*{3}\s*\*/[ \t]*(?:\r?\n|$)", text, re.M))
    opening, closing = marker("ODSATag"), marker("ODSAendTag")
    if len(opening) != 1 or len(closing) != 1 or opening[0].end() >= closing[0].start():
        raise ValueError("Missing, repeated or inverted code markers")
    return opening[0].end(), closing[0].start()


def json_string_ranges(text: str) -> dict[tuple, tuple[int, int]]:
    """Locate original JSON string bodies, preserving escapes and char offsets."""
    json.loads(text)  # Syntax validation, never execution.
    decoder, spans = json.JSONDecoder(), {}

    def whitespace(position):
        while position < len(text) and text[position].isspace():
            position += 1
        return position

    def walk(position, path):
        position = whitespace(position)
        if len(path) > 20 or len(spans) > 20_000:
            raise ValueError("JSON package nesting budget")
        if text[position] == "{":
            position = whitespace(position + 1)
            seen = set()
            while text[position] != "}":
                key, end = decoder.raw_decode(text, position)
                if not isinstance(key, str) or key in seen:
                    raise ValueError("Invalid or duplicate translation key")
                seen.add(key)
                position = walk(whitespace(end) + 1, (*path, key))
                position = whitespace(position)
                if text[position] == ",":
                    position = whitespace(position + 1)
            return position + 1
        if text[position] == "[":
            position, index = whitespace(position + 1), 0
            while text[position] != "]":
                position = whitespace(walk(position, (*path, index)))
                index += 1
                if text[position] == ",":
                    position = whitespace(position + 1)
            return position + 1
        value, end = decoder.raw_decode(text, position)
        if isinstance(value, str):
            spans[path] = (position + 1, end - 1)
        return end

    walk(0, ())
    return spans


def static_message_ranges(text: str) -> tuple[list[dict], int]:
    import tree_sitter_javascript
    from tree_sitter import Language, Parser

    payload = text.encode("utf-8")
    tree = Parser(Language(tree_sitter_javascript.language())).parse(payload)
    if tree.root_node.has_error:
        raise ValueError("JavaScript syntax uncertain; static messages not imported")
    messages, dynamic = [], 0
    nodes = [tree.root_node]
    while nodes:
        node = nodes.pop()
        nodes.extend(reversed(node.named_children))
        if node.type != "call_expression":
            continue
        function = node.child_by_field_name("function")
        if function is None or function.type != "member_expression":
            continue
        prop, obj = function.child_by_field_name("property"), function.child_by_field_name("object")
        if (prop is None or payload[prop.start_byte:prop.end_byte] != b"umsg"
                or obj is None or payload[obj.start_byte:obj.end_byte] not in {b"av", b"jsav"}):
            continue
        args = node.child_by_field_name("arguments")
        if args is None or not args.named_children:
            dynamic += 1
            continue
        value = args.named_children[0]
        if value.type == "string":
            start = len(payload[:value.start_byte + 1].decode("utf-8"))
            end = len(payload[:value.end_byte - 1].decode("utf-8"))
            messages.append({"start": start, "end": end})
        elif value.type == "call_expression":
            name, arguments = value.child_by_field_name("function"), value.child_by_field_name("arguments")
            if (name is not None and payload[name.start_byte:name.end_byte] == b"interpret"
                    and arguments is not None and len(arguments.named_children) == 1
                    and arguments.named_children[0].type == "string"):
                literal = arguments.named_children[0]
                key = ast.literal_eval(payload[literal.start_byte:literal.end_byte].decode("utf-8"))
                if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
                    messages.append({"translation_key": key})
                    continue
            dynamic += 1
        else:
            dynamic += 1
    return messages, dynamic


def extract_source_package(root: Path, expected_manifest_sha256: str) -> tuple[dict[str, dict], dict]:
    manifest, files = load_package(root, expected_manifest_sha256)
    file_metadata = {item["path"]: item for item in manifest["files"]}
    documents, receipts = {}, []
    for name, root_path in manifest["roots"].items():
        source_sha = _identity(expected_manifest_sha256, name)
        blocks, warnings = blocks_from_text(files[root_path], source_sha256=source_sha, locator="section:1", format="rst")
        sections = [{"section": root_path, "locator": "section:1", "content": files[root_path], "blocks": blocks,
                     "source_origin": file_metadata[root_path]}]
        dependency_sections = {}

        def section_for(path, *, dependency_sections=dependency_sections, sections=sections):
            if path not in files:
                raise ValueError("Dependency not present in approved manifest")
            if path not in dependency_sections:
                section = {"section": path, "locator": f"section:{len(sections) + 1}", "content": files[path], "blocks": [],
                           "source_origin": file_metadata[path]}
                sections.append(section)
                dependency_sections[path] = section
            return dependency_sections[path]

        def add(path, start, end, kind, heading_path, *, source_sha=source_sha, section_for=section_for):
            section = section_for(path)
            if not files[path][start:end].strip():
                return False
            duplicate = next((block for block in section["blocks"] if block["start"] == start and block["end"] == end), None)
            if duplicate is not None:
                if duplicate["kind"] != kind or duplicate["heading_path"] != heading_path:
                    raise ValueError("Ambiguous source span context")
                return False
            section["blocks"].append({"block_id": _identity(source_sha, section["locator"], start, end, kind),
                "kind": kind, "start": start, "end": end, "heading_path": heading_path,
                "parent_key": _identity(source_sha, *heading_path), "indexable": kind in INDEX_KINDS})
            return True

        for binding in manifest["bindings"]:
            if binding.get("root") != name:
                continue
            candidates = [block for block in blocks if (block.get("dependency") or {}).get("kind") == binding.get("kind")
                          and block["dependency"]["target"].strip() == binding.get("target")]
            if binding.get("tag"):
                candidates = [block for block in candidates if re.search(
                    r":tag:\s*" + re.escape(binding["tag"]) + r"(?:\s|$)", files[root_path][block["start"]:block["end"]])]
            if len(candidates) != 1:
                raise ValueError("Approved dependency does not match one actual root directive")
            anchor = candidates[0]
            path, mode, imported, dynamic = binding["file"], binding["mode"], 0, 0
            if path not in files:
                raise ValueError("Unreviewed dependency file")
            if mode == "tagged_code":
                start, end = tagged_code_range(files[path], binding["tag"])
                add(path, start, end, "code", anchor["heading_path"])
                imported = 1
            elif mode == "static_messages":
                messages, dynamic = static_message_ranges(files[path])
                strings = binding.get("strings")
                translated = json_string_ranges(files[strings]) if strings in files else {}
                for message in messages:
                    if "translation_key" in message:
                        span = translated.get(("translations", "en", message["translation_key"]))
                        if span is None:
                            dynamic += 1
                            continue
                        added = add(strings, *span, "paragraph", anchor["heading_path"])
                    else:
                        added = add(path, message["start"], message["end"], "paragraph", anchor["heading_path"])
                    imported += added
            else:
                raise ValueError("Unsupported approved extraction mode")
            receipt = {"root": name, "kind": binding["kind"], "target": binding["target"], "mode": mode,
                       "file": path, "static_blocks_imported": imported, "dynamic_messages_not_executed": dynamic}
            receipts.append(receipt)
            status = "partial" if dynamic or not imported else "resolved"
            anchor["dependency"].update({"status": status, "package_manifest_sha256": expected_manifest_sha256,
                                         "static_blocks_imported": imported})
            warnings = [warning for warning in warnings if warning != f"dependency_missing:{binding['kind']}:{binding['target'][:120]}"]
            if status == "partial":
                warnings.append(f"dependency_partial:{binding['kind']}:{binding['target'][:120]}")
        for section in sections:
            section["blocks"].sort(key=lambda block: block["start"])
        document = {"parser_version": VERSION, "source_sha256": source_sha, "sections": sections,
                    "warnings": warnings, "total_chars": sum(len(section["content"]) for section in sections),
                    "source_package": {"manifest_sha256": expected_manifest_sha256, "root": name,
                        "revision": manifest.get("revision"), "license": manifest.get("license"),
                        "independence_certified": False, "script_execution": False}}
        documents[name] = validate_document(document)
    return documents, {"schema_version": "source-package-extraction-v1", "manifest_sha256": expected_manifest_sha256,
                       "script_execution": False, "network_requests": 0, "provider_model_calls": 0,
                       "dependencies": receipts, "formal_acceptance_passed": False}
