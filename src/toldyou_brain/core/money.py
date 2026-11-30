"""Decimal helpers for prices, cash, and share quantities.

Floats are refused on purpose. See docs/adr/0005-decimal-for-money.md.
"""

from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal, InvalidOperation
from enum import StrEnum

PENNY = Decimal("0.01")
SUB_PENNY = Decimal("0.0001")
_ONE_DOLLAR = Decimal(1)


def to_decimal(value: object) -> Decimal:
    """Convert a ``Decimal``, ``int``, or ``str`` to a finite ``Decimal``.

    Raises ``TypeError`` for floats, bools, and other types, and ``ValueError`` for
    strings that are not finite decimal numbers.
    """
    if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
        raise TypeError(
            f"{type(value).__name__} is not allowed for money; pass a str, int, or Decimal"
        )
    if isinstance(value, Decimal):
        result = value
    else:
        try:
            result = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError(f"not a decimal number: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"not a finite decimal number: {value!r}")
    return result


class Rounding(StrEnum):
    """Direction for snapping a price to the tick grid."""

    DOWN = "down"
    """Toward zero price. Use for buy limits (never pay more than intended)."""
    UP = "up"
    """Toward higher price. Use for sell limits (never sell for less than intended)."""
    NEAREST = "nearest"
    """Half-even rounding. Use for display and reporting only."""


_ROUNDING_MODES = {
    Rounding.DOWN: ROUND_FLOOR,
    Rounding.UP: ROUND_CEILING,
    Rounding.NEAREST: ROUND_HALF_EVEN,
}


def tick_size(price: Decimal) -> Decimal:
    """Minimum price increment for a US equity order at ``price``.

    $0.01 at or above $1.00 and $0.0001 below (Reg NMS Rule 612). Some symbols may quote
    in half-penny increments under the 2024 Rule 612 amendments; a whole-cent price is
    valid on that grid too, so this conservative rule is always safe.
    """
    if price <= 0:
        raise ValueError(f"price must be positive, got {price}")
    return PENNY if price >= _ONE_DOLLAR else SUB_PENNY


def round_to_tick(price: Decimal, rounding: Rounding) -> Decimal:
    """Snap ``price`` to the valid tick grid in the given direction."""
    tick = tick_size(price)
    snapped = (price / tick).to_integral_value(rounding=_ROUNDING_MODES[rounding]) * tick
    if snapped <= 0:
        raise ValueError(f"price {price} rounds to a non-positive value")
    return snapped


def floor_shares(notional: Decimal, price: Decimal) -> int:
    """Whole shares purchasable with ``notional`` at ``price``, rounded down.

    Uses exact integer division, so ``shares * price <= notional`` always holds.
    """
    if price <= 0:
        raise ValueError(f"price must be positive, got {price}")
    if notional <= 0:
        return 0
    return int(notional // price)
