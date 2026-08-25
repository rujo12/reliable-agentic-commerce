"""Agent planners (spec sections 28-30).

``AgentPlanner`` is the interface. ``RuleBasedAgentPlanner`` is the deterministic
default that needs no external API. ``LLMAgentPlanner`` is optional and falls
back to the rule-based planner if no key/library is present or the call fails.
A planner only *recommends* actions - it can never execute a tool (section 30).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.agent.context import AgentContext
from shared.config import settings

# Canonical action types
SEND_WHATSAPP = "SEND_WHATSAPP"
SCHEDULE_VOICE_CALL = "SCHEDULE_VOICE_CALL"
REQUEST_DELIVERY_REATTEMPT = "REQUEST_DELIVERY_REATTEMPT"
ESCALATE_TO_HUMAN = "ESCALATE_TO_HUMAN"


@dataclass
class Plan:
    priority: str            # HIGH | MEDIUM | LOW
    actions: list[str]
    rationale: str
    planner: str


class AgentPlanner(Protocol):
    name: str
    def plan(self, context: AgentContext) -> Plan: ...


class RuleBasedAgentPlanner:
    name = "rule_based"

    def plan(self, context: AgentContext) -> Plan:
        prob = context.recovery_probability
        gmv = context.expected_recoverable_gmv or 0.0
        if prob is None:
            return Plan("LOW", [ESCALATE_TO_HUMAN],
                        "No prediction available; escalating for human review.", self.name)

        if prob >= settings.agent_high_prob_threshold and gmv >= settings.agent_high_gmv_threshold:
            return Plan(
                "HIGH", [SEND_WHATSAPP, SCHEDULE_VOICE_CALL],
                f"Recovery probability {prob:.2f} >= {settings.agent_high_prob_threshold} and "
                f"expected recoverable GMV Rs.{gmv:,.0f} >= Rs.{settings.agent_high_gmv_threshold:,.0f}.",
                self.name,
            )
        if prob >= settings.agent_medium_prob_threshold:
            return Plan(
                "MEDIUM", [SEND_WHATSAPP],
                f"Recovery probability {prob:.2f} >= {settings.agent_medium_prob_threshold}.",
                self.name,
            )
        return Plan(
            "LOW", [ESCALATE_TO_HUMAN],
            f"Recovery probability {prob:.2f} below medium threshold; human review.",
            self.name,
        )


class LLMAgentPlanner:
    """Optional LLM planner. Never required; falls back to rules on any problem."""
    name = "llm"

    def __init__(self) -> None:
        self._fallback = RuleBasedAgentPlanner()

    def plan(self, context: AgentContext) -> Plan:
        import os
        if not os.getenv("OPENAI_API_KEY"):
            plan = self._fallback.plan(context)
            plan.planner = "rule_based(fallback:no_llm_key)"
            return plan
        try:
            # Intentionally not calling a paid API in this build. A real
            # implementation would prompt the model with the context and parse a
            # constrained action list here. Any failure -> rule-based fallback.
            raise NotImplementedError("LLM planner not wired in this build")
        except Exception:
            plan = self._fallback.plan(context)
            plan.planner = "rule_based(fallback:llm_error)"
            return plan


def get_planner(kind: str = "rule_based") -> AgentPlanner:
    return LLMAgentPlanner() if kind == "llm" else RuleBasedAgentPlanner()
