"""Canonicalisation of courier-specific values (spec sections 17 & 18).

Different couriers describe the same real-world outcome with different tokens.
The normalizer maps every known variant onto one canonical vocabulary so that
downstream features and the model see a single, stable representation.
"""
from __future__ import annotations

from shared.schemas.contracts import CANONICAL_NDR_REASONS

# Variant token (upper-cased, stripped) -> canonical NDR reason
_NDR_ALIASES = {
    "CUSTOMER_UNREACHABLE": "CUSTOMER_UNREACHABLE",
    "CUST_NOT_REACHABLE": "CUSTOMER_UNREACHABLE",
    "CUSTOMER_NOT_REACHABLE": "CUSTOMER_UNREACHABLE",
    "NOT_REACHABLE": "CUSTOMER_UNREACHABLE",
    "CU": "CUSTOMER_UNREACHABLE",
    "CUSTOMER UNREACHABLE": "CUSTOMER_UNREACHABLE",
    "ADDRESS_INCORRECT": "ADDRESS_INCORRECT",
    "WRONG_ADDRESS": "ADDRESS_INCORRECT",
    "ADDR_WRONG": "ADDRESS_INCORRECT",
    "AI": "ADDRESS_INCORRECT",
    "ADDRESS INCORRECT": "ADDRESS_INCORRECT",
    "CUSTOMER_REFUSED": "CUSTOMER_REFUSED",
    "REFUSED": "CUSTOMER_REFUSED",
    "CR": "CUSTOMER_REFUSED",
    "PAYMENT_ISSUE": "PAYMENT_ISSUE",
    "COD_NOT_READY": "PAYMENT_ISSUE",
    "PAYMENT": "PAYMENT_ISSUE",
    "PI": "PAYMENT_ISSUE",
    "REATTEMPT_REQUESTED": "REATTEMPT_REQUESTED",
    "REATTEMPT": "REATTEMPT_REQUESTED",
    "RR": "REATTEMPT_REQUESTED",
}

# Variant token -> canonical status
_STATUS_ALIASES = {
    "ORDER_CREATED": "ORDER_CREATED",
    "CREATED": "ORDER_CREATED",
    "SHIPPED": "SHIPPED",
    "SHIP": "SHIPPED",
    "IN_TRANSIT": "IN_TRANSIT",
    "INTRANSIT": "IN_TRANSIT",
    "OUT_FOR_DELIVERY": "OUT_FOR_DELIVERY",
    "OFD": "OUT_FOR_DELIVERY",
    "DELIVERED": "DELIVERED",
    "DLVD": "DELIVERED",
    "DEL": "DELIVERED",
    "NDR": "NDR",
    "UNDELIVERED": "NDR",
    "RTO": "RTO",
    "RETURN_TO_ORIGIN": "RTO",
    "RETURNED": "RETURNED",
    "RETURN": "RETURNED",
}


def normalize_ndr_reason(value: str | None) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper().replace("-", "_")
    if token in _NDR_ALIASES:
        return _NDR_ALIASES[token]
    # collapse spaces to underscores and retry
    token2 = token.replace(" ", "_")
    if token2 in _NDR_ALIASES:
        return _NDR_ALIASES[token2]
    if token2 in CANONICAL_NDR_REASONS:
        return token2
    return "OTHER"


def normalize_status(value: str) -> str:
    token = str(value).strip().upper().replace("-", "_").replace(" ", "_")
    return _STATUS_ALIASES.get(token, token)
