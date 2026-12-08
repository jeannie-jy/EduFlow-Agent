"""Read a bounded acceptance report from a read-only container's tmpfs."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.source.startswith(("/tmp/rag-stage2-", "/tmp/rag-retest-")) or not args.source.endswith(".json"):
        parser.error("source must be a RAG evaluation JSON report under /tmp")
    code = "import pathlib,sys; sys.stdout.buffer.write(pathlib.Path(sys.argv[1]).read_bytes())"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("wb") as destination:
        subprocess.run(
            ["docker", "exec", args.container, "python", "-c", code, args.source],
            stdout=destination, check=True,
        )


if __name__ == "__main__":
    main()
