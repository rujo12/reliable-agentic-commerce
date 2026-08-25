"""Recovery-probability prediction service (spec sections 26 & 27).

Loads the trained LogisticRegression artifact once and scores feature vectors.
Expected Recoverable GMV = order_value * recovery_probability (never called
profit). Predictions are persisted idempotently (shipment_id + source_event_id).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import joblib
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.config import settings
from shared.database.models import Prediction, ShipmentFeatures
from shared.schemas.features import FEATURE_ORDER
from shared import metrics
from shared.logging import get_logger

log = get_logger("predictor")


class Predictor:
    def __init__(self) -> None:
        self._artifact = None

    @property
    def loaded(self) -> bool:
        return self._artifact is not None

    def load(self) -> bool:
        if self._artifact is not None:
            return True
        if not os.path.exists(settings.model_path):
            log.error("model artifact missing", extra={"path": settings.model_path})
            return False
        self._artifact = joblib.load(settings.model_path)
        log.info("model loaded", extra={"version": self._artifact["model_version"]})
        return True

    def predict_proba(self, features: dict) -> float:
        if not self.load():
            raise RuntimeError("model not available")
        vec = np.array([[float(features[name]) for name in FEATURE_ORDER]])
        proba = float(self._artifact["pipeline"].predict_proba(vec)[0, 1])
        return proba

    @property
    def metrics_summary(self) -> dict:
        if not self.load():
            return {}
        return self._artifact.get("metrics", {})

    async def predict_and_store(
        self, session: AsyncSession, shipment_id: str, order_value: float,
        features: dict, trace_id: str, source_event_id: str, feature_generated_at: datetime,
    ) -> Prediction | None:
        # idempotent: one prediction per (shipment, source_event)
        existing = await session.scalar(
            select(Prediction).where(
                Prediction.shipment_id == shipment_id,
                Prediction.source_event_id == source_event_id,
            )
        )
        if existing is not None:
            return existing
        try:
            proba = self.predict_proba(features)
        except Exception:  # noqa: BLE001
            metrics.model_prediction_errors_total.inc()
            log.exception("prediction failed", extra={"shipment_id": shipment_id})
            return None
        pred = Prediction(
            shipment_id=shipment_id, trace_id=trace_id, model_version=settings.model_version,
            recovery_probability=round(proba, 4),
            expected_recoverable_gmv=round(order_value * proba, 2),
            predicted_at=datetime.now(timezone.utc),
            feature_generated_at=feature_generated_at, source_event_id=source_event_id,
        )
        session.add(pred)
        metrics.model_predictions_total.inc()
        return pred


PREDICTOR = Predictor()
