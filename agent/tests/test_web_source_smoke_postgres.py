"""Actual disposable DB and local ranker; supplier/model responses are mocked."""

import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from evals.acceptance_bundle import model_configuration
from evals.cny_budget import CNYAuthorization
from evals.tavily_budget import GuardedTavilyTransport
from scripts import run_web_source_smoke as smoke
from services.provider_credentials import CredentialContext
from services.teaching_evidence import digest

pytestmark = pytest.mark.skipif(os.getenv("EDUFLOW_TEST_WEB_SMOKE_OFFLINE") != "1",
                               reason="explicit disposable DB / real local reranker execution required")


@pytest.mark.asyncio
async def test_source_runner_actual_db_seed_snapshot_rank_and_cleanup(monkeypatch, tmp_path):
    import config

    root = Path(smoke.__file__).resolve().parents[2]
    settings = config.Settings(_env_file=str(root / ".env"))
    settings.tavily_api_key = "offline-no-real-key"
    monkeypatch.setattr(config, "Settings", lambda **kwargs: settings)
    owner = uuid.uuid4()
    generation = CredentialContext(uuid.uuid4(), 1, "deepseek", "generation",
                                   "https://api.deepseek.com/v1", "deepseek-flash", "offline")
    embedding = CredentialContext(uuid.uuid4(), 1, "dashscope", "embedding",
                                  "https://dashscope.aliyuncs.com/compatible-mode/v1", "text-embedding-v4", "offline")
    monkeypatch.setattr(smoke, "read_credential_context",
                        AsyncMock(return_value=(owner, generation, embedding, (65536, 1), None)))
    monkeypatch.setattr("services.knowledge_library._canonical_credential_available", lambda: False)
    forbidden = Mock(side_effect=AssertionError("No model or embedding SDK permitted"))
    monkeypatch.setattr("agents.llm_client._get_llm_client", forbidden)
    monkeypatch.setattr("agents.llm_client._get_embedding_client", forbidden)
    ledger = CNYAuthorization(tmp_path / "isolated-authorization.sqlite3")
    monkeypatch.setattr("evals.cny_budget.CNYAuthorization", lambda path: ledger)
    requests = []

    async def supplier(request):
        requests.append(request.url.path)
        data = {"usage": {"credits": 1}, "request_id": "offline"}
        if request.url.path == "/search":
            data["results"] = [{"url": "https://example.edu/bfs"}]
        else:
            data["results"] = [{"url": "https://example.edu/bfs", "title": "Synthetic BFS source",
                "raw_content": "Breadth-first search uses a first-in first-out queue. " * 6}]
        return httpx.Response(200, json=data)

    monkeypatch.setattr("evals.tavily_budget.GuardedTavilyTransport",
                        lambda budget: GuardedTavilyTransport(budget, transport=httpx.MockTransport(supplier)))
    monkeypatch.setattr("services.web_retrieval.public_url", AsyncMock(side_effect=lambda url: url))
    monkeypatch.setattr("services.web_retrieval.screen_pages", AsyncMock(side_effect=lambda pages: pages))

    async def assessment(plan, sources, missing):
        return {"missing_component_ids": [] if sources else missing, "conflicting_component_ids": []}

    monkeypatch.setattr("services.gap_retrieval.assess_evidence", assessment)
    args = SimpleNamespace(credential_material_id=str(uuid.uuid4()), output_dir=tmp_path / "run",
                           budget_cny=Decimal(".35"), pricing_checked=datetime.now(UTC).date().isoformat())
    bound = {"revision": "offline-test-only", "public_query": None,
             "model_config_sha256": digest(model_configuration(generation, embedding))}
    report = await smoke.run(args, bound)
    assert report.get("supplier_source_chain_verified"), report
    assert report["database_cleaned"] and report["snapshot_count"] == 1
    assert report["initial_local_source_count"] == 0
    assert requests == ["/search", "/extract"]
    assert report["conservative_usage_upper_cny"] == "0.160000000"
    assert not report["full_agentic_acceptance"]
    forbidden.assert_not_called()


@pytest.fixture(autouse=True)
def stub_query_generation(monkeypatch):
    monkeypatch.setattr("services.web_query_generation.generate_queries", AsyncMock(return_value=[
        {"query": "BFS queue order", "component_ids": ["g1.c1"]}]))
