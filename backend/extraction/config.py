"""Strict TOML configuration loader for offline extraction (`backend/extraction/config.toml`)."""

import hashlib
import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

CONFIG_PATH = Path(__file__).with_name("config.toml")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StopwordsConfig(_StrictModel):
    experimental_extra: list[str]
    acronym_stop: list[str]


class FacetWeightsConfig(_StrictModel):
    definition: float = Field(gt=0)
    claim: float = Field(gt=0)
    figure_evidence: float = Field(gt=0)
    quantity_metric: float = Field(gt=0)
    method_apparatus_pointer: float = Field(gt=0)
    method_apparatus_prose: float = Field(gt=0)
    control_assumption: float = Field(gt=0)


class NlpConfig(_StrictModel):
    model: str
    facet_weights: FacetWeightsConfig
    role_priors: dict[str, dict[str, float]]


class QuantityConfig(_StrictModel):
    relative_tolerance: float = Field(ge=0)
    sig_fig_factor: float = Field(gt=0)


class VerbsConfig(_StrictModel):
    contrast: list[str]
    support: list[str]
    contrast_conjunctions: list[str]


class ZoningWeightsConfig(_StrictModel):
    hypothesis_cue: float = Field(ge=0)
    hypothesis_bound: float = Field(ge=0)
    apparatus_cue: float = Field(ge=0)
    apparatus_parameter: float = Field(ge=0)
    control_cue: float = Field(ge=0)
    statistical_cue: float = Field(ge=0)
    observation_cue: float = Field(ge=0)
    observation_measurement: float = Field(ge=0)
    observation_figure_ref: float = Field(ge=0)
    interpretation_cue: float = Field(ge=0)
    interpretation_contradicts: float = Field(ge=0)


class ZoningSectionBonusesConfig(_StrictModel):
    methods_apparatus: float = Field(ge=0)
    methods_statistical: float = Field(ge=0)
    results_observation: float = Field(ge=0)
    discussion_interpretation: float = Field(ge=0)


class ZoningConfig(_StrictModel):
    min_sentence_length: int = Field(ge=1)
    min_zone_score: float = Field(ge=0)
    min_selection_score: float = Field(ge=0)
    previous_work_damping: float = Field(ge=0, le=1)
    weights: ZoningWeightsConfig
    section_bonuses: ZoningSectionBonusesConfig


class GatingConfig(_StrictModel):
    min_measurements_with_context: int = Field(ge=0)
    min_data_figures_with_measurements: int = Field(ge=0)
    min_proc_hits_with_measurements: int = Field(ge=0)
    min_data_figures_alone: int = Field(ge=0)
    min_proc_hits_with_figures: int = Field(ge=0)
    min_proc_hits_with_section: int = Field(ge=0)


class SelectionConfig(_StrictModel):
    max_total_nodes: int = Field(ge=1)
    bonus_figure_ref: float = Field(ge=0)
    bonus_measurement: float = Field(ge=0)
    bonus_methods_ref: float = Field(ge=0)


class ConsolidationConfig(_StrictModel):
    quantity_min_shared_terms: int = Field(ge=0)
    quantity_min_jaccard: float = Field(ge=0, le=1)
    cross_unit_min_jaccard: float = Field(ge=0, le=1)
    contradiction_min_shared_terms: int = Field(ge=1)


class ExperimentalConfig(_StrictModel):
    quantity: QuantityConfig
    si_units: dict[str, tuple[str, float]]
    verbs: VerbsConfig
    zoning: ZoningConfig
    gating: GatingConfig
    selection: SelectionConfig
    consolidation: ConsolidationConfig


class ExtractionConfig(_StrictModel):
    stopwords: StopwordsConfig
    nlp: NlpConfig
    experimental: ExperimentalConfig


def load_config(path: Path = CONFIG_PATH) -> ExtractionConfig:
    """Parse and strictly validate extraction TOML configuration."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return ExtractionConfig.model_validate(raw)


@lru_cache(maxsize=1)
def get_config() -> ExtractionConfig:
    """Return the cached default extraction configuration."""
    return load_config(CONFIG_PATH)


def config_digest(path: Path = CONFIG_PATH) -> str:
    """Return a deterministic SHA-256 prefix for cache-fingerprint invalidation."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
