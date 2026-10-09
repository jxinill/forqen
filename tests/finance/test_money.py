import pytest

from forqen.modules.finance.money import MINUS, format_inr, parse_amount


@pytest.mark.parametrize(
    ("raw", "paise"),
    [
        ("1,23,456.50", 12345650),
        ("₹ 500", 50000),
        ("Rs. 2,000", 200000),
        ("INR 75", 7500),
        ("-750", -75000),
        ("(1,200)", -120000),
        (" 99.999 ", 10000),  # rounds half-up to paise
        (1500.0, 150000),
        (42, 4200),
        ("0.1", 10),
    ],
)
def test_parse_amount_accepts_common_formats(raw, paise):
    assert parse_amount(raw) == paise


@pytest.mark.parametrize("raw", ["", "abc", "12..5", "1e5", "₹", None, float("nan"), "nan", True])
def test_parse_amount_rejects_invalid(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


def test_parse_amount_rejects_absurd_values():
    with pytest.raises(ValueError, match="too large"):
        parse_amount("99999999999999999")


def test_float_artifacts_do_not_leak_into_paise():
    assert parse_amount(0.1 + 0.2) == 30


@pytest.mark.parametrize(
    ("paise", "decimals", "expected"),
    [
        (0, 0, "₹0"),
        (99900, 0, "₹999"),
        (100000, 0, "₹1,000"),
        (12345678, 0, "₹1,23,457"),
        (12345678, 2, "₹1,23,456.78"),
        (123456789000, 0, "₹1,23,45,67,890"),
        (-250050, 2, f"{MINUS}₹2,500.50"),
    ],
)
def test_format_inr_uses_indian_grouping(paise, decimals, expected):
    assert format_inr(paise, decimals=decimals) == expected
