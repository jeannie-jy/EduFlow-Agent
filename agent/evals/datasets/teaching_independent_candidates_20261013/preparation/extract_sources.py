import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, "agent")
# Dedicated parser packages take precedence; application-only import
# dependencies are reused from the existing environment, without API calls.
sys.path.append(str(Path("agent/.venv/Lib/site-packages").resolve()))
from services.teaching_evidence import digest
from services.unstructured_material import extract_document

base = Path("agent/evals/datasets/teaching_independent_candidates_20261013")
inventory = json.loads((base / "inventory.json").read_text(encoding="utf-8"))
staging = Path("tmp/independent-candidate-extraction")
staging.mkdir(parents=True, exist_ok=True)
output = base / "canonical"
output.mkdir(exist_ok=True)
receipts = []
for source in inventory["sources"]:
    if source["role"] != "candidate_source":
        continue
    original = base / source["path"]
    data = original.read_bytes()
    assert hashlib.sha256(data).hexdigest() == source["sha256"]
    sid = original.stem
    path = original
    if original.suffix == ".rst":
        path = staging / (sid + ".txt")
        path.write_bytes(data)
    print("extracting", sid, flush=True)
    try:
        parsed = extract_document(path, parser_version="structured-v3")
        canonical = {"parser_version": parsed["parser_version"],
                     "sections": {section["locator"]: section["content"] for section in parsed["sections"]}}
        (output / (sid + ".parsed.json")).write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / (sid + ".document.json")).write_text(json.dumps(canonical, ensure_ascii=False, indent=2), encoding="utf-8")
        receipts.append({"source_id": sid, "source_path": source["path"], "source_sha256": source["sha256"],
                         "canonical_path": "canonical/" + sid + ".document.json",
                         "document_sha256": digest(canonical), "parser_version": parsed["parser_version"],
                         "section_count": len(canonical["sections"]), "chars": sum(map(len, canonical["sections"].values())),
                         "warnings": parsed.get("warnings", []), "ok": True})
    except Exception as error:
        receipts.append({"source_id": sid, "source_path": source["path"], "ok": False,
                         "error_type": type(error).__name__, "error": str(error)[:600]})
    (base / "extraction-receipt.json").write_text(json.dumps({"sources": receipts, "source_quality_review_complete": False,
                                                             "gold_annotation_complete": False, "provider_calls": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(receipts[-1], flush=True)
