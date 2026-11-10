"""Build and inspect disposable API/worker services without provider access."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

FILES = ["agents/nodes.py", "agents/prompts.py", "agents/llm_client.py", "services/evidence_positions.py", "services/evidence_review.py", "services/evidence_retrieval.py", "services/evidence_workflow.py",
         "services/tool_runtime.py", "services/task_scope.py", "services/task_scope_review.py", "services/scope_planning.py", "services/visual_evidence.py",
         "services/teaching_evidence.py", "services/task_worker.py", "config.py", "requirements.lock.txt",
         "api/generate.py", "api/export.py", "services/project_persistence.py", "main.py", "db/models.py"]
WINDOWS = os.name == "nt"


def run_logged(command, filename, *, cwd, timeout):
    with filename.open("x", encoding="utf-8") as stream, subprocess.Popen(
            command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT) as process:
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if process.poll() is None:
                if WINDOWS:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=15, check=False)
                else:
                    process.kill()
            process.wait(timeout=15)
            raise
        if code:
            raise subprocess.CalledProcessError(code, command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = args.output_dir.resolve()
    if not args.execute or output.exists() or not output.is_relative_to(root / "tmp"):
        parser.error("Explicit execution and a new output directory under workspace tmp required")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--", "agent"], cwd=root, text=True)
    if dirty.strip():
        parser.error("Commit backend changes before building a version-bound runtime")
    project = "evidence-acceptance-" + uuid.uuid4().hex[:12]
    assert re.fullmatch(r"evidence-acceptance-[0-9a-f]{12}", project)
    output.mkdir(parents=True)
    envfile = output / "compose.env"
    envfile.write_text("EVIDENCE_ACCEPTANCE_REVISION=" + revision + "\n", encoding="utf-8")
    base = ["docker", "compose", "--env-file", str(envfile), "-p", project,
            "-f", str(root / "docker-compose.evidence-acceptance.yml")]
    receipt = {"revision": revision, "project": project, "provider_calls": 0,
               "deployment_scope": "disposable_test_project", "passed": False, "cleaned": False,
               "build_timeout_seconds": 3600}

    def capture(command, timeout=30):
        return subprocess.check_output(command, cwd=root, text=True, timeout=timeout).strip()

    def logged(command, filename, timeout):
        run_logged(command, output / filename, cwd=root, timeout=timeout)

    try:
        receipt["stage"] = "build"
        logged([*base, "build", "api"], "build.log", receipt["build_timeout_seconds"])
        receipt["stage"] = "startup"
        logged([*base, "up", "-d", "--wait", "--wait-timeout", "120"], "startup.log", 180)
        receipt["stage"] = "verification"
        network = json.loads(capture(["docker", "network", "inspect", project + "_default"]))[0]
        assert network["Internal"] is True
        receipt["internal_network"] = True
        expected = {name: hashlib.sha256((root / "agent" / name).read_bytes()).hexdigest() for name in FILES}
        fingerprint = ("import hashlib,json,pathlib,sys; "
                       "print(json.dumps({p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() "
                       "for p in json.loads(sys.argv[1])}))")
        receipt["services"] = {}
        for service in ("api", "worker"):
            cid = capture([*base, "ps", "-q", service])
            container = json.loads(capture(["docker", "inspect", cid]))[0]
            assert container["State"]["Running"] is True
            image = json.loads(capture(["docker", "image", "inspect", container["Image"]]))[0]
            assert image["Config"]["Labels"]["org.opencontainers.image.revision"] == revision
            hashes = json.loads(capture([*base, "exec", "-T", service, "python", "-c", fingerprint, json.dumps(FILES)]))
            assert hashes == expected
            receipt["services"][service] = {"running": True, "image_id": container["Image"], "code_sha256": hashes}
        probe = ("import json,urllib.request; print(json.dumps({p:json.load(urllib.request.urlopen("
                 "'http://127.0.0.1:8000/api/'+p,timeout=5)) for p in ['health','ready']}))")
        receipt["http"] = json.loads(capture([*base, "exec", "-T", "api", "python", "-c", probe]))
        assert receipt["http"]["health"]["status"] == "ok"
        assert receipt["http"]["ready"]["status"] == "ready"
        receipt["passed"] = True
        receipt["stage"] = "verified"
    except Exception as error:
        receipt["error_type"] = type(error).__name__
    finally:
        try:
            logged([*base, "logs", "--no-color"], "services.log", 30)
        finally:
            try:
                logged([*base, "down", "--volumes", "--remove-orphans"], "cleanup.log", 90)
                receipt["cleaned"] = True
            finally:
                (output / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
                print(json.dumps({k: receipt[k] for k in ("revision", "passed", "cleaned", "provider_calls")}))
    return 0 if receipt["passed"] and receipt["cleaned"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
