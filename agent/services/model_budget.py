"""Shared stop signal for pre-I/O model authorization ceilings."""


class ModelBudgetExceeded(ValueError):
    code = "budget_exceeded"
