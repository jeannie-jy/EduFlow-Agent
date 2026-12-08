"""Run no-model RAG integration tests against a disposable local PostgreSQL DB."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from time import perf_counter

from sqlalchemy.engine import make_url

from config import get_settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--include-reranker", action="store_true", help="Run real local model against synthetic evidence")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = args.output_dir.resolve()
    if not args.execute or output.exists() or not output.is_relative_to(root):
        parser.error("Explicit execution and a new output directory inside this repository required")
    url = make_url(get_settings().database_url)
    if url.host not in {"localhost", "127.0.0.1"}:
        parser.error("Only this project's local PostgreSQL is permitted")
    name = "rag_structure_" + uuid.uuid4().hex[:12]
    assert re.fullmatch(r"rag_structure_[0-9a-f]{12}", name)
    env = {**os.environ, "DATABASE_URL": url.set(database=name).render_as_string(hide_password=False),
           "EDUFLOW_TEST_DB_DISPOSABLE": "1", "AUTO_DOWNLOAD_NLTK": "false"}
    env["EDUFLOW_TEST_DATABASE_URL"] = env["DATABASE_URL"]
    env["EDUFLOW_TEST_LOCAL_RERANKER"] = "1" if args.include_reranker else "0"
    cache = root / "agent/.cache/nltk_data"
    if cache.is_dir():
        env["NLTK_DATA"] = str(cache)
    output.mkdir(parents=True)
    receipt = {"schema_version": "rag-postgres-test-v1", "database": name, "provider_model_calls": 0,
               "local_reranker_enabled": args.include_reranker,
               "business_schema_modified": False, "database_cleaned": False, "test_exit_code": None,
               "log": str(output / "tests.log")}
    created, started = False, perf_counter()

    def psql(sql: str):
        subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "agent", "-d", "eduflow",
                        "-v", "ON_ERROR_STOP=1", "-c", sql], cwd=root, check=True, stdout=subprocess.DEVNULL, timeout=30)

    try:
        psql("CREATE DATABASE " + name)
        created = True
        with (output / "tests.log").open("x", encoding="utf-8") as log:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root / "agent", env=env,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
            receipt["migration_completed"] = True
            tests = ["tests/test_structured_parent_postgres.py", "tests/test_teacher_library_postgres.py",
                     "tests/test_material_index_postgres.py", "tests/test_material_embedding_postgres.py",
                     "tests/test_web_evidence_postgres.py", "tests/test_unified_evidence_postgres.py",
                     "tests/test_evidence_http_postgres.py"]
            if args.include_reranker:
                tests.append("tests/test_agentic_retrieval_postgres.py")
            result = subprocess.run([sys.executable, "-m", "pytest", *tests, "-q", "-p", "no:cacheprovider",
                                     "--basetemp", str(output / "fixtures")], cwd=root / "agent", env=env,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=240)
            receipt["test_exit_code"] = result.returncode
    finally:
        try:
            if created:
                psql("DROP DATABASE " + name)
                receipt["database_cleaned"] = True
        finally:
            receipt["elapsed_seconds"] = round(perf_counter() - started, 3)
            (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return receipt["test_exit_code"] if receipt["test_exit_code"] is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
