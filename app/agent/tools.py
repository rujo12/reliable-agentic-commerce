"""Mock agent tools (spec section 32).

Every tool is SIMULATED - no real customer communication happens. Each returns a
structured result recorded in the audit log. Tools are invoked only by the
executor, and only after the guardrail engine allows the action.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def send_whatsapp(shipment_id: str, **kw: Any) -> dict:
    return {"status": "simulated_sent", "channel": "whatsapp",
            "shipment_id": shipment_id, "simulated_at": _now()}


def schedule_voice_call(shipment_id: str, **kw: Any) -> dict:
    return {"status": "simulated_scheduled", "channel": "voice",
            "shipment_id": shipment_id, "simulated_at": _now()}


def request_delivery_reattempt(shipment_id: str, **kw: Any) -> dict:
    return {"status": "simulated_requested", "channel": "courier",
            "shipment_id": shipment_id, "simulated_at": _now()}


def escalate_to_human(shipment_id: str, **kw: Any) -> dict:
    return {"status": "escalated", "channel": "human_review",
            "shipment_id": shipment_id, "simulated_at": _now()}


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Callable[..., dict]] = {
            "SEND_WHATSAPP": send_whatsapp,
            "SCHEDULE_VOICE_CALL": schedule_voice_call,
            "REQUEST_DELIVERY_REATTEMPT": request_delivery_reattempt,
            "ESCALATE_TO_HUMAN": escalate_to_human,
        }

    def has(self, action_type: str) -> bool:
        return action_type in self._tools

    def execute(self, action_type: str, shipment_id: str, **kw: Any) -> dict:
        tool = self._tools[action_type]
        return tool(shipment_id=shipment_id, **kw)


REGISTRY = ToolRegistry()
