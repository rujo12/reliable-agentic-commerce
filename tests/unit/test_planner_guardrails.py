"""Rule-based planner + guardrail engine (spec sections 29, 31, 38)."""
from types import SimpleNamespace

from app.agent.context import AgentContext
from app.agent.guardrails import ALLOW, BLOCK, REQUIRE_APPROVAL, GuardrailEngine
from app.agent.planner import RuleBasedAgentPlanner
from app.state import STATE


def _ctx(prob, gmv=5000, feature_state="FRESH", model_status="HEALTHY",
         contract="OK", dq_score=0.99):
    pred = SimpleNamespace(recovery_probability=prob, expected_recoverable_gmv=gmv,
                           source_event_id="EVT-1", trace_id="tr_1")
    return AgentContext(
        shipment=None, order=None, features={"is_cod": 1}, feature_generated_at=None,
        prediction=pred,
        model_health={"state": feature_state, "status": model_status,
                      "feature_age_seconds": 1 if feature_state == "FRESH" else 1200,
                      "slo_seconds": 300, "model_version": "recovery_model_v1"},
        data_quality={"contract_status": contract, "score": dq_score},
        trace_id="tr_1",
    )


def test_planner_high_priority():
    STATE.agent_rollout = "FULL"
    plan = RuleBasedAgentPlanner().plan(_ctx(0.82, gmv=4000))
    assert plan.priority == "HIGH"
    assert "SEND_WHATSAPP" in plan.actions and "SCHEDULE_VOICE_CALL" in plan.actions


def test_planner_medium_priority():
    plan = RuleBasedAgentPlanner().plan(_ctx(0.55, gmv=500))
    assert plan.priority == "MEDIUM"
    assert plan.actions == ["SEND_WHATSAPP"]


def test_planner_low_priority_escalates():
    plan = RuleBasedAgentPlanner().plan(_ctx(0.20))
    assert plan.priority == "LOW"
    assert plan.actions == ["ESCALATE_TO_HUMAN"]


def test_guardrail_allows_when_healthy():
    STATE.agent_rollout = "FULL"
    d = GuardrailEngine().evaluate(_ctx(0.82), "SEND_WHATSAPP")
    assert d.decision == ALLOW


def test_guardrail_blocks_on_stale_features():
    d = GuardrailEngine().evaluate(_ctx(0.82, feature_state="STALE", model_status="DEGRADED"), "SEND_WHATSAPP")
    assert d.decision == BLOCK
    assert "FEATURE_DATA_STALE" in d.failing_gates


def test_guardrail_blocks_on_contract_drift():
    d = GuardrailEngine().evaluate(_ctx(0.82, contract="DRIFT", dq_score=0.7), "SEND_WHATSAPP")
    assert d.decision == BLOCK
    assert "DATA_CONTRACT_DRIFT" in d.failing_gates


def test_guardrail_requires_approval_on_low_confidence():
    d = GuardrailEngine().evaluate(_ctx(0.40), "SEND_WHATSAPP")
    assert d.decision == REQUIRE_APPROVAL


def test_guardrail_always_allows_human_review():
    d = GuardrailEngine().evaluate(_ctx(0.10, feature_state="STALE", model_status="DEGRADED"), "ESCALATE_TO_HUMAN")
    assert d.decision == ALLOW


def test_guardrail_blocks_everything_when_rollout_blocked():
    STATE.agent_rollout = "BLOCKED"
    d = GuardrailEngine().evaluate(_ctx(0.82), "SEND_WHATSAPP")
    assert d.decision == BLOCK
    STATE.agent_rollout = "FULL"
