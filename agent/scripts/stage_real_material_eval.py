"""Stage explicitly authorized local PDFs through the normal material API logic.

This performs only upload, library opt-in and local sandbox parsing. It never
calls an embedding or generation provider. Re-running refuses existing names
instead of silently duplicating material records.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import select

from api.materials import add_material_to_library, parse_material, upload_material
from db.database import async_session_factory
from db.models import BackgroundJob, Material, User


async def stage_one(path: Path, name: str, owner: User) -> dict[str, str | int]:
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ValueError("Expected an existing PDF")
    if Path(name).name != name or Path(name).suffix.lower() != ".pdf":
        raise ValueError("Expected a plain PDF display name")
    async with async_session_factory() as session:
        existing = await session.scalar(select(Material.id).where(
            Material.owner_id == owner.id, Material.original_filename == name
        ))
        if existing is not None:
            raise RuntimeError(f"Material name already exists: {name}; inspect before reuse")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open("rb") as stream:
            result = await upload_material(
                UploadFile(file=stream, filename=name), session=session,
                current_user=owner, _editor=owner,
            )
        material_id = str(result["id"])
        await add_material_to_library(material_id, session=session, current_user=owner, _editor=owner)
        queued = await parse_material(material_id, session=session, current_user=owner, _editor=owner)
        await session.commit()
        return {"id": material_id, "name": name, "bytes": path.stat().st_size,
                "source_sha256": digest, "parse_job_id": str(queued["job_id"])}


async def main(args: argparse.Namespace) -> None:
    if not args.execute or len(args.pdf) not in {1, 2, 3} or len(args.pdf) != len(args.name):
        raise ValueError("Explicit --execute and 1–3 PDF/name pairs required")
    async with async_session_factory() as session:
        anchor = await session.get(Material, uuid.UUID(args.owner_material_id))
        if anchor is None or anchor.owner_id is None:
            raise RuntimeError("Existing owner material is required")
        owner = await session.get(User, anchor.owner_id)
        if owner is None or not owner.is_active:
            raise RuntimeError("Material owner is not active")
        owner_id = owner.id
    rows = []
    for path, name in zip(args.pdf, args.name, strict=True):
        async with async_session_factory() as session:
            owner = await session.get(User, owner_id)
            row = await stage_one(path, name, owner)
        rows.append(row)
        args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print("staged", row["id"], row["name"], flush=True)
    deadline = asyncio.get_running_loop().time() + args.timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        async with async_session_factory() as session:
            jobs = [await session.get(BackgroundJob, uuid.UUID(str(row["parse_job_id"]))) for row in rows]
            for row, job in zip(rows, jobs, strict=True):
                row["parse_status"] = job.status if job else "missing"
                row["parse_error"] = job.error_class if job else None
            args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            if all(row["parse_status"] in {"completed", "failed", "cancelled", "missing"} for row in rows):
                print("parse-final", [(r["id"], r["parse_status"]) for r in rows], flush=True)
                return
        await asyncio.sleep(5)
    print("parse-still-running", [(r["id"], r.get("parse_status")) for r in rows], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-material-id", required=True)
    parser.add_argument("--pdf", type=Path, action="append", required=True)
    parser.add_argument("--name", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout-seconds", type=int, default=1200)
    parser.add_argument("--execute", action="store_true")
    asyncio.run(main(parser.parse_args()))
