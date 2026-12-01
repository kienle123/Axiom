"""Strict TOML configuration loader for retrieval & document graph (`backend/retrieval/config.toml`)."""

import hashlib
import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

CONFIG_PATH = Path(__file__).with_name("config.toml")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RetrievalStopwordsConfig(_StrictModel):
    semantic_extra: list[str]
    doc_graph_extra: list[str]


class ChannelWeightsConfig(_StrictModel):
    alias: tuple[float, float, float]
    definition: tuple[float, float, float]
    condition: tuple[float, float, float]
    default: tuple[float, float, float]


class SemanticConfig(_StrictModel):
    min_similarity: float = Field(ge=0, le=1)
    max_queries_per_kind: int = Field(ge=1)
    matches_per_query: int = Field(ge=1)
    rrf_k: float = Field(gt=0)
    submodular_beta: float = Field(ge=0)
    marginal_min: float = Field(ge=0)
    mmr_threshold: float = Field(ge=0, le=1)
    mmr_penalty: float = Field(ge=0, le=1)
    minilm_min_cos: float = Field(ge=0, le=1)
    default_role_prior: float = Field(gt=0)
    ppr_entity_seed_weight: float = Field(ge=0)
    ppr_top_rrf_seeds: int = Field(ge=1)
    ppr_seed_scale: float = Field(gt=0)
    ppr_seed_max: float = Field(gt=0)
    pool_top_rrf: int = Field(ge=1)
    pool_top_ppr: int = Field(ge=1)
    pool_min_ppr: float = Field(ge=0)
    query_types: list[str]
    reference_kinds: list[str]
    channel_weights: ChannelWeightsConfig


class DocGraphConfig(_StrictModel):
    skip_roles: list[str]
    deterministic_edge_weight: float = Field(ge=0)
    proximity_window: int = Field(ge=0)
    proximity_decay: float = Field(ge=0)
    alias_weight: float = Field(ge=0)
    glossary_weight: float = Field(ge=0)
    acronym_weight: float = Field(ge=0)
    quantity_weight: float = Field(ge=0)
    mention_registered_weight: float = Field(ge=0)
    mention_acronym_weight: float = Field(ge=0)
    figure_hub_weight: float = Field(ge=0)
    methods_hub_weight: float = Field(ge=0)
    idf_min: float = Field(ge=0)
    idf_top_k: int = Field(ge=1)
    idf_weight_cap: float = Field(gt=0)
    cocitation_numerator: float = Field(ge=0)
    knn_min_similarity: float = Field(ge=0, le=1)
    knn_top_k: int = Field(ge=1)
    ppr_gamma: float = Field(gt=0, lt=1)
    ppr_steps: int = Field(ge=1)
    bridge_max_hops: int = Field(ge=1)


class RetrievalConfig(_StrictModel):
    stopwords: RetrievalStopwordsConfig
    semantic: SemanticConfig
    doc_graph: DocGraphConfig


def load_config(path: Path = CONFIG_PATH) -> RetrievalConfig:
    """Parse and strictly validate retrieval TOML configuration."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return RetrievalConfig.model_validate(raw)


@lru_cache(maxsize=1)
def get_config() -> RetrievalConfig:
    """Return the cached default retrieval configuration."""
    return load_config(CONFIG_PATH)


def config_digest(path: Path = CONFIG_PATH) -> str:
    """Return a deterministic SHA-256 prefix for cache-fingerprint invalidation."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
