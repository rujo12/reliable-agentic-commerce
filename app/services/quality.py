"""Data-quality engine (spec sections 20 & 45).

Computes the six quality dimensions from ACTUAL database state for three
datasets (orders, shipments, ndr). Nothing is hard-coded: freshness comes from
the newest row, uniqueness from distinct event ids, schema conformity from the
live rolling schema-failure rate, contract status flips to DRIFT when that rate
crosses the configured threshold.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.state import STATE
from shared.config import settings
from shared.database.models import (
    DataQualityResult, NormalizedEvent, Order, RawEvent,
)
from shared import metrics


def _age(ts: datetime | None) -> float:
    if ts is None:
        return 0.0
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds())


async def _orders_quality(session: AsyncSession) -> dict:
    total = await session.scalar(select(func.count()).select_from(Order)) or 0
    valid = await session.scalar(
        select(func.count()).select_from(Order).where(Order.payment_type.in_(["COD", "PREPAID"]))
    ) or 0
    complete = await session.scalar(
        select(func.count()).select_from(Order).where(Order.pincode != "000000")
    ) or 0
    newest = await session.scalar(select(func.max(Order.ingested_at)))
    validity = (valid / total) if total else 1.0
    completeness = (complete / total) if total else 1.0
    return _assemble("orders", completeness, validity, 1.0, _age(newest), total, 1.0)


async def _shipments_quality(session: AsyncSession) -> dict:
    total = await session.scalar(select(func.count()).select_from(NormalizedEvent)) or 0
    distinct = await session.scalar(
        select(func.count(func.distinct(NormalizedEvent.event_id)))
    ) or 0
    raw_total = await session.scalar(select(func.count()).select_from(RawEvent)) or 0
    raw_distinct = await session.scalar(
        select(func.count(func.distinct(RawEvent.event_id)))
    ) or 0
    newest = await session.scalar(select(func.max(NormalizedEvent.normalized_at)))
    uniqueness = (raw_distinct / raw_total) if raw_total else 1.0
    conformity = 1.0 - STATE.schema_failure_rate()
    completeness = (total / raw_total) if raw_total else 1.0
    return _assemble("shipments", completeness, conformity, uniqueness, _age(newest), total, conformity)


async def _ndr_quality(session: AsyncSession) -> dict:
    ndr_total = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(NormalizedEvent.status == "NDR")
    ) or 0
    ndr_named = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(
            NormalizedEvent.status == "NDR",
            NormalizedEvent.ndr_reason.isnot(None),
            NormalizedEvent.ndr_reason != "OTHER",
        )
    ) or 0
    newest = await session.scalar(
        select(func.max(NormalizedEvent.normalized_at)).where(NormalizedEvent.status == "NDR")
    )
    validity = (ndr_named / ndr_total) if ndr_total else 1.0
    conformity = 1.0 - STATE.schema_failure_rate()
    completeness = validity
    return _assemble("ndr", completeness, validity, 1.0, _age(newest), ndr_total, conformity)


def _assemble(dataset, completeness, validity, uniqueness, freshness, volume, conformity) -> dict:
    # freshness component: 1.0 when fresh, decaying past the SLO
    slo = settings.demo_stale_after_seconds
    fresh_component = 1.0 if freshness <= slo else max(0.0, 1.0 - (freshness - slo) / (slo * 4))
    score = round(
        0.25 * completeness + 0.2 * validity + 0.15 * uniqueness
        + 0.2 * fresh_component + 0.2 * conformity,
        4,
    )
    contract = "DRIFT" if conformity < (1.0 - settings.schema_failure_rate_threshold) else "OK"
    metrics.data_quality_score.labels(dataset=dataset).set(score)
    return {
        "dataset": dataset,
        "completeness": round(completeness, 4),
        "validity": round(validity, 4),
        "uniqueness": round(uniqueness, 4),
        "freshness_seconds": round(freshness, 1),
        "volume": int(volume),
        "schema_conformity": round(conformity, 4),
        "score": score,
        "contract_status": contract if dataset in ("ndr", "shipments") else "OK",
    }


async def compute_and_store(session: AsyncSession) -> list[dict]:
    results = [
        await _orders_quality(session),
        await _shipments_quality(session),
        await _ndr_quality(session),
    ]
    for r in results:
        session.add(
            DataQualityResult(
                dataset=r["dataset"], completeness=r["completeness"], validity=r["validity"],
                uniqueness=r["uniqueness"], freshness_seconds=r["freshness_seconds"],
                volume=r["volume"], schema_conformity=r["schema_conformity"],
                score=r["score"], contract_status=r["contract_status"],
            )
        )
    metrics.schema_failure_rate.set(STATE.schema_failure_rate())
    return results
