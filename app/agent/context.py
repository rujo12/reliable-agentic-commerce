"""Agent context assembly (spec section 28).

Gathers everything the agent needs to make - and later justify - a decision:
the shipment, order, features (+ their timestamp), the prediction, the current
data-quality and model-health signals, and any previous actions on the shipment.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.health import model_health
from shared.database.models import (
    AgentAction, DataQualityResult, Order, Prediction, Shipment, ShipmentFeatures,
)
from shared.schemas.features import FEATURE_ORDER


@dataclass
class AgentContext:
    shipment: Shipment
    order: Order
    features: dict[str, Any] | None
    feature_generated_at: datetime | None
    prediction: Prediction | None
    model_health: dict[str, Any]
    data_quality: dict[str, Any]
    previous_actions: list[AgentAction] = field(default_factory=list)
    trace_id: str = ""

    @property
    def recovery_probability(self) -> float | None:
        return self.prediction.recovery_probability if self.prediction else None

    @property
    def expected_recoverable_gmv(self) -> float | None:
        return self.prediction.expected_recoverable_gmv if self.prediction else None


async def build_context(session: AsyncSession, shipment_id: str) -> AgentContext | None:
    shipment = await session.get(Shipment, shipment_id)
    if shipment is None:
        return None
    order = await session.get(Order, shipment.order_id)

    frow = await session.scalar(
        select(ShipmentFeatures).where(ShipmentFeatures.shipment_id == shipment_id)
    )
    features = None
    feat_ts = None
    if frow is not None:
        features = {name: getattr(frow, name) for name in FEATURE_ORDER}
        feat_ts = frow.generated_at

    prediction = await session.scalar(
        select(Prediction).where(Prediction.shipment_id == shipment_id)
        .order_by(desc(Prediction.predicted_at)).limit(1)
    )

    mh = await model_health(session)

    # latest data-quality snapshot for the NDR stream
    dq_row = await session.scalar(
        select(DataQualityResult).where(DataQualityResult.dataset == "ndr")
        .order_by(desc(DataQualityResult.computed_at)).limit(1)
    )
    data_quality = {
        "score": dq_row.score if dq_row else 1.0,
        "contract_status": dq_row.contract_status if dq_row else "OK",
        "schema_conformity": dq_row.schema_conformity if dq_row else 1.0,
    }

    prev = (
        await session.scalars(
            select(AgentAction).where(AgentAction.shipment_id == shipment_id)
        )
    ).all()

    trace_id = prediction.trace_id if prediction else f"tr_manual_{shipment_id[-6:]}"

    return AgentContext(
        shipment=shipment, order=order, features=features, feature_generated_at=feat_ts,
        prediction=prediction, model_health=mh, data_quality=data_quality,
        previous_actions=list(prev), trace_id=trace_id,
    )
