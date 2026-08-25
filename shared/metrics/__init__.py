"""Prometheus-compatible metrics (spec section 51).

All metrics live in a dedicated registry so ``/metrics`` renders a clean
exposition. Gauges that reflect live system state (dlq_size, feature_freshness,
data_quality_score, unsafe_actions_total) are refreshed by the workers as they
run, so the dashboard and Prometheus see the same values.
"""
from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram, CollectorRegistry, generate_latest

REGISTRY = CollectorRegistry()

# ----- counters --------------------------------------------------------------
events_processed_total = Counter(
    "events_processed_total", "Raw events processed", ["producer"], registry=REGISTRY
)
events_validation_failed_total = Counter(
    "events_validation_failed_total", "Events that failed schema validation",
    ["failure_type"], registry=REGISTRY,
)
events_duplicate_total = Counter(
    "events_duplicate_total", "Duplicate events suppressed by idempotency", registry=REGISTRY
)
model_predictions_total = Counter(
    "model_predictions_total", "ML predictions produced", registry=REGISTRY
)
model_prediction_errors_total = Counter(
    "model_prediction_errors_total", "ML prediction errors", registry=REGISTRY
)
agent_runs_total = Counter(
    "agent_runs_total", "Agent runs executed", registry=REGISTRY
)
agent_actions_executed_total = Counter(
    "agent_actions_executed_total", "Mock tool actions executed", ["action_type"], registry=REGISTRY
)
agent_actions_blocked_total = Counter(
    "agent_actions_blocked_total", "Agent actions blocked by guardrails", ["reason"], registry=REGISTRY
)
agent_tool_failures_total = Counter(
    "agent_tool_failures_total", "Mock tool failures", registry=REGISTRY
)
unsafe_actions_total = Counter(
    "unsafe_actions_total", "External actions executed while health gates failing", registry=REGISTRY
)

# ----- gauges (live state) ---------------------------------------------------
dlq_size = Gauge("dlq_size", "Unresolved DLQ records", registry=REGISTRY)
schema_failure_rate = Gauge("schema_failure_rate", "Rolling schema failure rate", registry=REGISTRY)
feature_freshness_seconds = Gauge(
    "feature_freshness_seconds", "Age of freshest feature set", registry=REGISTRY
)
data_quality_score = Gauge(
    "data_quality_score", "Overall data-quality score", ["dataset"], registry=REGISTRY
)
model_status = Gauge(
    "model_status", "Model health (1=healthy,0.5=degraded,0=down)", registry=REGISTRY
)
events_per_second = Gauge("events_per_second", "Ingestion rate", registry=REGISTRY)

# ----- histograms ------------------------------------------------------------
pipeline_stage_latency = Histogram(
    "pipeline_stage_latency_seconds", "Per-stage latency", ["stage"], registry=REGISTRY
)


def render_metrics() -> bytes:
    return generate_latest(REGISTRY)
