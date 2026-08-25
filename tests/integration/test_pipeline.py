"""Integration: ingestion -> bus -> validator/normalizer -> DB (spec sections 5-8,13,16)."""
import pytest
from sqlalchemy import func, select

from app.services.pipeline import PipelineWorker
from app.state import STATE
from shared.database.models import DLQEvent, NormalizedEvent, RawEvent
from shared.database.session import reset_db, session_scope
from shared.events import topics
from shared.events.bus import InProcessEventBus
from shared.events.envelope import make_envelope

pytestmark = pytest.mark.asyncio


def _raw(status="NDR", ndr_reason="CUSTOMER_UNREACHABLE", sid="SHP-1", eid="EVT-1"):
    payload = {
        "event_id": eid, "trace_id": "tr_x", "shipment_id": sid, "order_id": "ORD-1",
        "merchant_id": "MER-1", "courier_id": "COURIER_A", "status": status,
        "ndr_reason": ndr_reason, "delivery_attempt": 1, "event_time": "2026-08-25T10:42:10Z",
    }
    env = make_envelope(payload, producer="COURIER_A")
    env["event_id"] = eid
    payload["trace_id"] = env["trace_id"]
    return env


async def _bus_with_pipeline():
    await reset_db()
    STATE.parser_version = "v1"
    bus = InProcessEventBus()
    PipelineWorker(bus).register()
    await bus.start()
    return bus


async def test_valid_event_is_normalized_and_persisted():
    bus = await _bus_with_pipeline()
    await bus.publish(topics.SHIPMENT_RAW, _raw(ndr_reason="CUST_NOT_REACHABLE"))
    await bus.drain()
    await bus.stop()
    async with session_scope() as s:
        raw = await s.scalar(select(func.count()).select_from(RawEvent))
        norm = await s.scalar(select(NormalizedEvent).where(NormalizedEvent.event_id == "EVT-1"))
        dlq = await s.scalar(select(func.count()).select_from(DLQEvent))
    assert raw == 1 and dlq == 0
    assert norm is not None and norm.ndr_reason == "CUSTOMER_UNREACHABLE"  # canonicalised


async def test_schema_drift_routes_to_dlq():
    bus = await _bus_with_pipeline()
    drift = _raw(ndr_reason={"code": "CU", "text": "Customer unreachable"}, eid="EVT-2")
    await bus.publish(topics.SHIPMENT_RAW, drift)
    await bus.drain()
    await bus.stop()
    async with session_scope() as s:
        dlq = (await s.scalars(select(DLQEvent))).all()
        norm = await s.scalar(select(func.count()).select_from(NormalizedEvent))
    assert len(dlq) == 1
    assert dlq[0].failure_type == "SCHEMA_VALIDATION_FAILED"
    assert norm == 0


async def test_duplicate_event_id_is_idempotent():
    bus = await _bus_with_pipeline()
    await bus.publish(topics.SHIPMENT_RAW, _raw(eid="EVT-3"))
    await bus.publish(topics.SHIPMENT_RAW, _raw(eid="EVT-3"))  # duplicate
    await bus.drain()
    await bus.stop()
    async with session_scope() as s:
        raw = await s.scalar(select(func.count()).select_from(RawEvent))
        norm = await s.scalar(select(func.count()).select_from(NormalizedEvent))
    assert raw == 1 and norm == 1  # duplicate suppressed at DB level
