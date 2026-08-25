"""Background workers: autonomous agent runner + periodic monitor.

  * AgentAutoRunner - subscribes to ``prediction.completed`` and runs the NDR
    recovery agent autonomously for each new prediction. This is what makes the
    system "agentic": it keeps acting on its own, and it is these autonomous
    runs that get BLOCKED once drift makes the data unhealthy.

  * monitor_loop - recomputes data quality, evaluates incidents and refreshes
    live gauges on a fixed cadence, and performs demo auto-reset of the drift
    toggle so a public demo cannot be left permanently broken (spec section 61).
"""
from __future__ import annotations

import asyncio
import time

from app.agent.executor import AgentExecutor
from app.services.incidents import evaluate_incidents
from app.services.quality import compute_and_store
from app.state import STATE
from shared.config import settings
from shared.database.session import session_scope
from shared.events import topics
from shared.events.bus import EventBus
from shared.logging import get_logger

log = get_logger("background")


class AgentAutoRunner:
    def __init__(self, bus: EventBus):
        self.bus = bus
        self.executor = AgentExecutor()

    async def handle_prediction(self, event: dict) -> None:
        shipment_id = event["payload"]["shipment_id"]
        try:
            await self.executor.run(shipment_id)
        except Exception:  # noqa: BLE001
            log.exception("auto agent run failed", extra={"shipment_id": shipment_id})

    def register(self) -> None:
        self.bus.subscribe(topics.PREDICTION_COMPLETED, self.handle_prediction, group="agent-auto")


async def monitor_loop(interval: float = 2.0) -> None:
    drift_started_at: float | None = None
    while True:
        try:
            # track how long drift has been active for auto-reset
            if STATE.drift_injected and drift_started_at is None:
                drift_started_at = time.time()
            if not STATE.drift_injected:
                drift_started_at = None

            async with session_scope() as session:
                await compute_and_store(session)
                await evaluate_incidents(session)

            # demo auto-reset: don't let a public demo stay broken forever
            if drift_started_at and (time.time() - drift_started_at) > settings.demo_auto_reset_seconds:
                log.info("demo auto-reset: restoring schema + parser")
                STATE.drift_injected = False
                STATE.parser_version = "v2"
                drift_started_at = None
        except Exception:  # noqa: BLE001
            log.exception("monitor loop error")
        await asyncio.sleep(interval)
