"""Process-global runtime state (demo toggles + rolling counters).

For the single-process profile this holds the live control state a reviewer
manipulates from the dashboard: whether the generator is running, whether
schema drift is being injected, which parser version is active, and the agent
rollout stage. It also keeps a short rolling window of validation outcomes so
the schema-failure-rate is computed from *actual* runtime data (spec sections
38 & 51), never hard-coded.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Tuple

ROLLOUT_STAGES = ["BLOCKED", "SHADOW", "10_PERCENT", "50_PERCENT", "FULL"]


@dataclass
class RuntimeState:
    generator_running: bool = False
    drift_injected: bool = False
    parser_version: str = "v1"  # "v1" | "v2"
    agent_rollout: str = "FULL"
    events_per_second: float = 8.0
    started_at: float = field(default_factory=time.time)
    last_reset_at: float = field(default_factory=time.time)

    # rolling validation window: (timestamp, ok)
    _validations: Deque[Tuple[float, bool]] = field(default_factory=lambda: deque(maxlen=500))
    # rolling ingestion timestamps for events/sec
    _ingest_ts: Deque[float] = field(default_factory=lambda: deque(maxlen=400))

    def record_validation(self, ok: bool) -> None:
        self._validations.append((time.time(), ok))

    def clear_validation_window(self) -> None:
        """Reset the rolling schema-failure window. Called when the compatible
        parser is deployed: those events now parse, so the historical failure
        rate is no longer representative of conformity."""
        self._validations.clear()

    def record_ingest(self) -> None:
        self._ingest_ts.append(time.time())

    def schema_failure_rate(self, window_seconds: float = 30.0) -> float:
        now = time.time()
        recent = [ok for ts, ok in self._validations if now - ts <= window_seconds]
        if not recent:
            return 0.0
        failures = sum(1 for ok in recent if not ok)
        return failures / len(recent)

    def current_eps(self, window_seconds: float = 5.0) -> float:
        now = time.time()
        recent = [ts for ts in self._ingest_ts if now - ts <= window_seconds]
        if len(recent) < 2:
            return 0.0
        return len(recent) / window_seconds

    def reset(self) -> None:
        self.generator_running = False
        self.drift_injected = False
        self.parser_version = "v1"
        self.agent_rollout = "FULL"
        self.started_at = time.time()
        self.last_reset_at = time.time()
        self._validations.clear()
        self._ingest_ts.clear()

    def rollout_executes_tools(self) -> bool:
        """SHADOW makes decisions but never executes tools (spec section 41)."""
        return self.agent_rollout in ("10_PERCENT", "50_PERCENT", "FULL")


STATE = RuntimeState()
