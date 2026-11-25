"""Exchange bounded smoke checks with the credential-free code sandbox."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from time import monotonic, time
from uuid import uuid4


async def verify_module_code(module_id: str, artifact: dict) -> dict | None:
    mode = "jsx" if module_id == "interactive_demo" else artifact.get("language")
    code = artifact.get("code" if module_id == "interactive_demo" else "full_solution")
    if mode not in {"jsx", "python", "javascript", "java", "cpp"} or not isinstance(code, str) or not code.strip():
        return _issue("invalid_code", "缺少可检查的代码或语言")
    if len(code.encode()) > 65_536:
        return _issue("code_too_large", "代码超出隔离检查大小限制")
    root = os.getenv("MODULE_SMOKE_DIR")
    if not root or not Path(root).is_dir():
        return _unavailable()
    job = Path(root) / uuid4().hex
    try:
        job.mkdir(mode=0o770)
        job.chmod(0o770)
        temp = job / "request.tmp"
        temp.write_text(json.dumps({"mode": mode, "code": code, "expires": time() + 30}),
                        encoding="utf-8")
        temp.chmod(0o640)
        temp.replace(job / "request.json")
        deadline = monotonic() + 30
        while monotonic() < deadline:
            response = job / "response.json"
            if response.is_file() and response.stat().st_size <= 2048:
                result = json.loads(response.read_text(encoding="utf-8"))
                if result.get("status") == "passed":
                    return None
                if result.get("status") == "invalid":
                    return _issue("code_smoke_failed", "代码未通过隔离编译或启动检查")
                if result.get("status") == "timeout":
                    return _issue("code_smoke_timeout", "代码隔离检查超时")
                return _unavailable()
            await asyncio.sleep(0.2)
        return _unavailable()
    except (OSError, ValueError):
        return _unavailable()
    finally:
        shutil.rmtree(job, ignore_errors=True)


def _issue(code: str, description: str) -> dict:
    return {"severity": "high", "type": code, "description": description}


def _unavailable() -> dict:
    return {"severity": "high", "type": "code_smoke_unavailable", "description": "隔离检查暂不可用，请重试",
            "repairable": False, "retryable": True}
