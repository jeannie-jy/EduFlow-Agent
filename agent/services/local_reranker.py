"""Offline cross-encoder ranking; relevance scores never certify entailment."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import threading
from functools import lru_cache
from pathlib import Path
from time import perf_counter

MODEL_ID = "BAAI/bge-reranker-v2-m3"
MODEL_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
WEIGHTS_SHA256 = "d9e3e081faff1eefb84019509b2f5558fd74c1a05a2c7db22f74174fcedb5286"
MODEL_FILES = ("config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "model.safetensors")
MODEL_SHA256 = {
    "config.json": "13dcd6c31d9fec9d1d8e158702072f62d7fa7d312a64b9fe057bec9a08cfe41a",
    "tokenizer.json": "69564b696052886ed0ac63fa393e928384e0f8caada38c1f4864a9bfbf379c15",
    "tokenizer_config.json": "7e4c1cc848840aeccdd763458c18dd525eb0f795c992e00ebe9c28554e7db2d4",
    "special_tokens_map.json": "8c785abebea9ae3257b61681b4e6fd8365ceafde980c21970d001e834cf10835",
    "model.safetensors": WEIGHTS_SHA256,
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_model(directory: Path) -> dict:
    manifest = json.loads((directory / "eduflow-model.json").read_text(encoding="utf-8"))
    if manifest.get("model_id") != MODEL_ID or manifest.get("revision") != MODEL_REVISION:
        raise ValueError("reranker_model_identity_mismatch")
    hashes = manifest.get("files", {})
    if hashes != MODEL_SHA256 or set(hashes) != set(MODEL_FILES):
        raise ValueError("reranker_model_manifest_mismatch")
    for name in MODEL_FILES:
        if file_sha256(directory / name) != hashes[name]:
            raise ValueError("reranker_model_file_mismatch")
    return manifest


def token_windows(length: int, capacity: int, overlap: int = 64) -> list[tuple[int, int]]:
    """Cover the entire passage, including evidence at the tail."""
    if length < 1 or capacity < 1 or overlap < 0 or overlap >= capacity:
        raise ValueError("invalid_token_window")
    windows, start = [], 0
    while start < length:
        end = min(length, start + capacity)
        windows.append((start, end))
        if end == length:
            break
        start = end - overlap
    return windows


class LocalReranker:
    def __init__(self, directory: Path, device: str = "auto"):
        if device not in {"auto", "cpu", "cuda"}:
            raise ValueError("invalid_reranker_device")
        self.directory, self.requested_device = directory, device
        self.lock = threading.Lock()
        self.model = self.tokenizer = None
        self.device = None
        self.degradation_reason = None

    def _load(self):
        if self.model is not None:
            return
        verify_model(self.directory)
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.device = "cuda" if self.requested_device != "cpu" and torch.cuda.is_available() else "cpu"
        if self.device == "cpu" and self.requested_device != "cpu":
            self.degradation_reason = "cuda_unavailable"
        self.tokenizer = AutoTokenizer.from_pretrained(self.directory, local_files_only=True, trust_remote_code=False, use_fast=True)
        model = AutoModelForSequenceClassification.from_pretrained(
            self.directory, local_files_only=True, trust_remote_code=False, use_safetensors=True,
            torch_dtype=torch.float16 if self.device == "cuda" else torch.float32,
        )
        try:
            self.model = model.to(self.device).eval()
        except torch.cuda.OutOfMemoryError:
            self.device, self.degradation_reason = "cpu", "cuda_out_of_memory"
            self.model = model.to("cpu").float().eval()
            torch.cuda.empty_cache()

    def rank(self, query: str, rows: list[dict]) -> tuple[list[dict], dict]:
        if not isinstance(query, str) or not query.strip() or len(query) > 1000 or len(rows) > 40:
            raise ValueError("reranker_input_budget")
        if any(not isinstance(row.get("content"), str) or not row["content"].strip()
               or not 1 <= len(row["content"]) <= 1200 for row in rows):
            raise ValueError("reranker_passage_budget")
        started = perf_counter()
        with self.lock:
            self._load()
            import torch

            query_ids = self.tokenizer(query, add_special_tokens=False)["input_ids"]
            original_query_tokens = len(query_ids)
            query_ranges = token_windows(original_query_tokens, 128, overlap=32)
            inputs, windows = [], []
            for index, row in enumerate(rows):
                encoded = self.tokenizer(row["content"], add_special_tokens=False, return_offsets_mapping=True)
                for query_start, query_end in query_ranges:
                    query_window = query_ids[query_start:query_end]
                    capacity = 512 - len(query_window) - self.tokenizer.num_special_tokens_to_add(pair=True)
                    for start, end in token_windows(len(encoded["input_ids"]), capacity):
                        inputs.append(self.tokenizer.prepare_for_model(
                            query_window, pair_ids=encoded["input_ids"][start:end], truncation=False,
                            return_attention_mask=True, return_token_type_ids=False,
                        ))
                        offsets = encoded["offset_mapping"]
                        windows.append({"row": index, "start": offsets[start][0], "end": offsets[end - 1][1],
                                        "token_start": start, "token_end": end,
                                        "query_token_start": query_start, "query_token_end": query_end})

            def infer():
                scores = []
                with torch.inference_mode():
                    for start in range(0, len(inputs), 4):
                        batch = self.tokenizer.pad(inputs[start:start + 4], padding=True, return_tensors="pt")
                        batch = {key: value.to(self.device) for key, value in batch.items()}
                        scores.extend(self.model(**batch).logits.reshape(-1).float().cpu().tolist())
                if len(scores) != len(windows) or any(not math.isfinite(score) for score in scores):
                    raise ValueError("reranker_invalid_scores")
                return scores

            try:
                scores = infer()
            except torch.cuda.OutOfMemoryError:
                self.model = self.model.to("cpu").float()
                self.device, self.degradation_reason = "cpu", "cuda_out_of_memory"
                torch.cuda.empty_cache()
                scores = infer()  # Retry the whole batch once; never mix device runs.
            best = {}
            for window, score in zip(windows, scores, strict=True):
                index = window["row"]
                if index not in best or score > best[index]["score"]:
                    best[index] = {**window, "score": score}
            ranked = [{**row, "rerank_score": best[index]["score"], "rerank_window": best[index]}
                      for index, row in enumerate(rows)]
            ranked.sort(key=lambda row: (-row["rerank_score"], -float(row.get("rrf_score", 0)), str(row.get("chunk_id", ""))))
            trace = {"model_id": MODEL_ID, "revision": MODEL_REVISION, "device": self.device,
                "requested_device": self.requested_device, "degradation_reason": self.degradation_reason,
                "batch_size": 4, "max_tokens": 512, "window_count": len(windows),
                "passage_count": len(rows), "query_tokens": original_query_tokens,
                "query_window_count": len(query_ranges), "query_truncated": False, "passage_truncated": False,
                "score_semantics": "relevance_logit_not_support_probability",
                "elapsed_ms": round((perf_counter() - started) * 1000, 3)}
        return ranked, trace


@lru_cache(maxsize=2)
def _backend(directory: str, device: str) -> LocalReranker:
    return LocalReranker(Path(directory), device)


def check_reranker_runtime(directory: Path, device: str) -> dict:
    """Load verified weights and score a relevance pair before formal evaluation."""
    backend = _backend(str(directory.resolve()), device)
    ranked, trace = backend.rank("Which data structure supports breadth-first traversal?", [
        {"chunk_id": "unrelated", "content": "The school office assigns classroom seats."},
        {"chunk_id": "relevant", "content": "Breadth-first search uses a FIFO queue to visit vertices."},
    ])
    if ranked[0]["chunk_id"] != "relevant":
        raise ValueError("reranker_runtime_probe_failed")
    return {**trace, "weights_sha256": WEIGHTS_SHA256}


async def rerank_candidates(query: str, rows: list[dict]) -> tuple[list[dict], dict]:
    from config import get_settings

    settings = get_settings()
    backend = _backend(str(settings.reranker_model_dir.resolve()), settings.reranker_device)
    return await asyncio.to_thread(backend.rank, query, rows)
