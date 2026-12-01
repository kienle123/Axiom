from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from backend.extraction.providers import OfflineProvider
from backend.main import create_app
from backend.retrieval.semantic_model import BATCH_SIZE, DIMENSIONS


def test_optional_semantic_pass_reuses_unchanged_chunks_and_preserves_graph(monkeypatch, tmp_path):
    from backend.retrieval import semantic_retrieval

    calls = []

    class LocalEncoder:
        identity = "test-model"
        asset = SimpleNamespace(name="test.onnx")

        def __init__(self, _directory):
            pass

        def windows(self, text):
            yield 0, len(text), [100]

        def embed(self, inputs):
            assert 0 < len(inputs) <= BATCH_SIZE
            calls.append(len(inputs))
            vectors = np.zeros((len(inputs), DIMENSIONS), dtype=np.float32)
            vectors[:, 0] = 1  # Deliberately overconfident retrieval cannot create edges.
            return vectors

    monkeypatch.setattr(semantic_retrieval, "Encoder", LocalEncoder)
    passages = [
        {"id": "p1", "page": 1, "text": "Theorem 1. Every stationary signal has a stable distribution."},
        {"id": "p2", "page": 2, "text": "Proof. By Lemma 42, the distributional bound holds. QED."},
        {
            "id": "p3",
            "page": 3,
            "text": "Lemma 3. Probability concentrates near the mean for repeated samples.",
        },
    ]
    baseline, _ = OfflineProvider().extract(passages)
    provider = OfflineProvider(semantic=(tmp_path, tmp_path / "cache.sqlite"))
    first, _ = provider.extract(passages)
    report = provider.semantic_report
    assert first == baseline
    assert report["status"] == "complete"
    assert report["embedded_chunks"] == 3
    assert report["cached_chunks"] == 0
    assert {s["reason"] for s in report["suggestions"]} == {"unresolved_reference", "isolated_node"}
    by_id = {p["id"]: p["text"] for p in passages}
    for suggestion in report["suggestions"]:
        query_passages = {anchor["passage_id"] for anchor in suggestion["anchors"]}
        for match in suggestion["matches"]:
            for anchor in match["anchors"]:
                assert anchor["passage_id"] not in query_passages
                assert anchor["quote"] in by_id[anchor["passage_id"]]
    assert calls
    calls.clear()
    provider.extract(passages)
    assert provider.semantic_report["cached_chunks"] == 3
    assert provider.semantic_report["embedded_windows"] == 0
    updated = [*passages[:2], {**passages[2], "text": passages[2]["text"] + " This needs bounded variance."}]
    provider.extract(updated)
    assert provider.semantic_report["cached_chunks"] == 2
    assert provider.semantic_report["embedded_chunks"] == 1


def test_semantic_setup_requires_explicit_download_and_missing_model_keeps_baseline(tmp_path, monkeypatch):
    root = tmp_path / "data"
    monkeypatch.delenv("AXIOM_SEMANTIC_MODEL_DIR", raising=False)
    client = TestClient(create_app(root))
    assert client.get("/api/semantic-model").json()["ready"] is False
    assert client.post("/api/semantic-model", json={}).status_code == 422
    passages = [
        {"id": "p1", "page": 1, "text": "Theorem 1. Every stationary signal has a stable distribution."}
    ]
    provider = OfflineProvider(semantic=(tmp_path / "missing", tmp_path / "cache.sqlite"))
    result, _ = provider.extract(passages)
    baseline, _ = OfflineProvider().extract(passages)
    assert result == baseline
    assert provider.semantic_report["status"] == "unavailable"
    assert not (tmp_path / "cache.sqlite").exists()
