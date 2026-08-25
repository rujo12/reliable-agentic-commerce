"""Central configuration for Reliable Agentic Commerce.

Supports two deployment profiles selected via APP_ENV:

  * ``local``      -> Docker stack (PostgreSQL + Redpanda/Kafka event bus)
  * ``production`` -> single-process profile (SQLite + in-process event bus)

No source-code edits are required to switch profiles; everything is driven by
environment variables. Sensible defaults make the single-process profile boot
with zero configuration so the public demo can start immediately.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ----- profile -----------------------------------------------------------
    app_env: Literal["local", "production"] = Field(default="production")
    service_name: str = Field(default="rac")

    # ----- event bus ---------------------------------------------------------
    # "inprocess" -> InProcessEventBus (no external broker required)
    # "kafka"     -> KafkaEventBus (Redpanda / Kafka compatible)
    event_bus: Literal["inprocess", "kafka"] = Field(default="inprocess")
    kafka_bootstrap_servers: str = Field(default="redpanda:9092")

    # ----- database ----------------------------------------------------------
    # If DATABASE_URL is unset we fall back to a local SQLite file so the
    # single-process profile always has a working database.
    database_url: str = Field(default="sqlite+aiosqlite:///./rac.db")

    # ----- event generator ---------------------------------------------------
    generator_autostart: bool = Field(default=True)
    generator_events_per_second: float = Field(default=8.0)
    generator_ndr_fraction: float = Field(default=0.35)

    # ----- data-quality / guardrail thresholds (spec section 21) -------------
    schema_failure_rate_threshold: float = Field(default=0.01)
    max_feature_age_seconds: int = Field(default=300)
    min_data_quality_score: float = Field(default=0.98)
    dlq_incident_threshold: int = Field(default=50)
    model_min_confidence: float = Field(default=0.55)

    # ----- agent planner thresholds (spec section 29) ------------------------
    agent_high_prob_threshold: float = Field(default=0.70)
    agent_high_gmv_threshold: float = Field(default=2000.0)
    agent_medium_prob_threshold: float = Field(default=0.50)

    # ----- demo behaviour ----------------------------------------------------
    # In demo mode we accelerate the freshness clock so a reviewer does not
    # have to wait 5 real minutes to watch features go stale.
    demo_stale_after_seconds: int = Field(default=25)
    demo_auto_reset_seconds: int = Field(default=1800)

    # ----- model artifact ----------------------------------------------------
    model_path: str = Field(default="ml/artifacts/recovery_model_v1.joblib")
    model_version: str = Field(default="recovery_model_v1")

    @property
    def is_local(self) -> bool:
        return self.app_env == "local"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
