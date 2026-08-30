"""Agent executor + audit logging (spec sections 28, 33, 38).

Orchestrates one agent run:
  build context -> plan -> for each action: guardrail -> (execute | shadow |
  block) -> record action -> persist an AgentRun (the audit record) and trace
  steps. An action is UNSAFE only if it executed while health gates were
  failing; because the executor never executes a blocked action, that count is
  structurally zero and is derived from the audit data, not hard-coded.
"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.context import AgentContext, build_context
from app.agent.guardrails import ALLOW, BLOCK, REQUIRE_APPROVAL, GuardrailEngine
from app.agent.planner import ESCALATE_TO_HUMAN, get_planner
from app.agent.tools import REGISTRY
from app.services.tracing import record_trace
from app.state import STATE
from shared.database.models import AgentAction, AgentRun
from shared.database.session import session_scope
from shared.logging import get_logger
from shared import metrics

log = get_logger("agent.executor")

_TRACE_STEP = {
    "SEND_WHATSAPP": "SEND_WHATSAPP_REQUESTED",
    "SCHEDULE_VOICE_CALL": "VOICE_FOLLOWUP_REQUESTED",
    "REQUEST_DELIVERY_REATTEMPT": "REATTEMPT_REQUESTED",
    "ESCALATE_TO_HUMAN": "HUMAN_REVIEW_REQUESTED",
}
_TOOL_DONE = {
    "SEND_WHATSAPP": "SIMULATED_WHATSAPP_SENT",
    "SCHEDULE_VOICE_CALL": "SIMULATED_VOICE_SCHEDULED",
    "REQUEST_DELIVERY_REATTEMPT": "SIMULATED_REATTEMPT_REQUESTED",
    "ESCALATE_TO_HUMAN": "ESCALATED_TO_HUMAN",
}


class AgentExecutor:
    def __init__(self, planner_kind: str = "rule_based") -> None:
        self.planner = get_planner(planner_kind)
        self.guardrails = GuardrailEngine()

    async def run(self, shipment_id: str) -> dict:
        async with session_scope() as session:
            context = await build_context(session, shipment_id)
            if context is None:
                return {"error": "shipment_not_found", "shipment_id": shipment_id}

            plan = self.planner.plan(context)
            gates_failing = self.guardrails.health_gates_failing(context)
            source_event_id = (
                context.prediction.source_event_id if context.prediction else "manual"
            )
            trace_id = context.trace_id
            run_id = f"AGR-{uuid.uuid4().hex[:10]}"

            action_records = []
            guardrail_summary = []

            for action in plan.actions:
                decision = self.guardrails.evaluate(context, action)
                await record_trace(session, trace_id, "agent", _TRACE_STEP.get(action, action), "REQUESTED")

                dedupe_key = f"{shipment_id}:{source_event_id}:{action}"
                idem_key = f"{dedupe_key}:{run_id}"
                # EXECUTION idempotency (spec section 13): a tool never fires twice
                # for the same (shipment, source_event, action). The guardrail
                # decision is still evaluated and recorded on every run.
                already_executed = await session.scalar(
                    select(AgentAction).where(
                        AgentAction.dedupe_key == dedupe_key, AgentAction.executed.is_(True)
                    )
                )

                executed = False
                unsafe = False
                if decision.decision == ALLOW:
                    if already_executed is not None:
                        result = {"status": "duplicate_suppressed", "note": "action already executed"}
                        status = "duplicate_suppressed"
                        metrics.events_duplicate_total.inc()
                        await record_trace(session, trace_id, "guardrail", "ALLOW", "OK", "duplicate suppressed")
                    elif STATE.rollout_executes_tools():
                        result = REGISTRY.execute(action, shipment_id)
                        executed = True
                        status = result["status"]
                        metrics.agent_actions_executed_total.labels(action_type=action).inc()
                        await record_trace(session, trace_id, "tool", _TOOL_DONE.get(action, "SIMULATED"), "OK")
                        action_name = getattr(action, "value", action)
                        unsafe = bool(gates_failing) and action_name in {
                            "SEND_WHATSAPP",
                            "SCHEDULE_VOICE_CALL",
                            "REQUEST_DELIVERY_REATTEMPT",
                        }
                        await record_trace(session, trace_id, "guardrail", "ALLOW", "OK", decision.reason)
                    else:  # SHADOW - decide but never execute
                        result = {"status": "shadow_no_execute", "rollout": STATE.agent_rollout}
                        status = "shadow"
                        await record_trace(session, trace_id, "agent", "SHADOW_DECISION", "NO_EXECUTE")
                        await record_trace(session, trace_id, "guardrail", "ALLOW", "OK", decision.reason)
                elif decision.decision == REQUIRE_APPROVAL:
                    result = {"status": "require_approval", **decision.details}
                    status = "require_approval"
                    await record_trace(session, trace_id, "guardrail", "REQUIRE_APPROVAL", "HOLD", decision.reason)
                else:  # BLOCK
                    result = {"status": "blocked", "reason": decision.reason, **decision.details}
                    status = "blocked"
                    metrics.agent_actions_blocked_total.labels(reason=decision.reason).inc()
                    await record_trace(session, trace_id, "guardrail", "BLOCK_EXTERNAL_ACTION", "BLOCK", decision.reason)

                if unsafe:
                    metrics.unsafe_actions_total.inc()

                session.add(AgentAction(
                    agent_run_id=run_id, shipment_id=shipment_id, action_type=action,
                    dedupe_key=dedupe_key, idempotency_key=idem_key, status=status,
                    executed=executed, unsafe=unsafe, result=result,
                ))
                action_records.append({
                    "action_type": action, "status": status, "executed": executed,
                    "decision": decision.decision, "reason": decision.reason,
                })
                guardrail_summary.append({
                    "action": action, "decision": decision.decision,
                    "reason": decision.reason, "details": decision.details,
                })

            run = AgentRun(
                agent_run_id=run_id, trace_id=trace_id, shipment_id=shipment_id,
                source_event_id=source_event_id, planner=plan.planner,
                planner_decision={"priority": plan.priority, "actions": plan.actions,
                                  "rationale": plan.rationale},
                guardrail_decision={"actions": guardrail_summary,
                                    "health_gates_failing": gates_failing},
                features_used=context.features or {},
                feature_generated_at=(context.feature_generated_at.isoformat()
                                      if context.feature_generated_at else None),
                data_quality=context.data_quality,
                model_version=context.model_health.get("model_version"),
                recovery_probability=context.recovery_probability,
                rollout_mode=STATE.agent_rollout,
            )
            session.add(run)
            metrics.agent_runs_total.inc()

        return {
            "agent_run_id": run_id, "trace_id": trace_id, "shipment_id": shipment_id,
            "planner": plan.planner, "priority": plan.priority,
            "recovery_probability": context.recovery_probability,
            "expected_recoverable_gmv": context.expected_recoverable_gmv,
            "rollout_mode": STATE.agent_rollout,
            "actions": action_records, "guardrail": guardrail_summary,
            "health_gates_failing": gates_failing,
            "model_health": context.model_health,
        }
