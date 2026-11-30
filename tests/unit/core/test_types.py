from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from toldyou_brain.core import Bar, Side, parse_symbol


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("aapl", "AAPL"),
        (" msft ", "MSFT"),
        ("BRK-B", "BRK.B"),
        ("brk/b", "BRK.B"),
        ("BF B", "BF.B"),
    ],
)
def test_parse_symbol_normalises(raw: str, expected: str) -> None:
    assert parse_symbol(raw) == expected


@pytest.mark.parametrize("raw", ["", "TOOLONG", "AB1", "BRK.BBB", "A..B"])
def test_parse_symbol_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError, match="invalid symbol"):
        parse_symbol(raw)


def test_side_values() -> None:
    assert [side.value for side in Side] == ["BUY", "SELL"]


def _bar(**overrides: Any) -> Bar:
    fields: dict[str, Any] = {
        "symbol": "aapl",
        "session": date(2026, 11, 27),
        "open": Decimal("230.00"),
        "high": Decimal("233.10"),
        "low": Decimal("229.50"),
        "close": Decimal("232.80"),
        "volume": 41_000_000,
    }
    fields.update(overrides)
    return Bar.model_validate(fields)


def test_bar_valid_and_normalises_symbol() -> None:
    bar = _bar()
    assert bar.symbol == "AAPL"
    assert bar.close == Decimal("232.80")


def test_bar_is_frozen() -> None:
    bar = _bar()
    with pytest.raises(ValidationError):
        bar.close = Decimal(1)  # type: ignore[misc]


@pytest.mark.parametrize(
    "overrides",
    [
        {"close": 232.8},  # float rejected in strict mode
        {"open": Decimal(0)},
        {"volume": -1},
        {"high": Decimal("231.00")},  # below close
        {"low": Decimal("230.50")},  # above open
        {"extra": 1},
    ],
)
def test_bar_rejects_invalid(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _bar(**overrides)
