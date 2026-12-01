"""Core domain types shared by every layer."""

import re
from collections.abc import Sequence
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


class QualityGrade(StrEnum):
    """Confidence level of a data provider or snapshot (docs/data.md section 4)."""

    PROTOTYPE = "prototype"
    RESEARCH = "research"
    VALIDATED = "validated"


QUALITY_RANK: dict[QualityGrade, int] = {
    QualityGrade.PROTOTYPE: 0,
    QualityGrade.RESEARCH: 1,
    QualityGrade.VALIDATED: 2,
}


def min_quality(grades: Sequence[QualityGrade]) -> QualityGrade:
    """Return the lowest quality grade in ``grades`` (defaults to ``PROTOTYPE`` if empty)."""
    if not grades:
        return QualityGrade.PROTOTYPE
    return min(grades, key=lambda grade: QUALITY_RANK[grade])


class ExitReason(StrEnum):
    """First-class exit or reduction reasons recorded on intents and trades."""

    INITIAL_STOP = "initial_stop"
    BREAKEVEN_STOP = "breakeven_stop"
    TRAIL_STOP = "trail_stop"
    TIME_STOP = "time_stop"
    THESIS_STOP = "thesis_stop"
    TAKE_PROFIT_1 = "take_profit_1"
    TAKE_PROFIT_2 = "take_profit_2"
    CIRCUIT_BREAKER = "circuit_breaker"
    REBALANCE_TRIM = "rebalance_trim"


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


class CorporateAction(BaseModel):
    """One split and/or cash dividend event taking effect on ``ex_date``.

    ``split_ratio`` is new shares per old share (e.g. ``4`` for a 4-for-1 split, ``0.1`` for a
    1-for-10 reverse split). ``cash_dividend`` is USD per pre-ex-date share.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    symbol: Symbol
    ex_date: date
    split_ratio: Decimal = Field(default=Decimal(1), gt=0)
    cash_dividend: Decimal = Field(default=Decimal(0), ge=0)

    @field_validator("symbol")
    @classmethod
    def _canonical_symbol(cls, value: str) -> Symbol:
        return parse_symbol(value)

    @model_validator(mode="after")
    def _non_trivial(self) -> Self:
        if self.split_ratio == Decimal(1) and self.cash_dividend == Decimal(0):
            raise ValueError("corporate action must have split_ratio != 1 or cash_dividend > 0")
        return self


class RatePoint(BaseModel):
    """Annualised risk-free cash rate (as a decimal fraction, e.g. ``0.0435`` for 4.35%)."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    session: date
    annual_rate: Decimal = Field(ge=0, le=1)


class FundamentalPoint(BaseModel):
    """One reported diluted EPS observation keyed by SEC filing date (``available_at``).

    ``diluted_eps`` is stored in the share basis as originally filed on ``available_at``.
    ``MarketView`` only exposes observations with ``available_at <= as_of`` and adjusts for
    any stock splits whose ``ex_date`` occurred between ``available_at`` and ``as_of``.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    symbol: Symbol
    period_start: date
    period_end: date
    available_at: date
    diluted_eps: Decimal
    form: str = Field(min_length=1)

    @field_validator("symbol")
    @classmethod
    def _canonical_symbol(cls, value: str) -> Symbol:
        return parse_symbol(value)

    @model_validator(mode="after")
    def _valid_dates(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("period_end must be >= period_start")
        if self.available_at < self.period_end:
            raise ValueError("available_at (filing date) must be >= period_end")
        return self
