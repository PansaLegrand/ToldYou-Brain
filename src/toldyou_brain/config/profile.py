"""Strict schema for strategy profiles (``profiles/*.toml``).

Every field documented here must also be explained in ``docs/strategy/<name>/spec.md``.
Unknown keys are rejected so a typo can never silently fall back to a default.
"""

import re
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from toldyou_brain.core import Symbol, parse_symbol

Fraction = Annotated[Decimal, Field(gt=0, lt=1)]
"""A ratio strictly between 0 and 1, e.g. 0.70 for 70%."""

PositiveDecimal = Annotated[Decimal, Field(gt=0)]
NonNegativeDecimal = Annotated[Decimal, Field(ge=0)]

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProfileStatus(StrEnum):
    """Lifecycle stage. Promotion rules: docs/backtesting.md section 7."""

    RESEARCH = "research"
    PAPER = "paper"
    LIVE = "live"


class ProfileMeta(_Section):
    name: str = Field(pattern=_SLUG_RE)
    version: str = Field(pattern=r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
    status: ProfileStatus
    description: str = Field(min_length=1)


class Universe(_Section):
    """User-curated watchlist of liquid sector leaders."""

    region: str = Field(pattern=_SLUG_RE)
    min_market_cap_usd: int = Field(ge=1_000_000_000)
    leaders: dict[Symbol, str]

    @field_validator("leaders", mode="before")
    @classmethod
    def _normalise_leaders(cls, raw: object) -> dict[Symbol, str]:
        if not isinstance(raw, dict) or not raw:
            raise ValueError("leaders must be a non-empty symbol -> sector mapping")
        cleaned: dict[Symbol, str] = {}
        for key, sector in raw.items():
            if not isinstance(key, str) or not isinstance(sector, str):
                raise ValueError("leaders keys and values must be strings")
            if not _SLUG_RE.fullmatch(sector):
                raise ValueError(f"sector {sector!r} must be lowercase kebab-case")
            sym = parse_symbol(key)
            if sym in cleaned:
                raise ValueError(f"duplicate canonical symbol in leaders: {sym}")
            cleaned[sym] = sector
        return dict(sorted(cleaned.items()))


class SignalConfig(_Section):
    """Parameters for the pluggable entry/thesis signal strategy."""

    strategy: str = Field(pattern=_SLUG_RE)
    fast_ma_period: int = Field(ge=2, le=250)
    slow_ma_period: int = Field(ge=5, le=500)
    momentum_lookback: int = Field(ge=5, le=500)
    thesis_break_below_slow_ma_pct: Fraction

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.fast_ma_period >= self.slow_ma_period:
            raise ValueError("fast_ma_period must be < slow_ma_period")
        return self


class Allocation(_Section):
    target_stock_exposure: Fraction
    cash_floor: Fraction
    trim_above: Fraction
    """Stock exposure (from appreciation) above which positions are trimmed back to target."""
    refill_below: Fraction
    """Stock exposure below which new entries may refill toward target (signals permitting)."""
    cash_yield_series: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.target_stock_exposure + self.cash_floor != 1:
            raise ValueError("target_stock_exposure + cash_floor must equal 1")
        if not self.refill_below < self.target_stock_exposure <= self.trim_above:
            raise ValueError("require refill_below < target_stock_exposure <= trim_above")
        return self


class Holdings(_Section):
    min_positions: int = Field(ge=1, le=100)
    max_positions: int = Field(ge=1, le=100)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.min_positions > self.max_positions:
            raise ValueError("min_positions must be <= max_positions")
        return self


class Sizing(_Section):
    risk_per_position: Fraction
    """Equity lost if a position's initial stop is hit."""
    max_risk_per_position: Fraction
    """Hard cap on risk at stop, including rounding and gap allowances."""
    min_position_weight: Fraction
    max_position_weight: Fraction

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.risk_per_position > self.max_risk_per_position:
            raise ValueError("risk_per_position must be <= max_risk_per_position")
        if self.min_position_weight > self.max_position_weight:
            raise ValueError("min_position_weight must be <= max_position_weight")
        return self


class Concentration(_Section):
    max_sector_weight: Fraction
    max_names_per_sector: int = Field(ge=1)


class Stops(_Section):
    atr_period: int = Field(ge=2, le=250)
    atr_multiple: PositiveDecimal = Field(le=10)
    time_stop_sessions: int = Field(ge=1)
    thesis_stop: bool


class TakeProfit(_Section):
    stage1_r_multiple: PositiveDecimal
    stage1_fraction: Fraction
    breakeven_after_stage1: bool
    trail_atr_multiple: PositiveDecimal = Field(le=10)
    trail_ma_period: int = Field(ge=2, le=250)


class CircuitBreaker(_Section):
    drawdown_trigger: Fraction
    reduced_stock_exposure: Fraction
    reset_drawdown: Fraction
    reset_on_regime: bool
    rerisk_steps: int = Field(ge=1, le=10)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.reset_drawdown >= self.drawdown_trigger:
            raise ValueError("reset_drawdown must be < drawdown_trigger")
        return self


class Regime(_Section):
    benchmark: Symbol
    ma_period: int = Field(ge=2, le=500)

    @field_validator("benchmark", mode="before")
    @classmethod
    def _canonical(cls, value: object) -> Symbol:
        if not isinstance(value, str):
            raise ValueError("benchmark must be a string ticker")
        return parse_symbol(value)


class BacktestDefaults(_Section):
    """Default evaluation window and cost assumptions for running the profile."""

    evaluation_sessions: int = Field(ge=20, le=5000)
    initial_cash: PositiveDecimal
    slippage_bps: NonNegativeDecimal = Field(le=500)
    commission_per_share: NonNegativeDecimal = Field(le=1)
    min_commission: NonNegativeDecimal = Field(le=50)


class Profile(_Section):
    """A complete, validated strategy profile."""

    profile: ProfileMeta
    universe: Universe
    signal: SignalConfig
    allocation: Allocation
    holdings: Holdings
    sizing: Sizing
    concentration: Concentration
    stops: Stops
    take_profit: TakeProfit
    circuit_breaker: CircuitBreaker
    regime: Regime
    backtest: BacktestDefaults

    @property
    def warmup_sessions(self) -> int:
        """Extra historical sessions needed before ``evaluation_sessions`` so MAs/ATRs are warm."""
        return (
            max(
                self.regime.ma_period,
                self.signal.slow_ma_period,
                self.signal.momentum_lookback,
                self.stops.atr_period + 1,
                self.take_profit.trail_ma_period,
            )
            + 5
        )

    @property
    def required_symbols(self) -> list[Symbol]:
        """All symbols needed by this profile (universe leaders + regime benchmark)."""
        symbols = set(self.universe.leaders.keys())
        symbols.add(self.regime.benchmark)
        return sorted(symbols)

    @model_validator(mode="after")
    def _cross_section(self) -> Self:
        target = self.allocation.target_stock_exposure
        if self.sizing.max_position_weight > target:
            raise ValueError("sizing.max_position_weight must be <= target_stock_exposure")
        if self.concentration.max_sector_weight > target:
            raise ValueError("concentration.max_sector_weight must be <= target_stock_exposure")
        if self.circuit_breaker.reduced_stock_exposure >= target:
            raise ValueError("circuit_breaker.reduced_stock_exposure must be < target")
        if self.holdings.max_positions * self.sizing.min_position_weight > target:
            raise ValueError(
                "max_positions at min_position_weight must fit within target_stock_exposure"
            )
        if len(self.universe.leaders) < self.holdings.min_positions:
            raise ValueError("universe.leaders must contain at least holdings.min_positions names")
        return self
