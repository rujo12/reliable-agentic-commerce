"""SQLAlchemy models (spec section 19).

The same models run on SQLite (single-process / demo profile) and PostgreSQL
(Docker / cloud profile). Primary keys, indexes, foreign keys, unique
constraints and timestamps are declared explicitly. Idempotency is enforced at
the database level via UNIQUE constraints on ``raw_events.event_id`` and
``agent_actions.idempotency_key``.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, String, Text, JSON,
    UniqueConstraint, Index,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Order(Base):
    __tablename__ = "orders"
    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    merchant_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    order_value: Mapped[float] = mapped_column(Float)
    payment_type: Mapped[str] = mapped_column(String(16))
    pincode: Mapped[str] = mapped_column(String(12), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Shipment(Base):
    __tablename__ = "shipments"
    shipment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(64), ForeignKey("orders.order_id"), index=True)
    merchant_id: Mapped[str] = mapped_column(String(64), index=True)
    courier_id: Mapped[str] = mapped_column(String(32), index=True)
    current_status: Mapped[str] = mapped_column(String(32), index=True)
    ndr_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivery_attempt: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RawEvent(Base):
    __tablename__ = "raw_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # idempotency
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    producer: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(8))
    topic: Mapped[str] = mapped_column(String(64))
    raw_payload: Mapped[dict] = mapped_column(JSON)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NormalizedEvent(Base):
    __tablename__ = "normalized_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    shipment_id: Mapped[str] = mapped_column(String(64), index=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    merchant_id: Mapped[str] = mapped_column(String(64), index=True)
    courier_id: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    ndr_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivery_attempt: Mapped[int] = mapped_column(Integer, default=0)
    event_time: Mapped[str] = mapped_column(String(40))
    normalized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DLQEvent(Base):
    __tablename__ = "dlq_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    producer: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(8))
    raw_payload: Mapped[dict] = mapped_column(JSON)
    failure_type: Mapped[str] = mapped_column(String(64), index=True)
    failure_reason: Mapped[str] = mapped_column(Text)
    first_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ShipmentFeatures(Base):
    __tablename__ = "shipment_features"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shipment_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    is_cod: Mapped[int] = mapped_column(Integer)
    order_value: Mapped[float] = mapped_column(Float)
    log_order_value: Mapped[float] = mapped_column(Float)
    delivery_attempts: Mapped[int] = mapped_column(Integer)
    customer_delivery_rate: Mapped[float] = mapped_column(Float)
    customer_rto_rate: Mapped[float] = mapped_column(Float)
    pincode_rto_rate: Mapped[float] = mapped_column(Float)
    courier_rto_rate: Mapped[float] = mapped_column(Float)
    merchant_rto_rate: Mapped[float] = mapped_column(Float)
    days_since_order: Mapped[float] = mapped_column(Float)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shipment_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    model_version: Mapped[str] = mapped_column(String(32))
    recovery_probability: Mapped[float] = mapped_column(Float)
    expected_recoverable_gmv: Mapped[float] = mapped_column(Float)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    feature_generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_event_id: Mapped[str] = mapped_column(String(64), index=True)
    __table_args__ = (UniqueConstraint("shipment_id", "source_event_id", name="uq_pred_ship_evt"),)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    agent_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    shipment_id: Mapped[str] = mapped_column(String(64), index=True)
    source_event_id: Mapped[str] = mapped_column(String(64), index=True)
    planner: Mapped[str] = mapped_column(String(32))
    planner_decision: Mapped[dict] = mapped_column(JSON)
    guardrail_decision: Mapped[dict] = mapped_column(JSON)
    features_used: Mapped[dict] = mapped_column(JSON)
    feature_generated_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    data_quality: Mapped[dict] = mapped_column(JSON)
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    recovery_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    rollout_mode: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AgentAction(Base):
    __tablename__ = "agent_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_run_id: Mapped[str] = mapped_column(String(64), ForeignKey("agent_runs.agent_run_id"), index=True)
    shipment_id: Mapped[str] = mapped_column(String(64), index=True)
    action_type: Mapped[str] = mapped_column(String(48))
    # dedupe_key (shipment+source_event+action) governs EXECUTION idempotency;
    # idempotency_key is unique per row so guardrail decisions are always recorded.
    dedupe_key: Mapped[str] = mapped_column(String(160), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(32))  # simulated_sent / blocked / failed / shadow
    executed: Mapped[bool] = mapped_column(Boolean, default=False)
    unsafe: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DataQualityResult(Base):
    __tablename__ = "data_quality_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset: Mapped[str] = mapped_column(String(32), index=True)
    completeness: Mapped[float] = mapped_column(Float)
    validity: Mapped[float] = mapped_column(Float)
    uniqueness: Mapped[float] = mapped_column(Float)
    freshness_seconds: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(Integer)
    schema_conformity: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float)
    contract_status: Mapped[str] = mapped_column(String(16))  # OK / DRIFT
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    severity: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(160))
    root_cause: Mapped[str] = mapped_column(Text)
    affected_stream: Mapped[str] = mapped_column(String(64))
    affected_features: Mapped[str] = mapped_column(String(160))
    affected_model: Mapped[str] = mapped_column(String(64))
    affected_agent: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), index=True)  # OPEN / MITIGATING / RESOLVED
    details: Mapped[dict] = mapped_column(JSON)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TraceEvent(Base):
    __tablename__ = "trace_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    component: Mapped[str] = mapped_column(String(48))
    step: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(48))
    detail: Mapped[str] = mapped_column(Text, default="")
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


Index("ix_trace_events_trace_seq", TraceEvent.trace_id, TraceEvent.seq)
