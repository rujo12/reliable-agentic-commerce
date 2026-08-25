"""Evaluate the persisted model on a fresh synthetic sample (spec section 23)."""
from __future__ import annotations

import json

import joblib
import numpy as np
from sklearn.metrics import (
    classification_report, confusion_matrix, roc_auc_score,
)

from shared.schemas.features import FEATURE_ORDER, TARGET
from ml.generate_training_data import generate_dataframe


def main() -> None:
    artifact = joblib.load("ml/artifacts/recovery_model_v1.joblib")
    pipeline = artifact["pipeline"]
    # fresh, unseen synthetic sample (different seed)
    df = generate_dataframe(n=20_000, seed=7)
    X = df[FEATURE_ORDER].values
    y = df[TARGET].values
    proba = pipeline.predict_proba(X)[:, 1]
    preds = (proba >= 0.5).astype(int)

    print("model_version:", artifact["model_version"])
    print("trained_at:", artifact["trained_at"])
    print("ROC-AUC (fresh sample):", round(float(roc_auc_score(y, proba)), 4))
    print("confusion_matrix:\n", confusion_matrix(y, preds))
    print(classification_report(y, preds, target_names=["RTO", "Recovered"]))
    print("Saved training metrics:", json.dumps(artifact["metrics"], indent=2))
    print("\nNOTE: synthetic data only; not representative of any real platform.")


if __name__ == "__main__":
    main()
