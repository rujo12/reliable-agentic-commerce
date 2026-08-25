"""Distributed-trace recording (spec sections 34 & 35).

A single ``trace_id`` is propagated through the whole pipeline and each
meaningful hop is persisted as a ``trace_events`` row so the Trace UI can render
an end-to-end timeline for any request.
"""
from __future__ import annotations

import itertools
from collections import defaultdict

from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models import TraceEvent

_seq_counters: dict[str, "itertools.count"] = defaultdict(lambda: itertools.count(1))


def next_seq(trace_id: str) -> int:
    return next(_seq_counters[trace_id])


async def record_trace(
    session: AsyncSession,
    trace_id: str,
    component: str,
    step: str,
    status: str,
    detail: str = "",
) -> None:
    session.add(
        TraceEvent(
            trace_id=trace_id,
            seq=next_seq(trace_id),
            component=component,
            step=step,
            status=status,
            detail=detail,
        )
    )
