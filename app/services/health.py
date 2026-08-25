"""Feature freshness + model health (spec sections 25, 37, 46).

Model health is derived, not asserted. It degrades automatically when the NDR
feature stream goes stale - which is exactly what happens downstream of schema
drift, because drifted events are quarantined and stop producing normalized NDR
events and therefore stop refreshing features.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.config import settings
from shared.database.models import ShipmentFeatures
from shared import metrics


def _age_seconds(ts: datetime) -> float:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds())


# Operative freshness SLO. In production this is MAX_FEATURE_AGE_SECONDS (300s);
# for a watchable demo we use the accelerated DEMO_STALE_AFTER_SECONDS.
def freshness_slo_seconds() -> int:
    return settings.demo_stale_after_seconds


async def freshest_feature_age(session: AsyncSession) -> float | None:
    newest = await session.scalar(select(func.max(ShipmentFeatures.generated_at)))
    if newest is None:
        return None
    return _age_seconds(newest)


async def feature_state(session: AsyncSession) -> dict:
    age = await freshest_feature_age(session)
    slo = freshness_slo_seconds()
    if age is None:
        state = "NONE"
    elif age <= slo:
        state = "FRESH"
    else:
        state = "STALE"
    if age is not None:
        metrics.feature_freshness_seconds.set(age)
    return {"feature_age_seconds": age, "slo_seconds": slo, "state": state}


async def model_health(session: AsyncSession) -> dict:
    model_loaded = os.path.exists(settings.model_path)
    fs = await feature_state(session)
    if not model_loaded:
        status, reason = "DOWN", "MODEL_ARTIFACT_MISSING"
    elif fs["state"] == "STALE":
        status, reason = "DEGRADED", "FEATURE_DATA_STALE"
    else:
        status, reason = "HEALTHY", "OK"

    metrics.model_status.set({"HEALTHY": 1.0, "DEGRADED": 0.5, "DOWN": 0.0}[status])
    return {
        "status": status,
        "reason": reason,
        "model_version": settings.model_version,
        "model_loaded": model_loaded,
        **fs,
    }
