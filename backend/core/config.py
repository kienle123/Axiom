"""Strict TOML configuration loader for general application settings (`backend/core/config.toml`)."""

import hashlib
import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

CONFIG_PATH = Path(__file__).with_name("config.toml")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CoreStopwordsConfig(_StrictModel):
    base: list[str]


class PipelineConfig(_StrictModel):
    max_nodes: int = Field(ge=1)
    max_edges: int = Field(ge=1)
    generic_claim_cap: int = Field(ge=0)


class LlmConfig(_StrictModel):
    request_timeout_seconds: int = Field(ge=1)
    input_char_budget: int = Field(ge=1000)
    chunk_window_max_chars: int = Field(ge=1000)
    max_chunk_windows: int = Field(ge=1)
    max_nodes_per_call: int = Field(ge=1)
    max_edges_per_call: int = Field(ge=1)
    max_merged_nodes: int = Field(ge=1)
    max_merged_edges: int = Field(ge=1)
    max_skeleton_items: int = Field(ge=0)
    max_merged_limitations: int = Field(ge=1)
    max_merged_understanding_chars: int = Field(ge=100)


class ServiceConfig(_StrictModel):
    default_port: int = Field(ge=1, le=65535)
    keep_releases: int = Field(ge=1)
    keep_update_backups: int = Field(ge=0)


class CoreConfig(_StrictModel):
    stopwords: CoreStopwordsConfig
    pipeline: PipelineConfig
    llm: LlmConfig
    service: ServiceConfig


def load_config(path: Path = CONFIG_PATH) -> CoreConfig:
    """Parse and strictly validate general TOML configuration."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return CoreConfig.model_validate(raw)


@lru_cache(maxsize=1)
def get_config() -> CoreConfig:
    """Return the cached default general configuration."""
    return load_config(CONFIG_PATH)


def config_digest(path: Path = CONFIG_PATH) -> str:
    """Return a deterministic SHA-256 prefix for cache-fingerprint invalidation."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
