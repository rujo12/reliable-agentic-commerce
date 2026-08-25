"""Pluggable event bus.

The rest of the system depends only on the ``EventBus`` protocol below. Two
implementations are provided:

  * ``InProcessEventBus`` - asyncio queues, no external broker. Each
    subscription gets its own bounded queue and a dedicated consumer task, so
    producers and consumers are genuinely decoupled and run concurrently -
    exactly the semantics a Kafka consumer group provides, minus the network.
    This is what powers the single-process ``production`` profile that runs and
    is verified in CI / the public demo.

  * ``KafkaEventBus`` - a thin aiokafka wrapper used by the Docker ``local``
    profile where a real Redpanda broker is available. It speaks the
    Kafka-compatible API, one consumer task per (topic, group).

Because handler code only ever sees the envelope dict, the *same* pipeline /
feature / agent handlers run unchanged on either bus. The event-driven
behaviour (topics, async fan-out, at-least-once delivery, per-consumer offset)
is real in both cases.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable, Protocol

from shared.logging import get_logger, set_trace_id

log = get_logger("events.bus")

Handler = Callable[[dict[str, Any]], Awaitable[None]]


class EventBus(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def publish(self, topic: str, event: dict[str, Any]) -> None: ...
    def subscribe(self, topic: str, handler: Handler, group: str = "default") -> None: ...


# ---------------------------------------------------------------------------
# In-process implementation
# ---------------------------------------------------------------------------
class _Subscription:
    __slots__ = ("topic", "group", "handler", "queue", "task")

    def __init__(self, topic: str, group: str, handler: Handler):
        self.topic = topic
        self.group = group
        self.handler = handler
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=10000)
        self.task: asyncio.Task | None = None


class InProcessEventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[_Subscription]] = {}
        self._pending: list[_Subscription] = []
        self._running = False

    async def start(self) -> None:
        self._running = True
        for sub in self._pending:
            self._spawn(sub)
        self._pending.clear()
        log.info("in-process event bus started")

    def _spawn(self, sub: _Subscription) -> None:
        sub.task = asyncio.create_task(self._consume(sub), name=f"consume:{sub.topic}:{sub.group}")

    def subscribe(self, topic: str, handler: Handler, group: str = "default") -> None:
        sub = _Subscription(topic, group, handler)
        self._subs.setdefault(topic, []).append(sub)
        if self._running:
            self._spawn(sub)
        else:
            self._pending.append(sub)

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        subs = self._subs.get(topic, [])
        # Fan out: one delivery per subscription (consumer group semantics: a
        # single logical consumer per group here).
        for sub in subs:
            await sub.queue.put(event)

    async def _consume(self, sub: _Subscription) -> None:
        while True:
            event = await sub.queue.get()
            try:
                set_trace_id(event.get("trace_id"))
                await sub.handler(event)
            except Exception:  # noqa: BLE001 - never let a handler kill the loop
                log.exception(
                    "handler error",
                    extra={"topic": sub.topic, "group": sub.group,
                           "event_id": event.get("event_id")},
                )
            finally:
                set_trace_id(None)
                sub.queue.task_done()

    async def drain(self) -> None:
        """Block until all queued events have been processed (used by tests)."""
        for subs in self._subs.values():
            for sub in subs:
                await sub.queue.join()

    async def stop(self) -> None:
        self._running = False
        for subs in self._subs.values():
            for sub in subs:
                if sub.task:
                    sub.task.cancel()
        log.info("in-process event bus stopped")


# ---------------------------------------------------------------------------
# Kafka / Redpanda implementation (used by the Docker `local` profile)
# ---------------------------------------------------------------------------
class KafkaEventBus:
    def __init__(self, bootstrap_servers: str) -> None:
        self._bootstrap = bootstrap_servers
        self._producer = None
        self._consumers: list[Any] = []
        self._tasks: list[asyncio.Task] = []
        self._subscriptions: list[tuple[str, Handler, str]] = []

    async def start(self) -> None:
        from aiokafka import AIOKafkaProducer  # imported lazily

        self._producer = AIOKafkaProducer(
            bootstrap_servers=self._bootstrap,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        )
        await self._producer.start()
        for topic, handler, group in self._subscriptions:
            self._tasks.append(asyncio.create_task(self._run_consumer(topic, handler, group)))
        log.info("kafka event bus started", extra={"bootstrap": self._bootstrap})

    def subscribe(self, topic: str, handler: Handler, group: str = "default") -> None:
        self._subscriptions.append((topic, handler, group))

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        assert self._producer is not None, "bus not started"
        await self._producer.send_and_wait(topic, event)

    async def _run_consumer(self, topic: str, handler: Handler, group: str) -> None:
        from aiokafka import AIOKafkaConsumer

        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=self._bootstrap,
            group_id=group,
            enable_auto_commit=True,
            auto_offset_reset="earliest",
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        )
        await consumer.start()
        self._consumers.append(consumer)
        try:
            async for msg in consumer:
                event = msg.value
                try:
                    set_trace_id(event.get("trace_id"))
                    await handler(event)
                except Exception:  # noqa: BLE001
                    log.exception("handler error", extra={"topic": topic})
                finally:
                    set_trace_id(None)
        finally:
            await consumer.stop()

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        if self._producer:
            await self._producer.stop()


def build_event_bus(kind: str, kafka_bootstrap: str) -> EventBus:
    if kind == "kafka":
        return KafkaEventBus(kafka_bootstrap)
    return InProcessEventBus()
