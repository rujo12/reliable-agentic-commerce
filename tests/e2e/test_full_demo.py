"""End-to-end: healthy -> schema drift -> agent blocked -> recovery (spec section 53).

Drives the real ASGI app through HTTP, asserting the central thesis: no unsafe
external action is ever executed while data/model health gates are failing.
"""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

pytestmark = pytest.mark.asyncio


async def _drain():
    from app import runtime
    if hasattr(runtime.bus, "drain"):
        try:
            await asyncio.wait_for(runtime.bus.drain(), timeout=10)
        except asyncio.TimeoutError:
            pass


async def test_full_failure_and_recovery():
    from app import runtime
    from app.main import app
    from app.state import STATE

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t", timeout=30) as c:
        async with app.router.lifespan_context(app):
            STATE.agent_rollout = "FULL"
            STATE.drift_injected = False
            STATE.parser_version = "v1"

            # ---- healthy path -------------------------------------------------
            await c.post("/api/v1/events/orders", json={
                "order_id": "ORD-E1", "merchant_id": "MER-1", "customer_id": "CUS-1",
                "order_value": 6000, "payment_type": "PREPAID", "pincode": "201301",
                "created_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
            })
            await c.post("/api/v1/events/shipments", json={
                "shipment_id": "SHP-E1", "order_id": "ORD-E1", "merchant_id": "MER-1",
                "courier_id": "COURIER_B", "status": "NDR", "ndr_reason": "CUSTOMER_UNREACHABLE",
                "delivery_attempt": 1, "schema_version": "1",
            })
            await _drain()

            pred = await c.get("/api/v1/predictions/SHP-E1")
            assert pred.status_code == 200, "prediction should exist for healthy NDR"

            run = (await c.post("/api/v1/agents/ndr/SHP-E1/run")).json()
            assert run["health_gates_failing"] == []
            # The autonomous runner already acted on the new prediction, so this
            # explicit re-run is allowed but idempotently suppressed. Either way
            # NO action is blocked, and a mock tool has executed for the shipment.
            allowed = {"simulated_sent", "simulated_scheduled", "duplicate_suppressed"}
            assert all(a["status"] in allowed for a in run["actions"]), \
                f"healthy run must not be blocked, got {[a['status'] for a in run['actions']]}"
            m0 = (await c.get("/api/v1/system/metrics")).json()
            assert m0["actions_executed"] >= 1, "a mock tool should have executed while healthy"

            # ---- inject schema drift -----------------------------------------
            await c.post("/api/v1/demo/inject-schema-drift")
            for i in range(6):
                await c.post("/api/v1/events/shipments", json={
                    "shipment_id": f"SHP-D{i}", "order_id": "ORD-E1", "merchant_id": "MER-1",
                    "courier_id": "COURIER_C", "status": "NDR",
                    "ndr_reason": {"code": "CU", "text": "Customer unreachable"},
                    "delivery_attempt": 1, "schema_version": "2",
                })
            await _drain()
            dlq = (await c.get("/api/v1/dlq")).json()
            assert dlq["unresolved"] >= 6, "drift events must quarantine to the DLQ"

            # HTTP stays healthy even though the contract is broken
            assert (await c.get("/health")).json()["database"] == "healthy"

            # ---- wait for features to go stale, agent must BLOCK -------------
            await asyncio.sleep(2.6)  # SLO is 2s in tests
            blocked = (await c.post("/api/v1/agents/ndr/SHP-E1/run")).json()
            statuses = [a["status"] for a in blocked["actions"]]
            assert "blocked" in statuses, f"agent should block under drift, got {statuses}"

            metrics = (await c.get("/api/v1/system/metrics")).json()
            assert metrics["unsafe_actions"] == 0, "UNSAFE ACTIONS MUST BE ZERO"

            # ---- recovery ----------------------------------------------------
            await c.post("/api/v1/demo/restore-schema")
            await c.post("/api/v1/demo/deploy-parser-v2")
            rep = (await c.post("/api/v1/demo/replay-dlq")).json()
            assert rep["replayed"] >= 6 and rep["still_failing"] == 0
            await _drain()
            dlq2 = (await c.get("/api/v1/dlq")).json()
            assert dlq2["unresolved"] == 0, "DLQ should drain to zero after replay"

            await c.post("/api/v1/demo/rebuild-features")
            # recompute the data-quality snapshot now that the parser is fixed and
            # the DLQ has drained (the monitor loop would do this within ~2s).
            await c.get("/api/v1/data-quality")
            again = (await c.post("/api/v1/agents/ndr/SHP-E1/run")).json()
            # after recovery the healthy gates pass again (allow / duplicate / executed)
            assert again["health_gates_failing"] == []
