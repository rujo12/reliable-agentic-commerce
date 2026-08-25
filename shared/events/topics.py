"""Canonical topic names (spec section 12)."""

SHIPMENT_RAW = "shipment.raw"
SHIPMENT_NORMALIZED = "shipment.normalized"
SHIPMENT_DLQ = "shipment.dlq"

FEATURE_UPDATED = "feature.updated"
PREDICTION_COMPLETED = "prediction.completed"

AGENT_REQUESTED = "agent.requested"
AGENT_ACTION = "agent.action"
AGENT_AUDIT = "agent.audit"

ALL_TOPICS = [
    SHIPMENT_RAW,
    SHIPMENT_NORMALIZED,
    SHIPMENT_DLQ,
    FEATURE_UPDATED,
    PREDICTION_COMPLETED,
    AGENT_REQUESTED,
    AGENT_ACTION,
    AGENT_AUDIT,
]
