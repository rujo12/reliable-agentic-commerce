"""Parser V1 and V2 (spec section 18).

parse_v1 understands ``ndr_reason`` only as a string (Data Contract V1). When
schema drift sends an *object* it raises, which is exactly what routes the event
to the DLQ while the HTTP/API layer stays healthy.

parse_v2 understands both the string form and the drifted object form
``{"code": "CU", "text": "Customer unreachable"}`` and converts the object into
a canonical internal token before validation.

Neither parser executes anything: "SIMULATE DEPLOY COMPATIBLE PARSER" in the UI
only flips which of these two pure functions the pipeline calls.
"""
from __future__ import annotations

from typing import Any

from shared.schemas.contracts import ShipmentEventV1


class ParseError(ValueError):
    """Raised when a payload cannot be parsed under the active contract."""


def parse_v1(payload: dict[str, Any]) -> ShipmentEventV1:
    reason = payload.get("ndr_reason")
    if reason is not None and not isinstance(reason, str):
        # Contract V1 says ndr_reason is string|null. An object here is drift.
        raise ParseError(
            f"ndr_reason must be string|null under contract v1, got {type(reason).__name__}"
        )
    try:
        return ShipmentEventV1(**payload)
    except Exception as exc:  # pydantic ValidationError etc.
        raise ParseError(str(exc)) from exc


def parse_v2(payload: dict[str, Any]) -> ShipmentEventV1:
    p = dict(payload)
    reason = p.get("ndr_reason")
    if isinstance(reason, dict):
        # Convert the drifted object into a single token; the normalizer will
        # canonicalise it afterwards. Prefer the short code, fall back to text.
        p["ndr_reason"] = reason.get("code") or reason.get("text")
    try:
        return ShipmentEventV1(**p)
    except Exception as exc:
        raise ParseError(str(exc)) from exc


def parse(payload: dict[str, Any], version: str) -> ShipmentEventV1:
    return parse_v2(payload) if version == "v2" else parse_v1(payload)
