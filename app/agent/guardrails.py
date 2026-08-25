"""Guardrail engine (spec section 31).

The central thesis of the project: an action is only allowed to execute if the
data and model dependencies behind the decision are healthy. The engine runs a
fixed set of gates and returns ALLOW / BLOCK / REQUIRE_APPROVAL with a machine-
readable reason and details, so every decision is explainable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.context import AgentContext
from app.state import STATE
from shared.config import settings

ALLOW = "ALLOW"
BLOCK = "BLOCK"
REQUIRE_APPROVAL = "REQUIRE_APPROVAL"

# Actions that reach the "outside world" (mock) and therefore require healthy
# data/model gates. Human review is always safe to perform.
EXTERNAL_ACTIONS = {"SEND_WHATSAPP", "SCHEDULE_VOICE_CALL", "REQUEST_DELIVERY_REATTEMPT"}


@dataclass
class GuardrailDecision:
    decision: str
    reason: str
    details: dict[str, Any] = field(default_factory=dict)
    failing_gates: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.decision == ALLOW


class GuardrailEngine:
    def evaluate(self, context: AgentContext, action_type: str) -> GuardrailDecision:
        failing: list[str] = []

        # Rollout gate (spec section 41): BLOCKED stops everything.
        if STATE.agent_rollout == "BLOCKED":
            return GuardrailDecision(
                BLOCK, "AGENT_ROLLOUT_BLOCKED",
                {"rollout": STATE.agent_rollout}, ["ROLLOUT"],
            )

        # Human review / escalation is always permitted.
        if action_type not in EXTERNAL_ACTIONS:
            return GuardrailDecision(ALLOW, "SAFE_ACTION", {"action_type": action_type})

        mh = context.model_health

        # 1. Prediction availability
        if context.prediction is None:
            failing.append("PREDICTION_MISSING")

        # 2. Feature freshness
        if mh.get("state") == "STALE":
            failing.append("FEATURE_DATA_STALE")
        elif mh.get("state") == "NONE":
            failing.append("FEATURES_MISSING")

        # 3. Model health
        if mh.get("status") != "HEALTHY":
            failing.append("MODEL_NOT_HEALTHY")

        # 4. Data-quality / contract
        dq = context.data_quality
        if dq.get("contract_status") == "DRIFT":
            failing.append("DATA_CONTRACT_DRIFT")
        if dq.get("score", 1.0) < settings.min_data_quality_score:
            failing.append("DATA_QUALITY_BELOW_THRESHOLD")

        if failing:
            # Choose the most salient reason for the headline.
            headline = failing[0]
            details = {
                "feature_age_seconds": mh.get("feature_age_seconds"),
                "maximum_allowed": mh.get("slo_seconds"),
                "model_status": mh.get("status"),
                "data_quality_score": dq.get("score"),
                "min_data_quality_score": settings.min_data_quality_score,
                "contract_status": dq.get("contract_status"),
            }
            return GuardrailDecision(BLOCK, headline, details, failing)

        # 5. Confidence gate -> low confidence needs human approval, not a block.
        prob = context.recovery_probability or 0.0
        if prob < settings.model_min_confidence:
            return GuardrailDecision(
                REQUIRE_APPROVAL, "LOW_MODEL_CONFIDENCE",
                {"recovery_probability": prob, "min_confidence": settings.model_min_confidence},
                ["LOW_CONFIDENCE"],
            )

        return GuardrailDecision(
            ALLOW, "ALL_GATES_HEALTHY",
            {"feature_age_seconds": mh.get("feature_age_seconds"),
             "model_status": mh.get("status"),
             "data_quality_score": dq.get("score")},
        )

    def health_gates_failing(self, context: AgentContext) -> list[str]:
        """Gates used to decide whether an executed action would be UNSAFE."""
        d = self.evaluate(context, "SEND_WHATSAPP")
        return d.failing_gates if d.decision == BLOCK else []
