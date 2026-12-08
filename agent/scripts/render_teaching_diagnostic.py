"""Render an already checked teaching artifact in a credential-free container."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from adapters.manim_adapter import convert_dsl_to_manim
from adapters.manim_validator import has_errors, validate_script
from services.teaching_evidence import digest, ensure_exportable


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if output.exists():
        parser.error("New output directory required")
    payload = json.loads(args.artifact.read_text(encoding="utf-8"))
    artifact = payload.get("artifact", payload)
    ensure_exportable(artifact)
    from api.export import _prepare_dsl_for_export

    prepared = _prepare_dsl_for_export(artifact)
    files = convert_dsl_to_manim(prepared, quality="l", fps=15, include_subtitles=True)
    if has_errors(validate_script(files["main.py"])):
        raise ValueError("Render script failed static validation")
    scripts, media = output / "input", output / "media"
    scripts.mkdir(parents=True)
    media.mkdir()
    for name, content in files.items():
        (scripts / name).write_text(content, encoding="utf-8")
    receipt = {"schema_version": "teaching-render-receipt-v1", "source_dsl_sha256": digest(artifact),
               "prepared_dsl_sha256": digest(prepared), "source_frames_version": artifact.get("artifact_version"),
               "model_calls": 0, "rendered": False, "visual_review_complete": False}
    try:
        with (output / "render.log").open("x", encoding="utf-8") as log:
            subprocess.run(["docker", "run", "--rm", "--network", "none", "--read-only",
                            "--cpus", "2", "--memory", "2g", "--pids-limit", "128",
                            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                            "--tmpfs", "/tmp:rw,size=1g", "-v", f"{scripts}:/input:ro",
                            "-v", f"{media}:/output:rw", "--entrypoint", "python",
                            "eduflow-agent-render-sandbox:latest", "-m", "manim", "/input/main.py",
                            "-ql", "--format=mp4", "--media_dir=/output", "--disable_caching"],
                           check=True, stdout=log, stderr=subprocess.STDOUT, timeout=600)
        videos = [path for path in media.rglob("*.mp4") if "partial_movie_files" not in str(path)]
        if len(videos) != 1 or not videos[0].stat().st_size:
            raise ValueError("Expected one complete rendered MP4")
        receipt.update({"rendered": True, "video": str(videos[0]),
                        "video_sha256": hashlib.sha256(videos[0].read_bytes()).hexdigest(),
                        "video_bytes": videos[0].stat().st_size})
    finally:
        (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
