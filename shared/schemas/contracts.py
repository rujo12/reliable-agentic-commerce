"""Data contracts and domain schemas (spec sections 9, 10, 14).

The NDR data contract V1 states that ``ndr_reason`` is ``string | null``. Schema
drift (section 15) violates this by sending an *object* instead of a string.
The validator (pipeline_worker) enforces the contract; parse_v2 later tolerates
the drifted shape.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class ShipmentStatus(str, Enum):
    ORDER_CREATED = "ORDER_CREATED"
    SHIPPED = "SHIPPED"
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    NDR = "NDR"
    RTO = "RTO"
    RETURNED = "RETURNED"


CANONICAL_NDR_REASONS = {
    "CUSTOMER_UNREACHABLE",
    "ADDRESS_INCORRECT",
    "CUSTOMER_REFUSED",
    "PAYMENT_ISSUE",
    "REATTEMPT_REQUESTED",
    "OTHER",
}

PAYMENT_TYPES = {"COD", "PREPAID"}


class OrderIn(BaseModel):
    """Synthetic order (spec section 9)."""
    order_id: str
    merchant_id: str
    customer_id: str
    order_value: float = Field(ge=0)
    payment_type: str
    pincode: str
    created_at: str

    @field_validator("payment_type")
    @classmethod
    def _valid_payment(cls, v: str) -> str:
        if v not in PAYMENT_TYPES:
            raise ValueError(f"invalid payment_type: {v}")
        return v


class ShipmentEventV1(BaseModel):
    """Data Contract V1 for shipment events (spec sections 10 & 14).

    ``ndr_reason`` is a nullable *string*. If a producer sends an object here
    (schema drift), pydantic raises and the event is quarantined to the DLQ.
    """
    event_id: str
    trace_id: str
    shipment_id: str
    order_id: str
    merchant_id: str
    courier_id: str
    status: ShipmentStatus
    ndr_reason: Optional[str] = None
    delivery_attempt: int = Field(ge=0, default=0)
    event_time: str
    schema_version: str = "1"

    model_config = {"extra": "forbid"}
