"""List-compatible, request-local search execution diagnostics."""

from __future__ import annotations

from typing import Any


class SearchResults(list):
    def __init__(self, rows=(), *, channels: list[str], degradation_reason: str | None = None):
        super().__init__(rows)
        self.diagnostics: dict[str, Any] = {
            "successful_channels": channels,
            "degradation_reason": degradation_reason,
        }
