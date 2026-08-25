"""Contract V1/V2 parsing (spec sections 14, 15, 18)."""
import pytest

from app.services.parsers import ParseError, parse_v1, parse_v2

BASE = {
    "event_id": "EVT-1", "trace_id": "tr_1", "shipment_id": "SHP-1", "order_id": "ORD-1",
    "merchant_id": "MER-1", "courier_id": "COURIER_A", "status": "NDR",
    "delivery_attempt": 1, "event_time": "2026-08-25T10:42:10Z",
}


def test_v1_accepts_string_reason():
    ev = parse_v1({**BASE, "ndr_reason": "CUSTOMER_UNREACHABLE"})
    assert ev.ndr_reason == "CUSTOMER_UNREACHABLE"


def test_v1_accepts_null_reason():
    ev = parse_v1({**BASE, "status": "DELIVERED", "ndr_reason": None})
    assert ev.ndr_reason is None


def test_v1_rejects_object_reason_as_drift():
    with pytest.raises(ParseError):
        parse_v1({**BASE, "ndr_reason": {"code": "CU", "text": "Customer unreachable"}})


def test_v2_accepts_string_reason():
    ev = parse_v2({**BASE, "ndr_reason": "CUSTOMER_UNREACHABLE"})
    assert ev.ndr_reason == "CUSTOMER_UNREACHABLE"


def test_v2_accepts_object_reason_and_extracts_code():
    ev = parse_v2({**BASE, "ndr_reason": {"code": "CU", "text": "Customer unreachable"}})
    assert ev.ndr_reason == "CU"  # normalizer canonicalises CU later
