"""Two basic Tavily requests, conservatively reserved in the original CNY ledger.

Evaluation-only transport. The application quota remains active upstream.
At the reviewed PAYG price ($0.008/credit), fixed 10 CNY/USD gives 0.08 CNY
per credit. Unknown usage retains the entire reservation; no refunds/replays.
"""

from __future__ import annotations

import json
import math
import uuid
from decimal import Decimal
from pathlib import Path

import httpx

from services.model_budget import ModelBudgetExceeded
from services.teaching_evidence import digest
from services.web_retrieval import canonical_url

CNY_PER_CREDIT = Decimal("0.08")
MAX_CREDITS = 2


def model_allowance(total: Decimal) -> Decimal:
    if not total.is_finite() or not Decimal("0.16") < total <= Decimal("0.35"):
        raise ValueError("web_smoke_total_must_be_above_0_16_and_at_most_0_35")
    return total - MAX_CREDITS * CNY_PER_CREDIT


class TavilyRequestBudget:
    def __init__(self, path: Path, *, authorization, allowed_query: str):
        if path.exists() or not isinstance(allowed_query, str) or not allowed_query:
            raise ValueError("new_tavily_budget_and_bound_query_required")
        self.path, self.authorization, self.allowed_query = path, authorization, allowed_query
        self.requests = []
        self.stopped = False
        self.save()

    def save(self):
        data = {"schema_version": "tavily-smoke-budget-v1", "max_credits": MAX_CREDITS,
                "cny_per_credit_upper": str(CNY_PER_CREDIT), "provider_invoice_checked": False,
                "reserved_upper_cny": str(CNY_PER_CREDIT * len(self.requests)),
                "stopped": self.stopped, "requests": self.requests}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def reserve(self, operation: str, payload: dict):
        if self.stopped:
            raise ModelBudgetExceeded("tavily_smoke_already_stopped")
        try:
            expected = ("search", "extract")
            if len(self.requests) >= MAX_CREDITS or operation != expected[len(self.requests)]:
                raise ModelBudgetExceeded("tavily_smoke_request_limit")
            if not isinstance(payload, dict):
                raise ValueError("invalid_tavily_payload")
            if operation == "search":
                if (set(payload) != {"query", "search_depth", "max_results", "include_answer",
                                     "include_raw_content", "auto_parameters", "include_usage"}
                        or payload["query"] != self.allowed_query or payload["search_depth"] != "basic"
                        or type(payload["max_results"]) is not int or not 1 <= payload["max_results"] <= 5
                        or any(payload[key] is not False for key in ("include_answer", "include_raw_content", "auto_parameters"))
                        or payload["include_usage"] is not True):
                    raise ValueError("unpriced_or_unbound_search")
            else:
                urls = payload.get("urls")
                if (set(payload) != {"urls", "extract_depth", "format", "include_images", "include_usage"}
                        or payload["extract_depth"] != "basic" or payload["format"] != "markdown"
                        or payload["include_images"] is not False or payload["include_usage"] is not True
                        or not isinstance(urls, list) or not 1 <= len(urls) <= 5
                        or any(not isinstance(url, str) or canonical_url(url) != url for url in urls)
                        or len(set(urls)) != len(urls)):
                    raise ValueError("unpriced_or_unbound_extract")
            request_id = "tavily-smoke-" + uuid.uuid4().hex
            self.authorization.reserve("development", float(CNY_PER_CREDIT), request_id)
            self.requests.append({"operation": operation, "authorization_request_id": request_id,
                "payload_sha256": digest(payload), "reserved_credits": 1,
                "reserved_upper_cny": str(CNY_PER_CREDIT), "status": "reserved_usage_unknown"})
            self.save()  # Both ledgers are durable before network I/O.
        except Exception:
            self.stopped = True
            self.save()
            raise

    def record_returned(self, operation, response):
        if not self.requests:
            raise ValueError("tavily_receipt_without_reservation")
        row = self.requests[-1]
        if row["operation"] != operation:
            self.stopped = True
            self.save()
            raise ValueError("tavily_receipt_operation_changed")
        usage = response.get("usage")
        credits = usage.get("credits") if isinstance(usage, dict) else None
        valid = type(credits) in (int, float) and math.isfinite(credits) and 0 <= credits <= 1
        row.update(status="returned_full_upper_retained", usage={"credits": credits} if valid else None,
                   request_id=response.get("request_id"), usage_complete=valid)
        if credits is not None and not valid:
            row["status"] = "unexpected_supplier_usage_requires_review"
            self.stopped = True
            self.save()
            raise ModelBudgetExceeded("unexpected_tavily_credit_usage")
        self.save()


class GuardedTavilyTransport(httpx.AsyncBaseTransport):
    def __init__(self, budget: TavilyRequestBudget, *, transport=None):
        self.budget = budget
        self.delegate = transport if transport is not None else httpx.AsyncHTTPTransport(retries=0)

    async def handle_async_request(self, request):
        allowed = {"https://api.tavily.com/search": "search", "https://api.tavily.com/extract": "extract"}
        if request.method != "POST" or str(request.url) not in allowed:
            self.budget.stopped = True
            self.budget.save()
            raise ValueError("unexpected_tavily_endpoint")
        try:
            payload = json.loads(request.content)
        except (ValueError, UnicodeDecodeError):
            self.budget.stopped = True
            self.budget.save()
            raise ValueError("invalid_tavily_payload") from None
        self.budget.reserve(allowed[str(request.url)], payload)
        try:
            return await self.delegate.handle_async_request(request)
        except Exception:
            self.budget.stopped = True
            self.budget.save()
            raise

    async def aclose(self):
        # WebRetriever creates a client per operation. Keep this single bounded
        # transport alive across those clients; the runner must call finish().
        pass

    async def finish(self):
        await self.delegate.aclose()
