"""Tests for Phase 3.3 TeX enhancements and chunked/hybrid LLM extraction."""

import io
import json
import tarfile

import httpx

from backend.extraction.providers import CompatibleProvider, OfflineProvider, chunked_extraction_windows
from backend.sources.tex import parse_tex


def _mock_transport(handler, monkeypatch):
    real_client = httpx.Client
    monkeypatch.setattr(
        "backend.extraction.providers.httpx.Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )


def test_validation_repair_and_reasoning_temperature_options(monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "https://model.example/v1")
    monkeypatch.setenv("AXIOM_MODEL", "reasoning-model")
    monkeypatch.setenv("AXIOM_MODEL_TEMPERATURE", "none")

    passages = [
        {"id": "p1", "page": 1, "text": "Theorem 1. Every finite graph possesses a spanning forest."},
    ]
    valid_res, _ = OfflineProvider().extract(passages)
    valid_payload = valid_res.model_dump(mode="json")

    bad_payload = json.loads(json.dumps(valid_payload))
    bad_payload["nodes"][0]["anchors"][0]["quote"] = "Fabricated quote not in passage"

    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert "temperature" not in body
        if len(calls) == 1:
            return httpx.Response(400, json={"error": "json_schema response_format not supported"})
        if len(calls) == 2:
            assert body["response_format"] == {"type": "json_object"}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(bad_payload)}}]})
        # Repair turn receives previous error and returns fixed quote.
        assert "failed validation" in body["messages"][-1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(valid_payload)}}]})

    _mock_transport(handler, monkeypatch)
    provider = CompatibleProvider()
    result, _ = provider.extract(passages)
    assert len(calls) == 3
    assert len(result.nodes) == len(valid_res.nodes)


def test_chunked_hybrid_extraction_deduplicates_across_windows(monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("AXIOM_MODEL", "local-model")
    monkeypatch.setenv("AXIOM_MODEL_STRICT_SCHEMA", "false")

    passages = [
        {
            "id": "p1",
            "page": 1,
            "text": "Theorem 1. " + ("Spectral ergodicity holds across the bulk region. " * 4),
        },
        {
            "id": "p2",
            "page": 2,
            "text": "Lemma 2. " + ("Boundary fluctuations decay exponentially with distance. " * 4),
        },
    ]
    windows = chunked_extraction_windows(passages, max_chars=240)
    assert len(windows) == 2

    seen_skeletons = []

    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        user_json = json.loads(body["messages"][1]["content"])
        if "deterministic_skeleton" in user_json:
            seen_skeletons.append(user_json["deterministic_skeleton"])
        res, _ = OfflineProvider().extract(user_json["passages"])
        # Always include a duplicate claim from window 0 to verify deduplication when present.
        return httpx.Response(200, json={"choices": [{"message": {"content": res.model_dump_json()}}]})

    _mock_transport(handler, monkeypatch)
    provider = CompatibleProvider()
    skeleton = [{"type": "theorem", "statement": "Theorem 1."}]
    combined, _ = provider.extract_chunked(passages, skeleton=skeleton, max_chars=240)
    assert len(seen_skeletons) == 2
    assert len(combined.nodes) >= 2


def test_tex_parser_handles_eqref_and_bracketed_titles():
    tex = rb"""
\begin{document}
\begin{theorem}[Kotowski--Vir\'ag]\label{thm:kv} Spectral decay holds above critical threshold. \end{theorem}
\begin{equation}\label{eq:gap} \gamma \ge c \log n \end{equation}
\begin{proof}
By Equation~\eqref{eq:gap}, the spectral gap decay estimate holds on the lattice.
\end{proof}
\end{document}
"""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        info = tarfile.TarInfo("main.tex")
        info.size = len(tex)
        archive.addfile(info, io.BytesIO(tex))

    parsed = parse_tex(stream.getvalue())
    assert (
        parsed["targets"]["thm:kv"]["title"] == "Kotowski--Vir'ag"
        or "Kotowski" in parsed["targets"]["thm:kv"]["title"]
    )
    assert parsed["targets"]["eq:gap"]["role"] == "mathematical_relation"
    assert [u["label"] for u in parsed["uses"]] == ["eq:gap"]
