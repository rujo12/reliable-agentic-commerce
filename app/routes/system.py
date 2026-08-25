"""System, health and metrics endpoints (spec sections 49, 51, 64)."""
from __future__ import annotations

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from datetime import datetime, timedelta, timezone

from app.services.health import model_health
from app.services.predictor import PREDICTOR
from app.state import STATE
from shared.database.models import (
    AgentAction, DLQEvent, NormalizedEvent, Prediction, RawEvent,
)
from shared.database.session import session_scope
from shared import metrics

router = APIRouter()


@router.get("/health", tags=["system"])
async def health():
    """Public health check used by the deployment platform (spec section 64)."""
    db_ok = True
    model_ok = True
    try:
        async with session_scope() as session:
            await session.scalar(select(func.count()).select_from(RawEvent))
            mh = await model_health(session)
            model_ok = mh["model_loaded"]
    except Exception:  # noqa: BLE001
        db_ok = False
    status = "healthy" if (db_ok and model_ok) else "degraded"
    return {
        "status": status,
        "database": "healthy" if db_ok else "down",
        "streaming": "healthy",  # in-process bus is always available
        "model": "healthy" if model_ok else "down",
    }


@router.get("/metrics", tags=["system"], include_in_schema=False)
async def prometheus_metrics():
    # refresh live gauges best-effort before scraping
    try:
        async with session_scope() as session:
            await model_health(session)
    except Exception:  # noqa: BLE001
        pass
    return Response(content=metrics.render_metrics(), media_type="text/plain; version=0.0.4")


@router.get("/api/v1/system/health", tags=["system"])
async def system_health():
    async with session_scope() as session:
        mh = await model_health(session)
    return {
        "status": mh["status"],
        "model": mh,
        "generator_running": STATE.generator_running,
        "drift_injected": STATE.drift_injected,
        "parser_version": STATE.parser_version,
        "agent_rollout": STATE.agent_rollout,
    }


@router.get("/api/v1/system/metrics", tags=["system"])
async def system_metrics():
    """Live runtime metrics for the Overview screen (spec section 43)."""
    async with session_scope() as session:
        events_processed = await session.scalar(select(func.count()).select_from(RawEvent)) or 0
        normalized = await session.scalar(select(func.count()).select_from(NormalizedEvent)) or 0
        dlq_open = await session.scalar(
            select(func.count()).select_from(DLQEvent).where(DLQEvent.resolved.is_(False))
        ) or 0
        predictions = await session.scalar(select(func.count()).select_from(Prediction)) or 0
        actions_executed = await session.scalar(
            select(func.count()).select_from(AgentAction).where(AgentAction.executed.is_(True))
        ) or 0
        actions_blocked = await session.scalar(
            select(func.count()).select_from(AgentAction).where(AgentAction.status == "blocked")
        ) or 0
        actions_total = await session.scalar(select(func.count()).select_from(AgentAction)) or 0
        unsafe = await session.scalar(
            select(func.count()).select_from(AgentAction).where(AgentAction.unsafe.is_(True))
        ) or 0
        mh = await model_health(session)

    tool_success = round(actions_executed / actions_total, 4) if actions_total else 1.0
    return {
        "pipeline_health": "HEALTHY" if mh["status"] != "DOWN" else "DOWN",
        "events_processed": events_processed,
        "normalized_events": normalized,
        "events_per_second": round(STATE.current_eps(), 2),
        "dlq_size": dlq_open,
        "schema_failure_rate": round(STATE.schema_failure_rate(), 4),
        "feature_freshness_seconds": mh.get("feature_age_seconds"),
        "feature_state": mh.get("state"),
        "model_status": mh["status"],
        "agent_status": STATE.agent_rollout,
        "predictions": predictions,
        "tool_success_rate": tool_success,
        "actions_executed": actions_executed,
        "actions_blocked": actions_blocked,
        "unsafe_actions": unsafe,
    }


@router.get("/api/v1/ml/health", tags=["system"])
async def ml_health():
    """Model health card (spec section 46)."""
    async with session_scope() as session:
        mh = await model_health(session)
        total = await session.scalar(select(func.count()).select_from(Prediction)) or 0
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=60)
        recent = await session.scalar(
            select(func.count()).select_from(Prediction).where(Prediction.predicted_at >= cutoff)
        ) or 0
        last = await session.scalar(
            select(Prediction).order_by(Prediction.predicted_at.desc()).limit(1)
        )
    return {
        "model_version": mh["model_version"],
        "status": mh["status"],
        "reason": mh["reason"],
        "feature_state": mh.get("state"),
        "feature_age_seconds": mh.get("feature_age_seconds"),
        "predictions_total": total,
        "predictions_per_minute": recent,
        "last_prediction": {
            "shipment_id": last.shipment_id,
            "recovery_probability": last.recovery_probability,
            "expected_recoverable_gmv": last.expected_recoverable_gmv,
        } if last else None,
        "synthetic_metrics": PREDICTOR.metrics_summary,
    }
