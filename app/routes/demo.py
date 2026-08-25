"""Demo control endpoints (spec sections 50 & 60).

Every control performs only SAFE synthetic operations. There is no arbitrary
code execution and no secret is exposed.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from app import runtime
from app.services import features as feature_svc
from app.services.dlq import replay_dlq
from app.state import STATE, ROLLOUT_STAGES
from shared.database.session import reset_db
from shared.logging import get_logger

router = APIRouter(prefix="/api/v1/demo", tags=["demo"])
log = get_logger("demo")


async def _drain():
    if hasattr(runtime.bus, "drain"):
        try:
            await asyncio.wait_for(runtime.bus.drain(), timeout=10)
        except asyncio.TimeoutError:
            pass


@router.post("/start")
async def start():
    STATE.generator_running = True
    return {"generator_running": True}


@router.post("/stop")
async def stop():
    STATE.generator_running = False
    return {"generator_running": False}


@router.post("/reset")
async def reset():
    STATE.generator_running = False
    await reset_db()
    STATE.reset()
    await runtime._bootstrap_data()
    STATE.generator_running = True
    return {"status": "reset_complete"}


@router.post("/inject-schema-drift")
async def inject_schema_drift():
    STATE.drift_injected = True
    return {"drift_injected": True,
            "note": "NDR events now send ndr_reason as an object. HTTP stays healthy; the contract breaks."}


@router.post("/restore-schema")
async def restore_schema():
    STATE.drift_injected = False
    return {"drift_injected": False}


@router.post("/deploy-parser-v2")
async def deploy_parser_v2():
    STATE.parser_version = "v2"
    STATE.clear_validation_window()  # the fix parses drifted events; measure fresh
    return {"parser_version": "v2",
            "note": "Simulated deploy of a compatible parser. No production code is deployed by this click."}


@router.post("/replay-dlq")
async def replay():
    result = await replay_dlq(runtime.bus)
    await _drain()
    return result


@router.post("/rebuild-features")
async def rebuild_features():
    count = await feature_svc.rebuild_all()
    return {"rebuilt": count}


@router.post("/agent-rollout/{mode}")
async def agent_rollout(mode: str):
    mode = mode.upper()
    if mode not in ROLLOUT_STAGES:
        raise HTTPException(400, f"invalid mode; choose one of {ROLLOUT_STAGES}")
    STATE.agent_rollout = mode
    return {"agent_rollout": mode, "executes_tools": STATE.rollout_executes_tools()}


@router.post("/run-normal-ndr")
async def run_normal_ndr():
    """Emit one healthy NDR, let it flow through, and return the agent run.

    The autonomous runner acts on the new prediction as it flows through the bus;
    we return that run (falling back to an explicit run) so the caller sees the
    executed mock actions rather than a duplicate-suppressed re-run."""
    from sqlalchemy import desc, select
    from shared.database.models import AgentAction, AgentRun
    from shared.database.session import session_scope

    ids = await runtime.generator.emit_batch(1, force_ndr=True)
    shipment_id = ids[-1]
    await _drain()

    async with session_scope() as session:
        run = await session.scalar(
            select(AgentRun).where(AgentRun.shipment_id == shipment_id)
            .order_by(desc(AgentRun.created_at)).limit(1)
        )
        if run is not None:
            actions = (await session.scalars(
                select(AgentAction).where(AgentAction.agent_run_id == run.agent_run_id)
            )).all()
            result = {
                "agent_run_id": run.agent_run_id, "trace_id": run.trace_id,
                "shipment_id": shipment_id, "planner": run.planner,
                "priority": run.planner_decision.get("priority"),
                "recovery_probability": run.recovery_probability,
                "rollout_mode": run.rollout_mode,
                "actions": [{"action_type": a.action_type, "status": a.status,
                             "executed": a.executed} for a in actions],
                "guardrail": run.guardrail_decision.get("actions", []),
            }
            return {"shipment_id": shipment_id, "agent_result": result}

    result = await runtime.executor.run(shipment_id)
    return {"shipment_id": shipment_id, "agent_result": result}
