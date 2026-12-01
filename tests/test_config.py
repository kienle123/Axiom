"""Tests for general and domain TOML configuration loading, strict validation, digests, and packaging."""

import importlib.util
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.core import config as core_cfg
from backend.extraction import config as ext_cfg
from backend.extraction import experimental, indices, local_nlp, providers
from backend.extraction.pipeline import fingerprint
from backend.retrieval import cache, doc_graph, semantic_retrieval
from backend.retrieval import config as ret_cfg

ROOT = Path(__file__).resolve().parents[1]


def _load_service_module():
    spec = importlib.util.spec_from_file_location("axiom_service_cli", ROOT / "scripts/macos/service.py")
    service = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(service)
    return service


def test_default_toml_configs_load_and_sync_with_module_exports():
    cc = core_cfg.get_config()
    ec = ext_cfg.get_config()
    rc = ret_cfg.get_config()
    service = _load_service_module()

    # Core general settings + deduplicated base stopwords
    base_stop = frozenset(cc.stopwords.base)
    assert indices._STOP_WORDS == base_stop
    assert cache._STOP_WORDS == base_stop
    assert base_stop <= experimental._SHARED_TERM_STOP
    assert base_stop <= doc_graph._STOP_WORDS
    assert base_stop <= semantic_retrieval._STOP_WORDS

    schema = providers.strict_schema()
    assert schema["properties"]["nodes"]["maxItems"] == cc.llm.max_nodes_per_call
    assert schema["properties"]["edges"]["maxItems"] == cc.llm.max_edges_per_call
    assert service.DEFAULT_PORT == cc.service.default_port
    assert service.KEEP_RELEASES == cc.service.keep_releases
    assert service.KEEP_UPDATE_BACKUPS == cc.service.keep_update_backups

    # Extraction & retrieval domain configs
    assert local_nlp.MODEL == ec.nlp.model
    assert local_nlp.ROLE_PRIORS == {k: dict(v) for k, v in ec.nlp.role_priors.items()}
    assert experimental._SI_UNITS == dict(ec.experimental.si_units)
    assert semantic_retrieval.MIN_SIMILARITY == rc.semantic.min_similarity
    assert semantic_retrieval.RRF_K == rc.semantic.rrf_k
    assert semantic_retrieval.QUERY_TYPES == set(rc.semantic.query_types)


def test_strict_validation_rejects_unknown_keys_and_invalid_values(tmp_path):
    bad_core = tmp_path / "bad_core.toml"
    raw_core = core_cfg.CONFIG_PATH.read_text(encoding="utf-8")
    bad_core.write_text(raw_core.replace("default_port = 8000", "default_port = 70000"), encoding="utf-8")
    with pytest.raises(ValidationError):
        core_cfg.load_config(bad_core)

    bad_core_extra = tmp_path / "bad_core_extra.toml"
    bad_core_extra.write_text(raw_core + "\n[extra_block]\nx = 1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        core_cfg.load_config(bad_core_extra)

    bad_ext = tmp_path / "bad_extraction.toml"
    raw_ext = ext_cfg.CONFIG_PATH.read_text(encoding="utf-8")
    bad_ext.write_text(raw_ext + "\n[unexpected_section]\nfoo = 1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        ext_cfg.load_config(bad_ext)

    bad_ret = tmp_path / "bad_retrieval.toml"
    raw_ret = ret_cfg.CONFIG_PATH.read_text(encoding="utf-8")
    bad_ret.write_text(raw_ret.replace("rrf_k = 60.0", "rrf_k = -5.0"), encoding="utf-8")
    with pytest.raises(ValidationError):
        ret_cfg.load_config(bad_ret)


def test_config_digest_changes_when_toml_changes_and_affects_fingerprint(tmp_path, monkeypatch):
    p1 = tmp_path / "ext1.toml"
    p1.write_text(ext_cfg.CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    p2 = tmp_path / "ext2.toml"
    p2.write_text(
        ext_cfg.CONFIG_PATH.read_text(encoding="utf-8").replace(
            "max_total_nodes = 24", "max_total_nodes = 25"
        ),
        encoding="utf-8",
    )
    assert ext_cfg.config_digest(p1) == ext_cfg.config_digest(ext_cfg.CONFIG_PATH)
    assert ext_cfg.config_digest(p1) != ext_cfg.config_digest(p2)

    passages = [{"id": "p1", "page": 1, "text": "Theorem 1. Sample text."}]
    fp_before = fingerprint(passages, "auto")
    monkeypatch.setattr(
        "backend.extraction.pipeline.extraction_config_digest", lambda: "custom-digest-override"
    )
    fp_after_ext = fingerprint(passages, "auto")
    assert fp_before != fp_after_ext

    monkeypatch.undo()
    monkeypatch.setattr("backend.extraction.pipeline.core_config_digest", lambda: "custom-core-override")
    fp_after_core = fingerprint(passages, "auto")
    assert fp_before != fp_after_core


def test_macos_service_payload_includes_all_config_tomls():
    service = _load_service_module()
    resolved = {p.resolve() for p in service.payload_files(ROOT)}
    assert core_cfg.CONFIG_PATH.resolve() in resolved
    assert ext_cfg.CONFIG_PATH.resolve() in resolved
    assert ret_cfg.CONFIG_PATH.resolve() in resolved
