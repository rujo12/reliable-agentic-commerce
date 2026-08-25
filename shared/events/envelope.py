"""Event envelope helpers.

Every event that flows through the bus carries a standard envelope (spec
section 12): event_id, trace_id, timestamp, producer, schema_version plus a
free-form payload. The envelope is a plain dict so it serialises cleanly to
JSON for Kafka and is trivially inspectable in the in-process bus.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any


def new_event_id(prefix: str = "EVT") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def new_trace_id() -> str:
    return f"tr_{uuid.uuid4().hex[:12]}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_envelope(
    payload: dict[str, Any],
    producer: str,
    schema_version: str = "1",
    event_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    return {
        "event_id": event_id or new_event_id(),
        "trace_id": trace_id or new_trace_id(),
        "timestamp": now_iso(),
        "producer": producer,
        "schema_version": schema_version,
        "payload": payload,
    }
