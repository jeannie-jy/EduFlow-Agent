"""Run code checks in a networkless container, with a separate UID for subprocesses."""

from __future__ import annotations

import json
import os
import re
import resource
import signal
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

_CHILD_UID = 65534
_ASSETS = Path("/opt/smoke/node_modules")


def _limits(*, limit_file_size: bool):
    if limit_file_size:
        resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024 * 1024, 4 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _run(args: list[str], workspace: Path, seconds: int = 8, *, limit_file_size: bool = True) -> tuple[int, str]:
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            args, cwd=workspace, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(workspace)},
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, start_new_session=True,
            user=_CHILD_UID, group=_CHILD_UID, extra_groups=[],
            preexec_fn=lambda: _limits(limit_file_size=limit_file_size),
        )
        try:
            process.wait(timeout=seconds)
        finally:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        output.seek(0)
        return process.returncode, output.read(4 * 1024 * 1024).decode(errors="replace")


def _check_jsx(code: str, workspace: Path) -> bool:
    # Embed the same classic React transform and local React assets used by the UI.
    code = re.sub(r"^\s*```[\w-]*\s*\n|\n\s*```\s*$", "", code)
    source = workspace / "demo.jsx"
    source.write_text(code, encoding="utf-8")
    compiler = (
        "const fs=require('node:fs');"
        f"const babel=require({json.dumps(str(_ASSETS / '@babel/standalone'))});"
        "const src=fs.readFileSync('demo.jsx','utf8');"
        "process.stdout.write(babel.transform(src,{presets:[['react',{runtime:'classic'}]],"
        "filename:'demo.jsx'}).code);"
    )
    result, script = _run(["node", "-e", compiler], workspace)
    if result:
        return False
    nonce = uuid4().hex
    doc = workspace / "demo.html"
    runtime = [
        (_ASSETS / path).read_text(encoding="utf-8")
        for path in ("react/umd/react.production.min.js", "react-dom/umd/react-dom.production.min.js")
    ]
    header = (
        '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" '
        'content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:">'
        '</head><body><div id="root"></div>'
        "<script>window.smokeFailed=false;addEventListener('error',()=>window.smokeFailed=true);"
        "addEventListener('unhandledrejection',()=>window.smokeFailed=true);</script>"
    )
    mount = (
        "const smokeRoot=document.getElementById('root');"
        "ReactDOM.flushSync(()=>ReactDOM.createRoot(smokeRoot).render(React.createElement(InteractiveDemo)));"
        f"if(!window.smokeFailed && smokeRoot.hasChildNodes()) "
        f"document.body.setAttribute('data-smoke-result',{json.dumps(nonce)});"
    )
    scripts = "".join("<script>" + re.sub(r"</script", r"<\\/script", js, flags=re.I)
                      + "</script>" for js in [*runtime, script, mount])
    doc.write_text(header + scripts + "</body></html>", encoding="utf-8")
    result, output = _run([
        "chromium", "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
        "--no-zygote", "--single-process", "--disable-software-rasterizer", "--disable-crash-reporter",
        "--disable-background-networking", "--no-first-run", "--virtual-time-budget=250",
        f"--user-data-dir={workspace / 'browser'}", "--dump-dom", doc.as_uri(),
    ], workspace, limit_file_size=False)  # Chromium's profile uses the bounded container tmpfs.
    return result == 0 and f'<body data-smoke-result="{nonce}">' in output


def _check(mode: str, code: str) -> str:
    with tempfile.TemporaryDirectory() as directory:
        workspace = Path(directory)
        os.chown(workspace, _CHILD_UID, _CHILD_UID)
        if mode == "jsx":
            return "passed" if _check_jsx(code, workspace) else "invalid"
        if mode == "python":
            name, args = "main.py", ["python", "-I", "-m", "py_compile", "main.py"]
        elif mode == "javascript":
            name, args = "main.mjs", ["node", "--check", "main.mjs"]
        elif mode == "java":
            match = re.search(r"\bpublic\s+(?:(?:final|abstract|sealed)\s+)?(?:class|interface|enum|record)\s+([A-Za-z_]\w*)", code)
            name = (match[1] if match else "Main") + ".java"
            args = ["javac", "-J-Xmx128m", "-J-XX:ActiveProcessorCount=2", "-proc:none", "-encoding", "UTF-8", name]
        elif mode == "cpp":
            name, args = "main.cpp", ["g++", "-std=c++17", "-fsyntax-only", "main.cpp"]
        else:
            return "invalid"
        (workspace / name).write_text(code, encoding="utf-8")
        result, _ = _run(args, workspace)
        return "passed" if result == 0 else "invalid"


def _process(job: Path) -> None:
    request_path = job / "request.json"
    if request_path.is_symlink() or not request_path.is_file() or request_path.stat().st_size > 450_000:
        return
    try:
        request_path.rename(job / "claimed.json")
    except FileNotFoundError:
        return
    try:
        request = json.loads((job / "claimed.json").read_text(encoding="utf-8"))
        if request["expires"] < time.time():
            return
        code = request["code"]
        if not isinstance(code, str) or not code or len(code.encode()) > 65_536:
            status = "invalid"
        else:
            status = _check(request["mode"], code)
    except subprocess.TimeoutExpired:
        status = "timeout"
    except (OSError, ValueError, KeyError, TypeError):
        status = "unavailable"
    try:
        temp = job / "response.tmp"
        with temp.open("x", encoding="utf-8") as handle:
            json.dump({"status": status}, handle)
        temp.chmod(0o640)
        temp.rename(job / "response.json")
    except FileNotFoundError:
        pass  # The caller timed out and removed the request.


def main() -> None:
    root = Path(os.environ["MODULE_SMOKE_DIR"])
    os.umask(0o022)
    while True:
        for job in sorted(root.iterdir()):
            if not job.is_symlink() and job.is_dir() and re.fullmatch("[a-f0-9]{32}", job.name):
                try:
                    _process(job)
                except OSError:
                    continue
        time.sleep(0.2)


if __name__ == "__main__":
    main()
