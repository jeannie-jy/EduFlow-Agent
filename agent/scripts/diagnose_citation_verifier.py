"""Paid, bounded diagnostic for exact-chunk sentence attribution.

This compares a proposed model verifier to *existing human labels*. It does
not change the product or replace the human benchmark. Input source snippets
are sent only to the current owner's enabled generation credential.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import uuid
from pathlib import Path

from sqlalchemy import select

from scripts.acceptance_material_rag import ReservedBudget

_PAGE = re.compile(r"（《([^》]+)》第([1-9][0-9]*)页）")


def build_items(review: dict, artifacts_dir: Path, reports: list[dict]) -> list[dict]:
    """Match a rendered sentence to the actual cited chunk, not a nearby page."""
    from evals.runners.audit_goal95_holdout import clauses

    cases = {case["name"]: case for report in reports for case in report.get("cases", [])}
    items = []
    for name, human in review["cases"].items():
        if name not in cases:
            raise ValueError(f"Missing original case report: {name}")
        path = artifacts_dir / f"{name}-artifact.json"
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != human.get("artifact_sha256"):
                raise ValueError(f"Artifact differs from human-reviewed version: {name}")
        artifact = json.loads(path.read_text(encoding="utf-8"))
        source_by_chunk = {str(row.get("chunk_id")): row for row in cases[name]["retrieved"]}
        for frame_no, (frame, ratings) in enumerate(zip(artifact["frames"], human["ratings"], strict=True), 1):
            sentences = clauses(str(frame.get("narration") or ""))
            if len(sentences) != len(ratings):
                raise ValueError(f"Review sentence count differs: {name}/{frame_no}")
            refs = frame.get("citation_refs") or []
            for sentence_no, (sentence, rating) in enumerate(zip(sentences, ratings, strict=True), 1):
                label = _PAGE.findall(sentence)
                if len(label) != 1 or rating["verdict"] not in {"P", "W"}:
                    raise ValueError(f"Diagnostic expects one cited page and a P/W label: {name}")
                matching = [source_by_chunk.get(str(ref.get("chunk_id"))) for ref in refs
                            if str(ref.get("locator", "")).split(";", 1)[0] == f"page:{label[0][1]}"]
                source = next((row for row in matching if row and row.get("title") == label[0][0]), None)
                if not source:
                    raise ValueError(f"Exact cited source missing: {name}/{frame_no}/{sentence_no}")
                items.append({"id": f"{name}/{frame_no}/{sentence_no}", "claim": sentence,
                              "source_text": source["content"], "expected": rating["verdict"]})
    return items


async def execute(args: argparse.Namespace) -> None:
    from agents.llm_client import _get_llm_client
    from db.database import async_session_factory
    from db.models import Material
    from services.provider_credentials import credential_scope, resolve_user_credentials

    if args.output_dir.exists():
        raise FileExistsError("Existing diagnostic output; never replay a paid request")
    review = json.loads(args.review.read_text(encoding="utf-8"))
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in args.report]
    items = build_items(review, args.artifacts_dir, reports)
    material_ids = [uuid.UUID(report["material_id"]) for report in reports]
    async with async_session_factory() as session:
        materials = (await session.execute(select(Material).where(Material.id.in_(material_ids)))).scalars().all()
        owners = {material.owner_id for material in materials}
        if len(materials) != len(material_ids) or len(owners) != 1:
            raise ValueError("All reports must belong to one existing material owner")
        generation, embedding = await resolve_user_credentials(session, owners.pop())
    if (generation.provider != "deepseek" or generation.model not in {"deepseek-v4-flash", "deepseek-flash"}
            or generation.endpoint.rstrip("/") != "https://api.deepseek.com/v1"):
        raise ValueError("Generation endpoint/model is not covered by checked pricing")
    args.output_dir.mkdir(parents=True)
    budget = ReservedBudget(args.output_dir / "cost-ledger.json", args.budget_cny)
    system = (
        "你是课程课件的独立逐句引用审校员。只根据该句实际引用的 source_text 判断是否直接支持 claim。"
        "不得借助常识、其他页或文件名补全。章节标题、相邻概念、没有写出的条件都不算支持。"
        "英文证据支持中文准确转述可以判真。返回 JSON 对象，其中 judgments 数组包含 id、supported 布尔值和简短 reason。"
    )
    payload = [{key: item[key] for key in ("id", "claim", "source_text")} for item in items]
    with credential_scope(generation, embedding):
        client = _get_llm_client("primary")
        response = await budget.call("generation", client.chat.completions.create, {
            "model": generation.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            "temperature": 0,
            "max_tokens": 2500,
            "response_format": {"type": "json_object"},
        })
    content = response.choices[0].message.content or ""
    result = json.loads(content)
    rows = result.get("judgments")
    if not isinstance(rows, list) or {row.get("id") for row in rows} != {item["id"] for item in items}:
        raise ValueError("Verifier did not return one judgment per sentence")
    by_id = {row["id"]: row for row in rows}
    comparison = [{"id": item["id"], "human": item["expected"],
                   "model_supported": by_id[item["id"]].get("supported"),
                   "reason": str(by_id[item["id"]].get("reason") or "")[:200]}
                  for item in items]
    if any(not isinstance(row["model_supported"], bool) for row in comparison):
        raise ValueError("Verifier returned a non-boolean support decision")
    matches = sum((row["human"] == "P") == row["model_supported"] for row in comparison)
    output = {"diagnostic_only": True, "model": generation.model, "cases": len(review["cases"]),
              "sentences": len(comparison), "matches_human": matches,
              "reserved_upper_cny": budget.reserved,
              "estimated_cny": sum(row.get("estimated_cny", 0) for row in budget.requests),
              "provider_invoice_checked": False, "judgments": comparison}
    (args.output_dir / "result.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: output[key] for key in ("sentences", "matches_human", "reserved_upper_cny",
                                                     "estimated_cny")}, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--artifacts-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, action="append", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget-cny", type=float, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute or not 0 < args.budget_cny <= 0.5:
        parser.error("Explicit --execute and budget in (0, 0.5] required")
    asyncio.run(execute(args))


if __name__ == "__main__":
    main()
