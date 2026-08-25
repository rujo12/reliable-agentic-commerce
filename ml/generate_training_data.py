"""Generate a synthetic historical NDR dataset (spec section 22).

~50,000 shipments that experienced an NDR. The target ``recovered_after_ndr``
is NOT random: it is drawn from a Bernoulli whose probability is a genuine
(sigmoid of a) linear function of the features, so a model can learn a real
signal. This is SYNTHETIC data only and encodes no real customer or courier.

Directional relationship (all plausible for NDR recovery):
  + good customers (high past delivery rate) recover more
  - high RTO propensity (customer / pincode / courier / merchant) recovers less
  - COD recovers less than prepaid
  - more delivery attempts already made -> less likely to recover
  - the longer since the order, the colder the lead
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import pandas as pd

from shared.schemas.features import FEATURE_ORDER, TARGET

RNG_SEED = 42


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def generate_dataframe(n: int = 50_000, seed: int = RNG_SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    is_cod = rng.binomial(1, 0.62, n).astype(float)
    order_value = np.clip(rng.lognormal(mean=7.1, sigma=0.6, size=n), 199, 40000)
    log_order_value = np.log1p(order_value)
    delivery_attempts = rng.choice([1, 2, 3], size=n, p=[0.6, 0.3, 0.1]).astype(float)

    customer_delivery_rate = np.clip(rng.beta(6, 2, n), 0, 1)
    customer_rto_rate = np.clip(rng.beta(2, 8, n), 0, 1)
    pincode_rto_rate = np.clip(rng.beta(2, 9, n), 0, 1)
    courier_rto_rate = np.clip(rng.beta(2.5, 8, n), 0, 1)
    merchant_rto_rate = np.clip(rng.beta(2, 10, n), 0, 1)
    days_since_order = np.clip(rng.exponential(1.6, n), 0, 10)

    lov_centered = (log_order_value - log_order_value.mean()) / log_order_value.std()

    z = (
        3.4 * (customer_delivery_rate - 0.75)
        - 3.6 * customer_rto_rate
        - 2.4 * pincode_rto_rate
        - 2.9 * courier_rto_rate
        - 2.1 * merchant_rto_rate
        - 0.65 * is_cod
        - 0.55 * (delivery_attempts - 1)
        - 0.22 * days_since_order
        - 0.22 * lov_centered
        + 3.15  # base-rate bias -> ~60% recover
    )
    prob = _sigmoid(z + rng.normal(0, 0.22, n))
    target = rng.binomial(1, prob).astype(int)

    df = pd.DataFrame(
        {
            "is_cod": is_cod,
            "log_order_value": log_order_value,
            "delivery_attempts": delivery_attempts,
            "customer_delivery_rate": customer_delivery_rate,
            "customer_rto_rate": customer_rto_rate,
            "pincode_rto_rate": pincode_rto_rate,
            "courier_rto_rate": courier_rto_rate,
            "merchant_rto_rate": merchant_rto_rate,
            "days_since_order": days_since_order,
            "order_value": order_value,
            TARGET: target,
        }
    )
    # ensure column order matches the feature contract (+ extras + target)
    return df[FEATURE_ORDER + ["order_value", TARGET]]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--out", default="ml/data/training.csv")
    args = parser.parse_args()

    df = generate_dataframe(args.rows)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    df.to_csv(args.out, index=False)
    rate = df[TARGET].mean()
    print(f"[generate] wrote {len(df):,} rows -> {args.out}  (recovery base rate {rate:.3f})")


if __name__ == "__main__":
    main()
