"""Copy one explicitly selected local evaluation input into a container tmpfs.

Docker cp cannot write to a container configured with a read-only rootfs, even
when its /tmp is a writable tmpfs. Stream through docker exec instead.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--container", required=True)
    parser.add_argument("--destination", required=True)
    args = parser.parse_args()
    if not args.source.is_file() or args.source.suffix.lower() != ".pdf":
        parser.error("source must be an existing PDF")
    if not args.destination.startswith("/tmp/rag-stage2-input/") or not args.destination.endswith(".pdf"):
        parser.error("destination must be a PDF under the evaluation tmpfs")
    code = "import sys,pathlib; pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())"
    with args.source.open("rb") as source:
        subprocess.run(
            ["docker", "exec", "-i", args.container, "python", "-c", code, args.destination],
            stdin=source, check=True,
        )


if __name__ == "__main__":
    main()
