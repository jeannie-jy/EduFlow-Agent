import base64
from functools import lru_cache

from config import Settings


def test_preflight_imports_and_late_imports_share_same_evaluation_settings(monkeypatch, tmp_path):
    import config
    from agents import llm_client
    from scripts.benchmark_settings import install_benchmark_settings
    from services import knowledge_library, provider_credentials

    @lru_cache
    def early_getter():
        return Settings(_env_file=None, agentic_rag_enabled=False, credential_kek_b64="")

    for module in (config, llm_client, knowledge_library, provider_credentials):
        monkeypatch.setattr(module, "get_settings", early_getter)
    early = early_getter()
    key = b"x" * 32
    expected = Settings(_env_file=None, agentic_rag_enabled=True, web_search_enabled=False,
        credential_kek_b64=base64.b64encode(key).decode(), reranker_model_dir=tmp_path / "shared-cache")
    installed = install_benchmark_settings(expected)
    assert installed is early
    for module in (config, llm_client, knowledge_library, provider_credentials):
        assert module.get_settings() is installed
        assert module.get_settings().agentic_rag_enabled is True
        assert module.get_settings().reranker_model_dir == expected.reranker_model_dir
    assert provider_credentials._kek() == key


def test_second_mode_does_not_keep_candidate_flags_or_previous_secret(monkeypatch):
    import config
    from scripts.benchmark_settings import install_benchmark_settings

    @lru_cache
    def early_getter():
        return Settings(_env_file=None)

    monkeypatch.setattr(config, "get_settings", early_getter)
    first = install_benchmark_settings(Settings(_env_file=None, agentic_rag_enabled=True, credential_kek_b64="first"))
    second = install_benchmark_settings(Settings(_env_file=None, agentic_rag_enabled=False, credential_kek_b64="second"))
    assert second is first is early_getter()
    assert early_getter().agentic_rag_enabled is False
    assert early_getter().credential_kek_b64 == "second"
