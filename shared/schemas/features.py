"""Canonical feature ordering shared by training and serving.

Keeping a single source of truth for the model's feature vector prevents
train/serve skew: ``ml/train_model.py`` and the runtime ``predictor`` both import
FEATURE_ORDER, so a feature can never silently shift position between the two.
"""

FEATURE_ORDER = [
    "is_cod",
    "log_order_value",
    "delivery_attempts",
    "customer_delivery_rate",
    "customer_rto_rate",
    "pincode_rto_rate",
    "courier_rto_rate",
    "merchant_rto_rate",
    "days_since_order",
]

TARGET = "recovered_after_ndr"
