"""Incident detection (spec sections 36 & 37).

Incidents are opened, escalated and resolved from live signals: the rolling
schema-failure rate, the DLQ backlog, feature freshness and model health. The
flagship incident is the courier schema drift (ndr_reason string -> object).
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.health import model_health
from app.state import STATE
from shared.config import settings
from shared.database.models import DLQEvent, Incident
from shared import metrics

DRIFT_KEY = "courier_schema_drift"


async def _unresolved_dlq(session: AsyncSession) -> int:
    return await session.scalar(
        select(func.count()).select_from(DLQEvent).where(DLQEvent.resolved.is_(False))
    ) or 0


async def evaluate_incidents(session: AsyncSession) -> dict:
    sfr = STATE.schema_failure_rate()
    dlq_open = await _unresolved_dlq(session)
    metrics.dlq_size.set(dlq_open)
    mh = await model_health(session)

    incident = await session.scalar(
        select(Incident).where(Incident.key == DRIFT_KEY)
    )

    drift_signal = sfr > settings.schema_failure_rate_threshold or (
        STATE.drift_injected and dlq_open > 0
    )
    recovered = (
        sfr <= settings.schema_failure_rate_threshold
        and dlq_open == 0
        and mh["status"] == "HEALTHY"
        and not STATE.drift_injected
    )

    details = {
        "schema_failure_rate": round(sfr, 4),
        "dlq_unresolved": dlq_open,
        "dlq_incident_threshold": settings.dlq_incident_threshold,
        "feature_state": mh.get("state"),
        "model_status": mh.get("status"),
        "expected_payload": {"ndr_reason": "CUSTOMER_UNREACHABLE"},
        "received_payload": {"ndr_reason": {"code": "CU", "text": "Customer unreachable"}},
    }

    if drift_signal:
        if incident is None:
            incident = Incident(
                key=DRIFT_KEY, severity="SEV-2", title="Courier Schema Drift",
                root_cause="ndr_reason changed from string to object in shipment.raw",
                affected_stream="shipment.raw",
                affected_features="NDR recovery features (reason_code, freshness)",
                affected_model=settings.model_version,
                affected_agent="NDR Recovery Agent",
                status="OPEN", details=details,
            )
            session.add(incident)
        else:
            # escalate to MITIGATING once the compatible parser is deployed
            if STATE.parser_version == "v2" and incident.status == "OPEN":
                incident.status = "MITIGATING"
            incident.details = details
    elif incident is not None and incident.status != "RESOLVED":
        if recovered:
            incident.status = "RESOLVED"
            incident.resolved_at = datetime.now(timezone.utc)
        incident.details = details

    return {"schema_failure_rate": sfr, "dlq_unresolved": dlq_open,
            "incident_status": incident.status if incident else "NONE"}
