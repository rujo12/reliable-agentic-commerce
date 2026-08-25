"""Pipeline worker: raw -> validate -> (DLQ | normalize -> persist) (spec 5-8,16).

This handler subscribes to ``shipment.raw``. For every event it:
  1. persists the raw event (idempotently, unique event_id),
  2. validates it against the active parser (v1/v2),
  3. on failure quarantines to the DLQ (never deletes) and emits shipment.dlq,
  4. on success normalizes courier tokens and persists a normalized event,
     upserts the shipment row, and emits shipment.normalized.

The same function runs inside the single-process app and inside the Docker
pipeline_worker container.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.normalizer import normalize_ndr_reason, normalize_status
from app.services.parsers import ParseError, parse
from app.services.tracing import record_trace
from app.state import STATE
from shared.database.models import (
    DLQEvent, NormalizedEvent, Order, RawEvent, Shipment,
)
from shared.database.session import session_scope
from shared.events import topics
from shared.events.bus import EventBus
from shared.events.envelope import make_envelope
from shared.logging import get_logger
from shared import metrics

log = get_logger("pipeline")


class PipelineWorker:
    def __init__(self, bus: EventBus):
        self.bus = bus

    async def handle_raw(self, event: dict) -> None:
        payload = event["payload"]
        trace_id = event["trace_id"]
        event_id = event["event_id"]
        producer = event.get("producer", "unknown")

        async with session_scope() as session:
            # ---- idempotent raw persist ------------------------------------
            existing = await session.scalar(
                select(RawEvent).where(RawEvent.event_id == event_id)
            )
            if existing is not None:
                metrics.events_duplicate_total.inc()
                return
            session.add(
                RawEvent(
                    event_id=event_id, trace_id=trace_id, producer=producer,
                    schema_version=event.get("schema_version", "1"),
                    topic=topics.SHIPMENT_RAW, raw_payload=payload,
                )
            )
            metrics.events_processed_total.labels(producer=producer).inc()
            await record_trace(session, trace_id, "ingestion-api", "EVENT_RECEIVED", "OK")

            # ---- validate against active contract --------------------------
            try:
                model = parse(payload, STATE.parser_version)
                STATE.record_validation(ok=True)
                await record_trace(session, trace_id, "validator", "SCHEMA_VALIDATED", "VALID")
            except ParseError as exc:
                STATE.record_validation(ok=False)
                metrics.events_validation_failed_total.labels(
                    failure_type="SCHEMA_VALIDATION_FAILED"
                ).inc()
                await record_trace(
                    session, trace_id, "validator", "SCHEMA_VALIDATION_FAILED",
                    "INVALID", str(exc)[:400],
                )
                session.add(
                    DLQEvent(
                        event_id=event_id, trace_id=trace_id, producer=producer,
                        schema_version=event.get("schema_version", "1"),
                        raw_payload=payload, failure_type="SCHEMA_VALIDATION_FAILED",
                        failure_reason=str(exc)[:1000],
                    )
                )
                await record_trace(session, trace_id, "dlq", "QUARANTINED", "DLQ")
                await session.flush()
                # emit outside the try so a downstream failure can't rollback DLQ
                await self.bus.publish(
                    topics.SHIPMENT_DLQ,
                    make_envelope({"event_id": event_id, "reason": "schema"},
                                  producer="pipeline", trace_id=trace_id),
                )
                return

            # ---- normalize -------------------------------------------------
            canonical_status = normalize_status(model.status.value)
            canonical_reason = normalize_ndr_reason(model.ndr_reason)
            await record_trace(session, trace_id, "normalizer", "NORMALIZED", "OK",
                               f"{model.status.value}->{canonical_status}")

            # idempotent normalized persist (unique event_id)
            dup = await session.scalar(
                select(NormalizedEvent).where(NormalizedEvent.event_id == event_id)
            )
            if dup is None:
                session.add(
                    NormalizedEvent(
                        event_id=event_id, trace_id=trace_id, shipment_id=model.shipment_id,
                        order_id=model.order_id, merchant_id=model.merchant_id,
                        courier_id=model.courier_id, status=canonical_status,
                        ndr_reason=canonical_reason, delivery_attempt=model.delivery_attempt,
                        event_time=model.event_time,
                    )
                )

            # upsert shipment current-state
            shipment = await session.get(Shipment, model.shipment_id)
            if shipment is None:
                # ensure order exists (FK) - create a stub if the order event was missed
                order = await session.get(Order, model.order_id)
                if order is None:
                    session.add(
                        Order(
                            order_id=model.order_id, merchant_id=model.merchant_id,
                            customer_id=f"CUS-{model.order_id[-4:]}", order_value=0.0,
                            payment_type="COD", pincode="000000",
                            created_at=datetime.now(timezone.utc),
                        )
                    )
                    await session.flush()
                session.add(
                    Shipment(
                        shipment_id=model.shipment_id, order_id=model.order_id,
                        merchant_id=model.merchant_id, courier_id=model.courier_id,
                        current_status=canonical_status, ndr_reason=canonical_reason,
                        delivery_attempt=model.delivery_attempt,
                    )
                )
            else:
                shipment.current_status = canonical_status
                shipment.ndr_reason = canonical_reason
                shipment.delivery_attempt = model.delivery_attempt

            await session.flush()

        # emit normalized event (feature/model worker consumes it)
        await self.bus.publish(
            topics.SHIPMENT_NORMALIZED,
            make_envelope(
                {
                    "shipment_id": model.shipment_id, "order_id": model.order_id,
                    "status": canonical_status, "ndr_reason": canonical_reason,
                    "source_event_id": event_id,
                },
                producer="pipeline", trace_id=trace_id,
            ),
        )

    def register(self) -> None:
        self.bus.subscribe(topics.SHIPMENT_RAW, self.handle_raw, group="pipeline")
