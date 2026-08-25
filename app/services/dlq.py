"""DLQ replay (spec section 39).

Replays unresolved DLQ records through the CURRENT parser. Bad events are never
deleted - a successful replay marks the record resolved and republishes the
downstream normalized event; a still-failing record stays quarantined with an
incremented retry_count. Idempotency is preserved: a normalized event is only
written if one does not already exist for that event_id.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.normalizer import normalize_ndr_reason, normalize_status
from app.services.parsers import ParseError, parse
from app.services.tracing import record_trace
from app.state import STATE
from shared.database.models import DLQEvent, NormalizedEvent, Order, Shipment
from shared.database.session import session_scope
from shared.events import topics
from shared.events.bus import EventBus
from shared.events.envelope import make_envelope
from shared.logging import get_logger

log = get_logger("dlq.replay")


async def replay_dlq(bus: EventBus, limit: int = 5000) -> dict:
    replayed, still_failing = 0, 0
    to_emit: list[dict] = []

    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(DLQEvent).where(DLQEvent.resolved.is_(False)).limit(limit)
            )
        ).all()

        for row in rows:
            try:
                model = parse(row.raw_payload, STATE.parser_version)
            except ParseError:
                row.retry_count += 1
                still_failing += 1
                continue

            canonical_status = normalize_status(model.status.value)
            canonical_reason = normalize_ndr_reason(model.ndr_reason)

            dup = await session.scalar(
                select(NormalizedEvent).where(NormalizedEvent.event_id == row.event_id)
            )
            if dup is None:
                session.add(
                    NormalizedEvent(
                        event_id=row.event_id, trace_id=row.trace_id,
                        shipment_id=model.shipment_id, order_id=model.order_id,
                        merchant_id=model.merchant_id, courier_id=model.courier_id,
                        status=canonical_status, ndr_reason=canonical_reason,
                        delivery_attempt=model.delivery_attempt, event_time=model.event_time,
                    )
                )
                shipment = await session.get(Shipment, model.shipment_id)
                if shipment is None:
                    if await session.get(Order, model.order_id) is None:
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

            row.resolved = True
            row.resolved_at = datetime.now(timezone.utc)
            row.retry_count += 1
            replayed += 1
            await record_trace(session, row.trace_id, "dlq-replay", "REPLAYED", "OK")
            to_emit.append(
                {
                    "shipment_id": model.shipment_id, "order_id": model.order_id,
                    "status": canonical_status, "ndr_reason": canonical_reason,
                    "source_event_id": row.event_id, "trace_id": row.trace_id,
                }
            )

    # emit downstream after commit
    for item in to_emit:
        await bus.publish(
            topics.SHIPMENT_NORMALIZED,
            make_envelope(
                {k: v for k, v in item.items() if k != "trace_id"},
                producer="dlq-replay", trace_id=item["trace_id"],
            ),
        )

    log.info("dlq replay complete", extra={"replayed": replayed, "still_failing": still_failing})
    return {"replayed": replayed, "still_failing": still_failing}
