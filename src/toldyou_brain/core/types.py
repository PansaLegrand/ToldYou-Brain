"""Core domain types shared by every layer."""

import re
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import NewType, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Symbol = NewType("Symbol", str)
"""A canonical US equity ticker: uppercase letters, optional share-class suffix (``BRK.B``)."""

_SYMBOL_PATTERN = re.compile(r"^[A-Z]{1,5}(?:\.[A-Z]{1,2})?$")
_CLASS_SEPARATORS = str.maketrans({"-": ".", "/": ".", " ": "."})


def parse_symbol(raw: str) -> Symbol:
    """Normalise a vendor ticker to canonical form.

    Vendors spell share classes differently (``BRK-B``, ``BRK/B``, ``BRK B``); all become ``BRK.B``.
    """
    candidate = raw.strip().upper().translate(_CLASS_SEPARATORS)
    if not _SYMBOL_PATTERN.fullmatch(candidate):
        raise ValueError(f"invalid symbol: {raw!r}")
    return Symbol(candidate)


class Side(StrEnum):
    """Order side. The ``core70`` mandate is long-only, so SELL only ever reduces a position."""

    BUY = "BUY"
    SELL = "SELL"


class Bar(BaseModel):
    """One unadjusted daily OHLCV bar for one symbol and one NYSE session.

    Strict mode: prices must already be ``Decimal`` and the session a ``date``; floats are rejected.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    symbol: Symbol
    session: date
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: int = Field(ge=0)

    @field_validator("symbol")
    @classmethod
    def _canonical_symbol(cls, value: str) -> Symbol:
        return parse_symbol(value)

    @model_validator(mode="after")
    def _consistent_range(self) -> Self:
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be >= open, close, and low")
        if self.low > min(self.open, self.close):
            raise ValueError("low must be <= open and close")
        return self
