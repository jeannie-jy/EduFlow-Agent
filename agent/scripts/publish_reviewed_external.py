"""Publish two independently reviewed official-page summaries as an administrator.

No LLM or embedding calls. Only the manifest's original summaries enter the
index. This script requires an already-admin account and explicit --execute.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from pathlib import Path

from api.external_sources import (
    AllowlistInput,
    CandidateReview,
    PublicationConfirmation,
    add_external_allowlist,
    publish_external_candidate,
    review_external_candidate,
)
from db.database import async_session_factory
from db.models import User
from services.external_sources import (
    fetch_external_fingerprint,
    record_external_fingerprint,
    validate_external_url,
)


async def main(args: argparse.Namespace) -> None:
    manifest = json.loads(args.review.read_text(encoding="utf-8"))
    sources = manifest["sources"]
    if len(sources) != 2 or len({row["url"] for row in sources}) != 2:
        raise ValueError("Expected exactly two distinct reviewed sources")
    for row in sources:
        validate_external_url(row["url"])
        validate_external_url(row["license_url"])
        CandidateReview(**{**row, "summary": row["original_summary"]})
    if not args.execute:
        print(json.dumps({"validated_urls": [row["url"] for row in sources], "published": False}))
        return

    async with async_session_factory() as session:
        admin = await session.get(User, uuid.UUID(args.admin_user_id))
        if admin is None or not admin.is_active or admin.role != "admin":
            raise PermissionError("An existing active administrator is required")

    # Fetch both official pages before any database write. No remote page bytes
    # are retained; record_external_fingerprint only stores the checksum and
    # HTTP metadata. A fetch failure cannot cause a half-published pair.
    fingerprints = [await fetch_external_fingerprint(row["url"]) for row in sources]
    published = []
    async with async_session_factory() as session:
        admin = await session.get(User, uuid.UUID(args.admin_user_id))
        if admin is None or admin.role != "admin" or not admin.is_active:
            raise PermissionError("Administrator status changed")
        for row, fingerprint in zip(sources, fingerprints, strict=True):
            allowed = await add_external_allowlist(
                AllowlistInput(
                    url=row["url"], institution=row["institution"],
                    license_note=row["license_review"] + " " + row["license_url"],
                ), session=session, admin=admin,
            )
            candidate = await record_external_fingerprint(
                session, allowlist_id=uuid.UUID(allowed["id"]), fingerprint=fingerprint,
            )
            if candidate is None:
                raise RuntimeError("No new candidate; inspect the existing published version")
            review = CandidateReview(
                title=row["title"], section=row["section"],
                document_version=row["document_version"],
                summary=row["original_summary"], author=row["author"],
                published_at=row["published_at"], license=row["license"],
            )
            await review_external_candidate(candidate.id, review, session=session, admin=admin)
            result = await publish_external_candidate(
                candidate.id, PublicationConfirmation(
                    confirm_source_version=True, confirm_attribution=True,
                    confirm_license=True, confirm_original_summary=True,
                ), session=session, admin=admin,
            )
            published.append({"url": row["url"], "allowlist_id": allowed["id"],
                              "candidate_id": str(candidate.id), "checksum": fingerprint.checksum,
                              **result})
        await session.commit()
    args.output.write_text(json.dumps(published, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(published, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--admin-user-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    asyncio.run(main(parser.parse_args()))
