"""Download a pinned public model explicitly; runtime loading is always offline."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from time import perf_counter

from services.local_reranker import (
    MODEL_FILES,
    MODEL_ID,
    MODEL_REVISION,
    MODEL_SHA256,
    WEIGHTS_SHA256,
    file_sha256,
    verify_model,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--endpoint", choices=["https://huggingface.co", "https://hf-mirror.com"], default="https://huggingface.co")
    parser.add_argument("--model-dir", type=Path, default=Path(__file__).resolve().parents[1] / ".cache/models/bge-reranker-v2-m3")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / ".cache/models"
    target = args.model_dir.resolve()
    if not target.is_relative_to(root.resolve()) or target == root.resolve():
        parser.error("Model directory must be inside this project's .cache/models")
    if (target / "eduflow-model.json").exists():
        print(json.dumps({"status": "verified_cached", **verify_model(target)}, indent=2))
        return 0
    if not args.download:
        parser.error("Pinned model is not prepared; explicit --download required")
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    from huggingface_hub import snapshot_download

    started = perf_counter()
    snapshot_download(MODEL_ID, revision=MODEL_REVISION, endpoint=args.endpoint, token=False,
                      local_dir=target, allow_patterns=[*MODEL_FILES, "README.md"], max_workers=2)
    hashes = {name: file_sha256(target / name) for name in MODEL_FILES}
    if hashes != MODEL_SHA256:
        raise ValueError("Model files do not match pinned SHA256")
    manifest = {"schema_version": "local-reranker-model-v1", "model_id": MODEL_ID,
        "revision": MODEL_REVISION, "license": "Apache-2.0", "download_endpoint": args.endpoint,
        "official_source": f"https://huggingface.co/{MODEL_ID}/tree/{MODEL_REVISION}",
        "official_weights_sha256": WEIGHTS_SHA256, "files": hashes,
        "download_seconds": round(perf_counter() - started, 3)}
    path = target / "eduflow-model.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify_model(target)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
