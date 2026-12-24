"""Rupees and units as people in India write them, for sentences and printed pages.

API values, CSV files and stored values stay plain numbers.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Context, Decimal

from chavanni.core.rounding import without_noise

_CONTEXT = Context(prec=60)


def _grouped(digits: str) -> str:
    """Digits in the Indian grouping: 49398115 becomes 4,93,98,115."""
    head, last_three = digits[:-3], digits[-3:]
    pairs: list[str] = []
    while head:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*pairs, last_three])


def format_inr(amount: Decimal, decimals: int = 0) -> str:
    """₹4,93,98,115.20, rounded half up like every other figure (`to_paisa`)."""
    value = without_noise(amount).quantize(
        Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP, context=_CONTEXT
    )
    whole, dot, frac = format(value.copy_abs(), "f").partition(".")
    return f"{'−' if value < 0 else ''}₹{_grouped(whole)}{dot}{frac}"


def format_units(value: Decimal, decimals: int | None = None) -> str:
    """12,34,567.891 units, without zeros at the end unless `decimals` asks for a fixed number."""
    if decimals is not None:
        value = value.quantize(Decimal(1).scaleb(-decimals), context=_CONTEXT)
    whole, dot, frac = format(value.copy_abs(), "f").partition(".")
    if decimals is None:
        frac = frac.rstrip("0")
        dot = "." if frac else ""
    return f"{'−' if value < 0 else ''}{_grouped(whole)}{dot}{frac}"
