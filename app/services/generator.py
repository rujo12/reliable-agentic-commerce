"""Synthetic commerce world - order + shipment event generator (spec 9-11, 15).

Produces a realistic stream of synthetic orders and shipment events at a
configurable rate. Couriers / merchants / pincodes carry different baked-in RTO
propensities so downstream RTO-rate features actually vary. When schema drift is
injected, NDR events start sending ``ndr_reason`` as an OBJECT instead of a
string - the HTTP path stays healthy while the data contract breaks.

All identities are SYNTHETIC.
"""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timezone

from app.state import STATE
from shared.database.models import Order
from shared.database.session import session_scope
from shared.events import topics
from shared.events.bus import EventBus
from shared.events.envelope import make_envelope, new_event_id
from shared.logging import get_logger
from shared import metrics

log = get_logger("generator")

# Couriers with distinct behaviour (probability of NDR / RTO)
COURIERS = {
    "COURIER_A": {"ndr": 0.30, "rto": 0.18},
    "COURIER_B": {"ndr": 0.22, "rto": 0.12},
    "COURIER_C": {"ndr": 0.40, "rto": 0.28},
}
MERCHANTS = [f"MER-{i:02d}" for i in range(1, 13)]
PINCODES = ["201301", "110001", "400001", "560001", "600001", "700001", "500001", "380001"]
NDR_REASONS = ["CUSTOMER_UNREACHABLE", "ADDRESS_INCORRECT", "CUSTOMER_REFUSED",
               "PAYMENT_ISSUE", "REATTEMPT_REQUESTED"]
# variant spellings so the normalizer has something to canonicalise
NDR_VARIANTS = {
    "CUSTOMER_UNREACHABLE": ["CUSTOMER_UNREACHABLE", "CUST_NOT_REACHABLE", "Customer Unreachable"],
    "ADDRESS_INCORRECT": ["ADDRESS_INCORRECT", "WRONG_ADDRESS"],
    "CUSTOMER_REFUSED": ["CUSTOMER_REFUSED", "REFUSED"],
    "PAYMENT_ISSUE": ["PAYMENT_ISSUE", "COD_NOT_READY"],
    "REATTEMPT_REQUESTED": ["REATTEMPT_REQUESTED", "REATTEMPT"],
}
DRIFT_CODES = {"CUSTOMER_UNREACHABLE": "CU", "ADDRESS_INCORRECT": "AI",
               "CUSTOMER_REFUSED": "CR", "PAYMENT_ISSUE": "PI", "REATTEMPT_REQUESTED": "RR"}


class GeneratorWorker:
    def __init__(self, bus: EventBus, rng_seed: int | None = None):
        self.bus = bus
        self._rng = random.Random(rng_seed)
        self._counter = 0
        self._task: asyncio.Task | None = None

    async def _emit_one(self) -> None:
        self._counter += 1
        n = self._counter
        courier_id = self._rng.choice(list(COURIERS))
        cprof = COURIERS[courier_id]
        merchant_id = self._rng.choice(MERCHANTS)
        pincode = self._rng.choice(PINCODES)
        customer_id = f"CUS-{self._rng.randint(1, 300):03d}"
        order_id = f"ORD-{100000 + n}"
        shipment_id = f"SHP-{200000 + n}"
        payment_type = "COD" if self._rng.random() < 0.62 else "PREPAID"
        order_value = round(self._rng.lognormvariate(7.1, 0.6), 0)
        order_value = float(min(max(order_value, 199), 40000))

        # persist the synthetic order
        async with session_scope() as session:
            if await session.get(Order, order_id) is None:
                session.add(Order(
                    order_id=order_id, merchant_id=merchant_id, customer_id=customer_id,
                    order_value=order_value, payment_type=payment_type, pincode=pincode,
                    created_at=datetime.now(timezone.utc),
                ))

        # decide outcome
        roll = self._rng.random()
        force_ndr = STATE.__dict__.get("_force_ndr", False)
        if force_ndr or roll < STATE.__dict__.get("_ndr_fraction", 0.35):
            status = "NDR"
        elif roll < 0.55:
            status = "DELIVERED"
        elif roll < 0.7 and self._rng.random() < cprof["rto"]:
            status = "RTO"
        else:
            status = self._rng.choice(["IN_TRANSIT", "OUT_FOR_DELIVERY", "SHIPPED"])

        payload = {
            "event_id": new_event_id(),
            "trace_id": None,  # filled by envelope
            "shipment_id": shipment_id,
            "order_id": order_id,
            "merchant_id": merchant_id,
            "courier_id": courier_id,
            "status": status,
            "delivery_attempt": self._rng.choice([1, 1, 2, 3]),
            "event_time": datetime.now(timezone.utc).isoformat(),
            "schema_version": "2" if (STATE.drift_injected and status == "NDR") else "1",
        }

        if status == "NDR":
            canonical = self._rng.choice(NDR_REASONS)
            if STATE.drift_injected:
                # SCHEMA DRIFT: object instead of string (spec section 15)
                payload["ndr_reason"] = {
                    "code": DRIFT_CODES[canonical],
                    "text": canonical.replace("_", " ").title(),
                }
            else:
                payload["ndr_reason"] = self._rng.choice(NDR_VARIANTS[canonical])
        else:
            payload["ndr_reason"] = None

        envelope = make_envelope(payload, producer=courier_id, schema_version=payload["schema_version"])
        # keep the event's own event_id/trace on the envelope for idempotency + tracing
        envelope["event_id"] = payload["event_id"]
        payload["trace_id"] = envelope["trace_id"]
        STATE.record_ingest()
        metrics.events_per_second.set(STATE.current_eps())
        await self.bus.publish(topics.SHIPMENT_RAW, envelope)

    async def _loop(self) -> None:
        while True:
            if STATE.generator_running:
                try:
                    await self._emit_one()
                except Exception:  # noqa: BLE001
                    log.exception("generator emit failed")
                eps = max(0.5, STATE.events_per_second)
                await asyncio.sleep(1.0 / eps)
            else:
                await asyncio.sleep(0.2)

    def start_task(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="generator")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def emit_batch(self, n: int, force_ndr: bool = False) -> list[str]:
        """Synchronously emit N events (used by demo 'run normal NDR')."""
        STATE.__dict__["_force_ndr"] = force_ndr
        ids = []
        for _ in range(n):
            before = self._counter
            await self._emit_one()
            ids.append(f"SHP-{200000 + self._counter}")
        STATE.__dict__["_force_ndr"] = False
        return ids
