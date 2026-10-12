import hashlib
import json
from copy import deepcopy

import pytest

from services.source_package import (
    extract_source_package,
    json_string_ranges,
    load_package,
    static_message_ranges,
    tagged_code_range,
)
from services.structured_material import chunks_from_structure, from_text, validate_structure


def prepare(tmp_path):
    contents = {"lesson.rst": "Algorithm\n=========\n\nA full original lesson paragraph.\n\n.. codeinclude:: Algorithms/Step\n   :tag: Step\n\n.. inlineav:: Analysis ss\n   :scripts: author.js\n",
        "Step.java": "outsideTimingCode();\n/* *** ODSATag: Step *** */\nwhile (ready) { visit(); }\n/* *** ODSAendTag: Step *** */\notherOptimizedVariant();\n",
        "author.js": 'av.umsg(interpret("cost")); av.umsg("静态旁白说明。"); av.umsg("dynamic " + state);',
        "strings.json": json.dumps({"translations": {"en": {"cost": "The exact source explains a cost of n(n-1)/2."},
                                                    "fi": {"cost": "An unrelated translated message."}}}),
        "MIT-license.txt": "Synthetic license fixture, not independent corpus."}
    files = []
    for path, content in contents.items():
        payload = content.encode("utf-8")
        (tmp_path / path).write_bytes(payload)
        files.append({"path": path, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload),
                      "source_url": "https://example.invalid/" + path})
    manifest = {"schema_version": "approved-source-package-v1", "download_complete": True,
        "roots": {"Lesson": "lesson.rst"}, "files": files, "license": "MIT", "license_file": "MIT-license.txt",
        "bindings": [{"root": "Lesson", "kind": "codeinclude", "target": "Algorithms/Step", "tag": "Step",
                      "file": "Step.java", "mode": "tagged_code"},
                     {"root": "Lesson", "kind": "inlineav", "target": "Analysis ss", "file": "author.js",
                      "strings": "strings.json", "mode": "static_messages"}]}
    payload = json.dumps(manifest).encode()
    (tmp_path / "package.json").write_bytes(payload)
    return hashlib.sha256(payload).hexdigest(), contents, manifest


def test_offline_package_recovers_exact_code_and_static_narration_without_executing(tmp_path):
    pytest.importorskip("tree_sitter_javascript")
    sha, contents, _ = prepare(tmp_path)
    documents, receipt = extract_source_package(tmp_path, sha)
    document = documents["Lesson"]
    chunks = chunks_from_structure(document)["chunks"]
    assert any("while (ready)" in row["content"] for row in chunks)
    assert any("n(n-1)/2" in row["content"] for row in chunks)
    assert not any("unrelated translated" in row["content"] for row in chunks)
    assert not any("dynamic " in row["content"] for row in chunks)
    assert receipt["script_execution"] is False and receipt["network_requests"] == 0
    assert receipt["dependencies"][-1]["dynamic_messages_not_executed"] == 1
    assert any("dependency_partial" in item for item in document["warnings"])
    for row in chunks:
        section_locator, raw_range = row["locator"].split(";char:")
        section = next(section for section in document["sections"] if section["locator"] == section_locator)
        start, end = map(int, raw_range.split("-"))
        assert row["content"] == contents[section["source_origin"]["path"]][start:end]
    changed = deepcopy(document)
    changed["sections"][1]["source_origin"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="origin"):
        validate_structure(changed)


def test_package_planner_preview_does_not_include_unselected_code(tmp_path):
    pytest.importorskip("tree_sitter_javascript")
    from services.unstructured_material import preview_from_document

    sha, _, _ = prepare(tmp_path)
    documents, _ = extract_source_package(tmp_path, sha)
    preview = preview_from_document(documents["Lesson"])["raw_text"]
    assert "while (ready)" in preview and "dynamic " not in preview
    assert "ODSATag" not in preview and "Unrelated translated" not in preview
    assert "outsideTimingCode" not in preview and "otherOptimizedVariant" not in preview


def test_changed_bytes_or_unapproved_manifest_cannot_be_read(tmp_path):
    sha, _, _ = prepare(tmp_path)
    with pytest.raises(ValueError, match="manifest"):
        load_package(tmp_path, "0" * 64)
    (tmp_path / "Step.java").write_bytes(b"changed external code")
    with pytest.raises(ValueError, match="file mismatch"):
        load_package(tmp_path, sha)


@pytest.mark.parametrize("path", ["../secret.txt", "C:/private.txt", "https://example.com/text", "..\\secret.txt"])
def test_package_never_follows_unreviewed_or_outside_paths(tmp_path, path):
    _, _, manifest = prepare(tmp_path)
    manifest["files"][0]["path"] = path
    payload = json.dumps(manifest).encode()
    (tmp_path / "package.json").write_bytes(payload)
    with pytest.raises(ValueError, match="path"):
        load_package(tmp_path, hashlib.sha256(payload).hexdigest())


def test_code_tag_does_not_import_timing_or_optimized_variants():
    source = "privateSetup();\n/* *** ODSATag: Standard *** */\nfixedLoop();\n/* *** ODSAendTag: Standard *** */\noptimizedOtherLoop();"
    start, end = tagged_code_range(source, "Standard")
    assert source[start:end] == "fixedLoop();\n"
    with pytest.raises(ValueError):
        tagged_code_range(source, "Nonexistent")


def test_js_ast_excludes_comments_regex_strings_and_dynamic_expressions():
    pytest.importorskip("tree_sitter_javascript")
    source = '// av.umsg("comment");\nconst text = \'av.umsg("string body")\';\nconst regex = /av.umsg("regex")/;\nav.umsg("真实旁白。", {preserve:true});\nav.umsg("prefix" + variable);'
    messages, dynamic = static_message_ranges(source)
    assert len(messages) == 1 and dynamic == 1
    assert source[messages[0]["start"]:messages[0]["end"]] == "真实旁白。"


def test_json_offsets_keep_original_escapes_and_language_scope():
    text = '{"translations":{"en":{"cost":"cost \\u03b8(n)"},"fi":{"cost":"other"}}}'
    spans = json_string_ranges(text)
    start, end = spans[("translations", "en", "cost")]
    assert text[start:end] == "cost \\u03b8(n)"
    with pytest.raises(ValueError, match="duplicate"):
        json_string_ranges('{"same":"first","same":"second"}')


def test_uploaded_rst_directives_stay_missing_and_layout_spacers_are_not_facts():
    document = from_text("Lesson\n======\n\n|\n\n.. include:: ../private.txt\n\nAn actual source paragraph.\n", format="rst")
    assert document["sections"][0]["blocks"][1]["kind"] == "metadata"
    assert document["sections"][0]["blocks"][2]["dependency"]["status"] == "missing"
    assert all(row["content"] != "|" for row in chunks_from_structure(document)["chunks"])
