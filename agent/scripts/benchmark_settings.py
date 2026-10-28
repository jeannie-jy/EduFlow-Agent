"""Install an evaluation's settings without leaving early imports on defaults."""

from __future__ import annotations


def install_benchmark_settings(settings):
    import config

    # Some offline-preflight helpers already imported `get_settings` by value.
    # Replacing config.get_settings alone cannot update those references.
    # Populate the existing cached object before exposing the same instance to
    # late imports. Keep secrets in memory; never serialize them into receipts.
    cached = config.get_settings()
    for field in type(settings).model_fields:
        setattr(cached, field, getattr(settings, field))
    config.get_settings = lambda: cached
    return cached
