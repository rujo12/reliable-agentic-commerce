"""Train and persist the NDR recovery model (spec section 23).

Model: scikit-learn LogisticRegression inside a Pipeline (StandardScaler ->
LogisticRegression). All metrics are computed on a held-out test split and
apply to SYNTHETIC data only.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    ConfusionMatrixDisplay, confusion_matrix, f1_score, precision_score,
    recall_score, roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from shared.config import settings
from shared.schemas.features import FEATURE_ORDER, TARGET
from ml.generate_training_data import generate_dataframe

ARTIFACT_DIR = "ml/artifacts"


def load_or_generate(path: str = "ml/data/training.csv", rows: int = 50_000) -> pd.DataFrame:
    if os.path.exists(path):
        return pd.read_csv(path)
    print("[train] training.csv not found - generating deterministically")
    return generate_dataframe(rows)


def train(rows: int = 50_000) -> dict:
    df = load_or_generate(rows=rows)
    X = df[FEATURE_ORDER].values
    y = df[TARGET].values

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    pipeline = Pipeline(
        steps=[
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, C=1.0)),
        ]
    )
    pipeline.fit(X_train, y_train)

    proba = pipeline.predict_proba(X_test)[:, 1]
    preds = (proba >= 0.5).astype(int)

    metrics = {
        "roc_auc": float(roc_auc_score(y_test, proba)),
        "precision": float(precision_score(y_test, preds)),
        "recall": float(recall_score(y_test, preds)),
        "f1": float(f1_score(y_test, preds)),
        "confusion_matrix": confusion_matrix(y_test, preds).tolist(),
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
        "positive_rate": float(y.mean()),
        "note": "Metrics computed on SYNTHETIC data only; not representative of production.",
    }

    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    artifact = {
        "pipeline": pipeline,
        "feature_order": FEATURE_ORDER,
        "model_version": settings.model_version,
        "metrics": metrics,
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(artifact, os.path.join(ARTIFACT_DIR, "recovery_model_v1.joblib"))
    with open(os.path.join(ARTIFACT_DIR, "metrics.json"), "w") as fh:
        json.dump(metrics, fh, indent=2)

    # confusion-matrix image (best effort; skipped if matplotlib unavailable)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(4, 4))
        ConfusionMatrixDisplay(
            confusion_matrix=np.array(metrics["confusion_matrix"]),
            display_labels=["RTO (0)", "Recovered (1)"],
        ).plot(ax=ax, colorbar=False, cmap="Blues")
        ax.set_title("NDR Recovery - Confusion Matrix (synthetic)")
        fig.tight_layout()
        fig.savefig(os.path.join(ARTIFACT_DIR, "confusion_matrix.png"), dpi=110)
        plt.close(fig)
    except Exception as exc:  # noqa: BLE001
        print(f"[train] confusion-matrix image skipped: {exc}")

    return metrics


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=50_000)
    args = parser.parse_args()
    metrics = train(args.rows)
    print("[train] model saved -> ml/artifacts/recovery_model_v1.joblib")
    print(json.dumps({k: v for k, v in metrics.items() if k != "confusion_matrix"}, indent=2))
    print("confusion_matrix:", metrics["confusion_matrix"])


if __name__ == "__main__":
    main()
