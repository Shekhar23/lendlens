from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from lendlens.schemas import ExtractedField, PanCard
from lendlens.validators import (
    check_aadhaar,
    check_ifsc,
    check_pan,
    mask_aadhaar,
    parse_amount,
    parse_date,
    verhoeff_check_digit,
)


def test_pan():
    assert check_pan("ABCPE1234F") is None
    assert check_pan("ABCPE1234") is not None
    assert "holder type" in check_pan("ABCXE1234F")


def test_aadhaar_verhoeff():
    base = "23456789012"
    good = base + verhoeff_check_digit(base)
    assert check_aadhaar(good) is None
    bad = good[:-1] + str((int(good[-1]) + 1) % 10)
    assert "checksum" in check_aadhaar(bad)
    assert check_aadhaar("123456789012") is not None  # cannot start with 1
    assert mask_aadhaar(good) == f"XXXX XXXX {good[-4:]}"


def test_ifsc():
    assert check_ifsc("SYNB0001234") is None
    assert check_ifsc("SYNB1001234") is not None


@pytest.mark.parametrize(
    "text,expected",
    [("Rs. 1,25,000.00", Decimal("125000.00")), ("INR 70500", Decimal("70500.00")), ("4,800.5", Decimal("4800.50"))],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["14/03/1990", "14-03-1990", "14 Mar 1990", "14-March-1990", "1990-03-14"])
def test_parse_date(text):
    assert parse_date(text) == date(1990, 3, 14)


def field(value, conf=0.9):
    return ExtractedField(value=value, confidence=conf)


def test_schema_is_strict():
    card = PanCard(pan=field("ABCPE1234F"), name=field("A B"), father_name=field("C D"), date_of_birth=field(date(1990, 1, 1)))
    # JSON round trip through the strict schema.
    assert PanCard.model_validate_json(card.model_dump_json()) == card

    with pytest.raises(ValidationError):  # unknown keys are rejected
        PanCard.model_validate({**card.model_dump(), "extra": 1})
    with pytest.raises(ValidationError):  # confidence must be in [0, 1]
        ExtractedField(value="x", confidence=1.2)
    with pytest.raises(ValidationError):  # a missing value cannot claim confidence
        ExtractedField(value=None, confidence=0.5)
    with pytest.raises(ValidationError):  # strict: no silent str -> date coercion in Python mode
        PanCard.model_validate({**card.model_dump(), "date_of_birth": {"value": "1990-01-01", "confidence": 0.9}})
