"""Backtest series and trade records shared between ``backtest`` and ``analytics``."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_serializer

from toldyou_brain.contracts.models import IntentReason
from toldyou_brain.core import QualityGrade, Side, Symbol


class EquityPoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session: date
    equity: Decimal
    cash: Decimal
    stock_value: Decimal
    exposure: Decimal
    drawdown: Decimal
    holdings_count: int
    breaker_active: bool
    regime_bullish: bool
    benchmark_close: Decimal

    @field_serializer("equity", "cash", "stock_value", "exposure", "drawdown", "benchmark_close")
    def _ser(self, value: Decimal) -> str:
        return format(value, "f")


class TradeFill(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session: date
    symbol: Symbol
    side: Side
    quantity: int
    fill_price: Decimal
    commission: Decimal
    reason: IntentReason
    realized_pnl: Decimal | None = None
    return_pct: Decimal | None = None

    @field_serializer("fill_price", "commission", "realized_pnl", "return_pct")
    def _ser(self, value: Decimal | None) -> str | None:
        return None if value is None else format(value, "f")


class ClosedSlice(BaseModel):
    """One closed position slice (either partial TP-1 or final exit) for win-rate/payoff stats."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: Symbol
    entry_session: date
    exit_session: date
    quantity: int
    entry_price: Decimal
    exit_price: Decimal
    net_pnl: Decimal
    return_pct: Decimal
    reason: IntentReason
    regime_bullish_at_exit: bool


class BacktestResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    run_dir: Path
    profile_name: str
    profile_version: str
    profile_fingerprint: str
    snapshot_id: str
    quality_grade: QualityGrade
    initial_cash: Decimal
    equity_curve: tuple[EquityPoint, ...]
    fills: tuple[TradeFill, ...]
    closed_slices: tuple[ClosedSlice, ...]
