"""Backtest series and trade records shared by ``backtest``, ``analytics``, and ``validation``."""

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
    """One closed position slice (either partial TP-1 or final exit)."""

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


class ParentTrade(BaseModel):
    """Complete round-trip position combining partial scale-outs (TP-1) and final exit.

    ``net_pnl`` deducts both entry and exit commissions. ``r_multiple`` divides ``net_pnl``
    by ``initial_risk_dollars`` (the planned dollar loss at the initial stop).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    trade_id: str
    symbol: Symbol
    sector: str
    entry_session: date
    exit_session: date
    initial_quantity: int
    entry_price: Decimal
    initial_stop: Decimal
    gross_invested: Decimal
    initial_risk_dollars: Decimal
    total_proceeds: Decimal
    net_pnl: Decimal
    return_pct: Decimal
    r_multiple: Decimal
    scaled_out: bool
    final_reason: IntentReason
    sessions_held: int
    regime_bullish_at_entry: bool
    regime_bullish_at_exit: bool

    @field_serializer(
        "entry_price",
        "initial_stop",
        "gross_invested",
        "initial_risk_dollars",
        "total_proceeds",
        "net_pnl",
        "return_pct",
        "r_multiple",
    )
    def _ser(self, value: Decimal) -> str:
        return format(value, "f")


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
    parent_trades: tuple[ParentTrade, ...] = ()
