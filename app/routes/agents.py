"""Event ingestion + agent endpoints (spec section 49)."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc, select

from app import runtime
from app.services.tracing import record_trace
from shared.database.models import AgentAction, AgentRun, Order
from shared.database.session import session_scope
from shared.events import topics
from shared.events.envelope import make_envelope
from shared.schemas.contracts import OrderIn

router = APIRouter(prefix="/api/v1", tags=["agents"])


class ShipmentEventIn(BaseModel):
    shipment_id: str
    order_id: str
    merchant_id: str
    courier_id: str
    status: str
    ndr_reason: object | None = None
    delivery_attempt: int = 1
    event_time: str | None = None
    schema_version: str = "1"


@router.post("/events/orders")
async def ingest_order(order: OrderIn):
    async with session_scope() as session:
        if await session.get(Order, order.order_id) is None:
            session.add(Order(
                order_id=order.order_id, merchant_id=order.merchant_id,
                customer_id=order.customer_id, order_value=order.order_value,
                payment_type=order.payment_type, pincode=order.pincode,
                created_at=datetime.fromisoformat(order.created_at.replace("Z", "+00:00")),
            ))
    return {"status": "accepted", "order_id": order.order_id}


@router.post("/events/shipments")
async def ingest_shipment(evt: ShipmentEventIn):
    """HTTP ingestion stays healthy even when the payload violates the contract:
    the event is accepted and published; validation happens downstream."""
    payload = evt.model_dump()
    if not payload.get("event_time"):
        payload["event_time"] = datetime.now(timezone.utc).isoformat()
    envelope = make_envelope(payload, producer=evt.courier_id, schema_version=evt.schema_version)
    payload["trace_id"] = envelope["trace_id"]
    envelope["payload"]["event_id"] = envelope["event_id"]
    await runtime.bus.publish(topics.SHIPMENT_RAW, envelope)
    return {"status": "accepted", "event_id": envelope["event_id"], "trace_id": envelope["trace_id"]}


@router.post("/agents/ndr/{shipment_id}/run")
async def run_agent(shipment_id: str):
    result = await runtime.executor.run(shipment_id)
    if result.get("error"):
        raise HTTPException(404, result["error"])
    return result


@router.get("/agents/runs")
async def list_runs(limit: int = 25):
    async with session_scope() as session:
        rows = (await session.scalars(
            select(AgentRun).order_by(desc(AgentRun.created_at)).limit(limit)
        )).all()
        out = []
        for r in rows:
            actions = (await session.scalars(
                select(AgentAction).where(AgentAction.agent_run_id == r.agent_run_id)
            )).all()
            out.append(_run_dict(r, actions))
    return {"runs": out}


@router.get("/agents/runs/{run_id}")
async def get_run(run_id: str):
    async with session_scope() as session:
        r = await session.get(AgentRun, run_id)
        if r is None:
            raise HTTPException(404, "run not found")
        actions = (await session.scalars(
            select(AgentAction).where(AgentAction.agent_run_id == run_id)
        )).all()
    return _run_dict(r, actions, full=True)


def _run_dict(r: AgentRun, actions, full: bool = False) -> dict:
    d = {
        "agent_run_id": r.agent_run_id, "trace_id": r.trace_id, "shipment_id": r.shipment_id,
        "planner": r.planner, "rollout_mode": r.rollout_mode,
        "recovery_probability": r.recovery_probability,
        "planner_decision": r.planner_decision,
        "guardrail_decision": r.guardrail_decision,
        "created_at": r.created_at.isoformat(),
        "actions": [{
            "action_type": a.action_type, "status": a.status, "executed": a.executed,
            "unsafe": a.unsafe, "result": a.result,
        } for a in actions],
    }
    if full:
        d.update({
            "features_used": r.features_used,
            "feature_generated_at": r.feature_generated_at,
            "data_quality": r.data_quality,
            "model_version": r.model_version,
            "source_event_id": r.source_event_id,
        })
    return d
