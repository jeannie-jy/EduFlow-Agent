"""Link future provider requests to durable conservative usage accounting."""

from __future__ import annotations

import uuid

from evals.cny_budget import CNYAuthorization
from scripts.acceptance_material_rag import AcceptanceBudgetError, ReservedBudget
from services.model_budget import ModelBudgetExceeded


class AuthorizedProviderBudget(ReservedBudget):
    def __init__(self, path, limit, *, authorization: CNYAuthorization, stage: str, pricing_checked: str,
                 max_output_tokens: int = 8192):
        super().__init__(path, limit, max_output_tokens=max_output_tokens)
        self.authorization, self.stage, self.pricing_checked = authorization, stage, pricing_checked
        self.stopped = False
        self.provider_stop = None

    @property
    def budget_stopped(self):
        """Provider unavailability stops execution without exhausting budget."""
        return self.stopped and self.provider_stop is None

    def raise_if_stopped(self):
        if self.provider_stop is not None:
            from services.llm_gateway import ProviderUnavailableError

            raise ProviderUnavailableError(self.provider_stop)
        if self.stopped:
            raise ModelBudgetExceeded("Paid run already stopped; no further provider calls permitted")

    async def call(self, operation, call, kwargs):
        self.raise_if_stopped()
        try:
            return await self._call(operation, call, kwargs)
        except (AcceptanceBudgetError, ModelBudgetExceeded) as error:
            self.stopped = True
            self.save()
            raise ModelBudgetExceeded("Paid run stopped at conservative request budget gate") from error
        except Exception as error:
            from services.llm_gateway import provider_failure_details

            details = provider_failure_details(error)
            # Authentication/balance/access failures cannot improve by silently
            # spending on more cases. Unknown charges remain fully reserved.
            if details is not None and details.get("http_status") in {401, 402, 403}:
                self.provider_stop = details
                self.stopped = True
                self.save()
            raise

    async def _call(self, operation, call, kwargs):
        request_id = uuid.uuid4().hex
        row = None
        requested_model = kwargs.get("model")

        async def reserved_call(**bounded):
            nonlocal row
            row = self.requests[-1]  # Captured before the first await; never reused after I/O.
            row["authorization_request_id"] = request_id
            self.save()
            self.authorization.reserve("embedding" if operation == "embedding" else self.stage,
                                       row["upper_cny"], request_id, allow_usage_settlement=True)
            try:
                return await call(**bounded)
            except Exception as error:
                from services.llm_gateway import provider_failure_details

                details = provider_failure_details(error)
                if details is not None:
                    row["provider_failure"] = details
                raise

        response = await super().call(operation, reserved_call, kwargs)
        if not row["usage_complete"]:
            row["settlement_status"] = "unknown_usage_full_reservation_retained"
            self.save()
            return response
        receipt = {"operation": operation, "requested_model": requested_model,
                   "served_model": getattr(response, "model", None), "usage_complete": True,
                   "prompt_tokens": row["input_tokens"], "completion_tokens": row["output_tokens"],
                   "total_tokens": getattr(response.usage, "total_tokens", None),
                   "pricing_checked": self.pricing_checked, "provider_response_id": getattr(response, "id", None)}
        try:
            confirmed = self.authorization.settle_confirmed_usage(request_id, receipt)
        except ValueError as error:
            row.update(settlement_status="failed_full_reservation_retained", settlement_error=type(error).__name__)
            self.save()
            raise ModelBudgetExceeded("Usage settlement failed; no additional provider calls permitted") from error
        row.update(confirmed_upper_cny=confirmed, settlement_status="confirmed_conservative_upper",
                   usage_receipt=receipt)
        self.reserved = sum(item.get("confirmed_upper_cny", item["upper_cny"]) for item in self.requests)
        self.save()
        return response
