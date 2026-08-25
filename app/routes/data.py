"""Data-quality, incidents, DLQ, features, predictions, traces (spec section 49)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import desc, func, select

from app.services.health import model_health
from app.services.quality import compute_and_store
from shared.database.models import (
    DLQEvent, Incident, Prediction, ShipmentFeatures, TraceEvent,
)
from shared.database.session import session_scope
from shared.schemas.features import FEATURE_ORDER

router = APIRouter(prefix="/api/v1", tags=["data"])


@router.get("/data-quality")
async def data_quality():
    async with session_scope() as session:
        results = await compute_and_store(session)
    return {"datasets": results}


@router.get("/incidents")
async def list_incidents():
    async with session_scope() as session:
        rows = (await session.scalars(
            select(Incident).order_by(desc(Incident.opened_at))
        )).all()
    return {"incidents": [_incident_dict(r) for r in rows]}


@router.get("/incidents/{incident_id}")
async def get_incident(incident_id: int):
    async with session_scope() as session:
        row = await session.get(Incident, incident_id)
        if row is None:
            raise HTTPException(404, "incident not found")
        return _incident_dict(row)


@router.get("/dlq")
async def dlq(limit: int = 100):
    async with session_scope() as session:
        total = await session.scalar(select(func.count()).select_from(DLQEvent)) or 0
        unresolved = await session.scalar(
            select(func.count()).select_from(DLQEvent).where(DLQEvent.resolved.is_(False))
        ) or 0
        rows = (await session.scalars(
            select(DLQEvent).order_by(desc(DLQEvent.first_failed_at)).limit(limit)
        )).all()
    return {
        "total": total, "unresolved": unresolved,
        "records": [{
            "id": r.id, "event_id": r.event_id, "trace_id": r.trace_id,
            "producer": r.producer, "schema_version": r.schema_version,
            "failure_type": r.failure_type, "failure_reason": r.failure_reason[:200],
            "retry_count": r.retry_count, "resolved": r.resolved,
            "raw_payload": r.raw_payload,
        } for r in rows],
    }


@router.get("/features/{shipment_id}")
async def features(shipment_id: str):
    async with session_scope() as session:
        row = await session.scalar(
            select(ShipmentFeatures).where(ShipmentFeatures.shipment_id == shipment_id)
        )
        if row is None:
            raise HTTPException(404, "features not found")
        mh = await model_health(session)
    return {
        "shipment_id": shipment_id,
        "features": {name: getattr(row, name) for name in FEATURE_ORDER},
        "generated_at": row.generated_at.isoformat(),
        "feature_state": mh.get("state"),
        "feature_age_seconds": mh.get("feature_age_seconds"),
    }


@router.get("/predictions/{shipment_id}")
async def predictions(shipment_id: str):
    async with session_scope() as session:
        row = await session.scalar(
            select(Prediction).where(Prediction.shipment_id == shipment_id)
            .order_by(desc(Prediction.predicted_at)).limit(1)
        )
        if row is None:
            raise HTTPException(404, "prediction not found")
    return {
        "shipment_id": row.shipment_id, "model_version": row.model_version,
        "recovery_probability": row.recovery_probability,
        "expected_recoverable_gmv": row.expected_recoverable_gmv,
        "predicted_at": row.predicted_at.isoformat(),
        "feature_generated_at": row.feature_generated_at.isoformat(),
        "trace_id": row.trace_id,
    }


@router.get("/traces/{trace_id}")
async def trace(trace_id: str):
    async with session_scope() as session:
        rows = (await session.scalars(
            select(TraceEvent).where(TraceEvent.trace_id == trace_id).order_by(TraceEvent.seq)
        )).all()
    if not rows:
        raise HTTPException(404, "trace not found")
    return {
        "trace_id": trace_id,
        "steps": [{
            "seq": r.seq, "component": r.component, "step": r.step,
            "status": r.status, "detail": r.detail, "ts": r.ts.isoformat(),
        } for r in rows],
    }


def _incident_dict(r: Incident) -> dict:
    return {
        "id": r.id, "key": r.key, "severity": r.severity, "title": r.title,
        "root_cause": r.root_cause, "affected_stream": r.affected_stream,
        "affected_features": r.affected_features, "affected_model": r.affected_model,
        "affected_agent": r.affected_agent, "status": r.status, "details": r.details,
        "opened_at": r.opened_at.isoformat(),
        "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
    }
