"""List-compatible, request-local search execution diagnostics."""

from __future__ import annotations

from typing import Any


class SearchResults(list):
    def __init__(self, rows=(), *, channels: list[str], degradation_reason: str | None = None,
                 candidate_counts: dict[str, int] | None = None, candidate_chunks: list[dict] | None = None,
                 elapsed_ms: float | None = None):
        super().__init__(rows)
        self.diagnostics: dict[str, Any] = {
            "successful_channels": channels,
            "degradation_reason": degradation_reason,
            "channel_candidate_counts": candidate_counts,
            "contributing_channels": [name for name, count in candidate_counts.items() if count] if candidate_counts is not None else None,
            "candidate_chunks": candidate_chunks,
            "returned_count": len(self),
            "elapsed_ms": elapsed_ms,
        }


def trace_chunk(row: dict) -> dict:
    """Keep only the scoped citation envelope, never credentials or embeddings."""
    return {
        "chunk_id": str(row.get("chunk_id") or row.get("id") or ""),
        "source_key": str(row.get("source_key") or row.get("source_id") or ""),
        "version": str(row.get("version") or ""), "locator": str(row.get("locator") or ""),
        "content": str(row.get("content") or ""), "matched_by": row.get("matched_by", []),
        "rrf_score": float(row.get("rrf_score", 0)), "local_score": row.get("local_score"),
        "content_kind": row.get("content_kind", "legacy"), "parent_key": row.get("parent_key"),
        "heading_path": row.get("heading_path", []), "block_id": row.get("block_id"),
        "rerank_score": row.get("rerank_score"), "rerank_window": row.get("rerank_window"),
    }
