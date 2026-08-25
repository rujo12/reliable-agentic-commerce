"""Single-process orchestration.

Instantiates the event bus and registers every worker as a subscriber inside one
process (the ``production`` profile). In the Docker ``local`` profile each worker
runs in its own container against Redpanda, but the registration code and
handlers are identical - only the bus implementation differs.
"""
from __future__ import annotations

import asyncio

from app.agent.executor import AgentExecutor
from app.services.background import AgentAutoRunner, monitor_loop
from app.services.features import FeatureModelWorker
from app.services.generator import GeneratorWorker
from app.services.pipeline import PipelineWorker
from app.services.predictor import PREDICTOR
from app.state import STATE
from shared.config import settings
from shared.database.session import init_db
from shared.events.bus import build_event_bus
from shared.logging import get_logger

log = get_logger("runtime")

bus = build_event_bus(settings.event_bus, settings.kafka_bootstrap_servers)
pipeline = PipelineWorker(bus)
feature_model = FeatureModelWorker(bus)
auto_runner = AgentAutoRunner(bus)
generator = GeneratorWorker(bus, rng_seed=None)
executor = AgentExecutor()

_tasks: list[asyncio.Task] = []


async def startup(seed: bool = True) -> None:
    await init_db()
    PREDICTOR.load()
    STATE.events_per_second = settings.generator_events_per_second
    STATE.__dict__["_ndr_fraction"] = settings.generator_ndr_fraction

    pipeline.register()
    feature_model.register()
    auto_runner.register()

    await bus.start()
    generator.start_task()
    _tasks.append(asyncio.create_task(monitor_loop(), name="monitor"))

    # Only bootstrap-seed for the in-process bus. With Kafka the generator
    # produces a live stream that consumers (offset=earliest) pick up.
    if seed and settings.event_bus == "inprocess":
        await _bootstrap_data()

    if settings.generator_autostart:
        STATE.generator_running = True
    log.info("runtime started", extra={"profile": settings.app_env, "bus": settings.event_bus})


async def _bootstrap_data(n: int = 140) -> None:
    """Seed enough synthetic state that the dashboard is populated on first load."""
    await generator.emit_batch(n, force_ndr=False)
    # let the in-process handlers drain the seed burst
    if hasattr(bus, "drain"):
        try:
            await asyncio.wait_for(bus.drain(), timeout=15)
        except asyncio.TimeoutError:
            pass
    log.info("bootstrap seed complete", extra={"events": n})


async def shutdown() -> None:
    STATE.generator_running = False
    for t in _tasks:
        t.cancel()
    await generator.stop()
    await bus.stop()
    log.info("runtime stopped")
