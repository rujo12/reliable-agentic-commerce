"""Normalisation of courier tokens (spec section 17)."""
import pytest

from app.services.normalizer import normalize_ndr_reason, normalize_status


@pytest.mark.parametrize("raw,expected", [
    ("CUSTOMER_UNREACHABLE", "CUSTOMER_UNREACHABLE"),
    ("CUST_NOT_REACHABLE", "CUSTOMER_UNREACHABLE"),
    ("CU", "CUSTOMER_UNREACHABLE"),
    ("Customer Unreachable", "CUSTOMER_UNREACHABLE"),
    ("WRONG_ADDRESS", "ADDRESS_INCORRECT"),
    ("REFUSED", "CUSTOMER_REFUSED"),
    ("COD_NOT_READY", "PAYMENT_ISSUE"),
    ("something_unknown", "OTHER"),
    (None, None),
])
def test_normalize_ndr_reason(raw, expected):
    assert normalize_ndr_reason(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("DLVD", "DELIVERED"),
    ("Delivered", "DELIVERED"),
    ("delivered", "DELIVERED"),
    ("OFD", "OUT_FOR_DELIVERY"),
    ("UNDELIVERED", "NDR"),
    ("RETURN_TO_ORIGIN", "RTO"),
])
def test_normalize_status(raw, expected):
    assert normalize_status(raw) == expected
