"""Exact decimal helpers and the single rounding boundary for JSON output (R07)."""

from decimal import ROUND_HALF_EVEN, Decimal

JSON_PLACES = Decimal("0.00000001")  # eight decimal places in exported JSON


def dec(value):
    """Convert a validated JSON number to Decimal without binary-float artifacts."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"expected a number, got {value!r}")
    return Decimal(str(value))


def to_json(value):
    """Round to eight places (half-even); return int when integral, None stays None."""
    if value is None:
        return None
    rounded = dec(value).quantize(JSON_PLACES, rounding=ROUND_HALF_EVEN)
    if rounded == rounded.to_integral_value():
        return int(rounded)
    return float(rounded)
