import json
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import local_reranker
from services.local_reranker import LocalReranker, token_windows, verify_model


def test_windows_cover_every_token_including_the_tail_without_over_budget():
    for length in (1, 128, 512, 1200, 3000):
        windows = token_windows(length, 384)
        assert windows[0][0] == 0 and windows[-1][1] == length
        assert all(end - start <= 384 for start, end in windows)
        assert all(windows[i + 1][0] <= windows[i][1] for i in range(len(windows) - 1))


def test_prepared_model_identity_and_all_bytes_are_rechecked(tmp_path, monkeypatch):
    names = ("config.json", "model.safetensors")
    for name in names:
        (tmp_path / name).write_text("synthetic pinned fixture", encoding="utf-8")
    hashes = {name: local_reranker.file_sha256(tmp_path / name) for name in names}
    monkeypatch.setattr(local_reranker, "MODEL_FILES", names)
    monkeypatch.setattr(local_reranker, "WEIGHTS_SHA256", hashes["model.safetensors"])
    monkeypatch.setattr(local_reranker, "MODEL_SHA256", hashes)
    manifest = {"model_id": local_reranker.MODEL_ID, "revision": local_reranker.MODEL_REVISION, "files": hashes}
    (tmp_path / "eduflow-model.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert verify_model(tmp_path) == manifest
    (tmp_path / "config.json").write_text("changed configuration", encoding="utf-8")
    with pytest.raises(ValueError, match="file_mismatch"):
        verify_model(tmp_path)


def test_invalid_inference_budget_is_rejected_before_loading_model(tmp_path):
    backend = LocalReranker(Path(tmp_path))
    for query, rows in (("", []), ("query", [{"content": "x" * 1201}]), ("query", [{"content": "valid"}] * 41)):
        with pytest.raises(ValueError):
            backend.rank(query, rows)
    assert backend.model is None


def test_cuda_oom_restarts_all_windows_on_cpu_and_preserves_tail(monkeypatch, tmp_path):
    class OOM(Exception):
        pass

    class Tensor:
        def __init__(self, data):
            self.data = data

        def to(self, _device):
            return self

        def reshape(self, *_shape):
            return self

        def float(self):
            return self

        def cpu(self):
            return self

        def tolist(self):
            return self.data

    class Tokenizer:
        def __call__(self, text, **kwargs):
            return {"input_ids": [ord(char) for char in text],
                    "offset_mapping": [(i, i + 1) for i in range(len(text))]}

        def num_special_tokens_to_add(self, **kwargs):
            return 4

        def prepare_for_model(self, query, pair_ids, **kwargs):
            return {"input_ids": [*query, -1, *pair_ids]}

        def pad(self, inputs, **kwargs):
            assert len(inputs) <= 4
            return {"input_ids": Tensor([item["input_ids"] for item in inputs])}

    class Model:
        calls = 0

        def __call__(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise OOM()
            return SimpleNamespace(logits=Tensor([10.0 if ord("X") in data else -5.0
                                                 for data in kwargs["input_ids"].data]))

        def to(self, device):
            assert device == "cpu"
            return self

        def float(self):
            return self

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        inference_mode=nullcontext, cuda=SimpleNamespace(OutOfMemoryError=OOM, empty_cache=lambda: None)))
    backend = LocalReranker(tmp_path)
    backend.tokenizer, backend.model, backend.device = Tokenizer(), Model(), "cuda"
    monkeypatch.setattr(backend, "_load", lambda: None)
    rows = [{"chunk_id": "tail", "content": "a" * 1100 + "X", "rrf_score": 0},
            {"chunk_id": "noise1", "content": "unrelated", "rrf_score": 0.2},
            {"chunk_id": "noise2", "content": "unrelated", "rrf_score": 0.1}]
    ranked, trace = backend.rank("tail", rows)
    assert trace["device"] == "cpu" and trace["degradation_reason"] == "cuda_out_of_memory"
    assert trace["window_count"] == 5 and backend.model.calls == 3
    assert ranked[0]["chunk_id"] == "tail" and ranked[0]["content"] == rows[0]["content"]
    assert ranked[0]["rerank_window"]["end"] == 1101
    assert not trace["query_truncated"] and not trace["passage_truncated"]
