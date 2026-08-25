"""Feature engineering worker (spec sections 24 & 25).

Subscribes to ``shipment.normalized``. For NDR shipments it builds the model
feature vector from live data (customer / pincode / courier / merchant RTO rates
computed from observed history, with sensible priors when history is thin),
persists it with a ``generated_at`` timestamp for freshness tracking, scores it
with the model, and emits ``feature.updated`` / ``prediction.completed``.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.predictor import PREDICTOR
from app.services.tracing import record_trace
from shared.database.models import NormalizedEvent, Order, Shipment, ShipmentFeatures
from shared.database.session import session_scope
from shared.events import topics
from shared.events.bus import EventBus
from shared.events.envelope import make_envelope
from shared.logging import get_logger

log = get_logger("features")

_RTO_STATES = ("RTO", "RETURNED")
_PRIOR = 0.15  # prior RTO rate when little history exists
_PRIOR_WEIGHT = 5.0


async def _rate(session: AsyncSession, column, value, states) -> float:
    """Smoothed fraction of `states` among terminal-ish events for an entity."""
    total = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(column == value)
    ) or 0
    hits = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(
            column == value, NormalizedEvent.status.in_(states)
        )
    ) or 0
    # Bayesian smoothing toward the prior so early events are not 0/1 extremes
    return (hits + _PRIOR * _PRIOR_WEIGHT) / (total + _PRIOR_WEIGHT)


async def _delivery_rate(session: AsyncSession, customer_col_value: str) -> float:
    total = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(
            NormalizedEvent.order_id.in_(
                select(Order.order_id).where(Order.customer_id == customer_col_value)
            )
        )
    ) or 0
    delivered = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(
            NormalizedEvent.status == "DELIVERED",
            NormalizedEvent.order_id.in_(
                select(Order.order_id).where(Order.customer_id == customer_col_value)
            ),
        )
    ) or 0
    return (delivered + 0.75 * _PRIOR_WEIGHT) / (total + _PRIOR_WEIGHT)


async def build_features(session: AsyncSession, shipment: Shipment, order: Order) -> dict:
    courier_rto = await _rate(session, NormalizedEvent.courier_id, shipment.courier_id, _RTO_STATES)
    merchant_rto = await _rate(session, NormalizedEvent.merchant_id, shipment.merchant_id, _RTO_STATES)
    pincode_rto = _PRIOR
    if order.pincode and order.pincode != "000000":
        pincode_rto = await _pincode_rate(session, order.pincode)
    customer_rto = await _rate(
        session, NormalizedEvent.order_id, order.order_id, _RTO_STATES
    )
    customer_delivery = await _delivery_rate(session, order.customer_id)

    created = order.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    days_since = max(0.0, (datetime.now(timezone.utc) - created).total_seconds() / 86400.0)

    order_value = order.order_value or 0.0
    return {
        "is_cod": 1 if order.payment_type == "COD" else 0,
        "order_value": order_value,
        "log_order_value": math.log1p(order_value),
        "delivery_attempts": shipment.delivery_attempt or 1,
        "customer_delivery_rate": round(customer_delivery, 4),
        "customer_rto_rate": round(customer_rto, 4),
        "pincode_rto_rate": round(pincode_rto, 4),
        "courier_rto_rate": round(courier_rto, 4),
        "merchant_rto_rate": round(merchant_rto, 4),
        "days_since_order": round(days_since, 4),
    }


async def _pincode_rate(session: AsyncSession, pincode: str) -> float:
    total = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(
            NormalizedEvent.order_id.in_(
                select(Order.order_id).where(Order.pincode == pincode)
            )
        )
    ) or 0
    hits = await session.scalar(
        select(func.count()).select_from(NormalizedEvent).where(
            NormalizedEvent.status.in_(_RTO_STATES),
            NormalizedEvent.order_id.in_(
                select(Order.order_id).where(Order.pincode == pincode)
            ),
        )
    ) or 0
    return (hits + _PRIOR * _PRIOR_WEIGHT) / (total + _PRIOR_WEIGHT)


async def upsert_features(session: AsyncSession, shipment_id: str, order_id: str, feats: dict) -> datetime:
    now = datetime.now(timezone.utc)
    row = await session.scalar(
        select(ShipmentFeatures).where(ShipmentFeatures.shipment_id == shipment_id)
    )
    if row is None:
        row = ShipmentFeatures(shipment_id=shipment_id, order_id=order_id)
        session.add(row)
    row.order_id = order_id
    row.is_cod = feats["is_cod"]
    row.order_value = feats["order_value"]
    row.log_order_value = feats["log_order_value"]
    row.delivery_attempts = feats["delivery_attempts"]
    row.customer_delivery_rate = feats["customer_delivery_rate"]
    row.customer_rto_rate = feats["customer_rto_rate"]
    row.pincode_rto_rate = feats["pincode_rto_rate"]
    row.courier_rto_rate = feats["courier_rto_rate"]
    row.merchant_rto_rate = feats["merchant_rto_rate"]
    row.days_since_order = feats["days_since_order"]
    row.generated_at = now
    return now


class FeatureModelWorker:
    def __init__(self, bus: EventBus):
        self.bus = bus

    async def handle_normalized(self, event: dict) -> None:
        payload = event["payload"]
        if payload.get("status") != "NDR":
            return  # recovery features are only built for NDR shipments
        shipment_id = payload["shipment_id"]
        trace_id = event["trace_id"]
        source_event_id = payload.get("source_event_id", event["event_id"])

        async with session_scope() as session:
            shipment = await session.get(Shipment, shipment_id)
            if shipment is None:
                return
            order = await session.get(Order, shipment.order_id)
            if order is None:
                return
            feats = await build_features(session, shipment, order)
            generated_at = await upsert_features(session, shipment_id, order.order_id, feats)
            await record_trace(session, trace_id, "feature-worker", "FEATURES_CREATED", "OK")

            pred = await PREDICTOR.predict_and_store(
                session, shipment_id, order.order_value, feats, trace_id,
                source_event_id, generated_at,
            )
            if pred is not None:
                await record_trace(
                    session, trace_id, "model-worker", "RECOVERY_PROBABILITY", "OK",
                    f"{pred.recovery_probability:.2f}",
                )

        await self.bus.publish(
            topics.FEATURE_UPDATED,
            make_envelope({"shipment_id": shipment_id}, producer="feature-worker", trace_id=trace_id),
        )
        if pred is not None:
            await self.bus.publish(
                topics.PREDICTION_COMPLETED,
                make_envelope(
                    {"shipment_id": shipment_id, "recovery_probability": pred.recovery_probability},
                    producer="model-worker", trace_id=trace_id,
                ),
            )

    def register(self) -> None:
        self.bus.subscribe(topics.SHIPMENT_NORMALIZED, self.handle_normalized, group="feature-model")


async def rebuild_all(limit: int = 2000) -> int:
    """Recompute features + predictions for every NDR shipment (spec 'rebuild
    features' / recovery step). Refreshes generated_at so freshness returns."""
    rebuilt = 0
    async with session_scope() as session:
        shipments = (await session.scalars(
            select(Shipment).where(Shipment.current_status == "NDR").limit(limit)
        )).all()
        for shipment in shipments:
            order = await session.get(Order, shipment.order_id)
            if order is None:
                continue
            feats = await build_features(session, shipment, order)
            generated_at = await upsert_features(session, shipment.shipment_id, order.order_id, feats)
            await PREDICTOR.predict_and_store(
                session, shipment.shipment_id, order.order_value, feats,
                trace_id=f"tr_rebuild_{shipment.shipment_id[-6:]}",
                source_event_id=f"rebuild:{shipment.shipment_id}",
                feature_generated_at=generated_at,
            )
            rebuilt += 1
    return rebuilt
