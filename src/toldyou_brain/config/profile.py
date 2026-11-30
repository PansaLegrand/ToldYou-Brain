"""Strict schema for strategy profiles (``profiles/*.toml``).

Every field documented here must also be explained in ``docs/strategy/<name>/spec.md``.
Unknown keys are rejected so a typo can never silently fall back to a default.
"""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from toldyou_brain.core import parse_symbol

Fraction = Annotated[Decimal, Field(gt=0, lt=1)]
"""A ratio strictly between 0 and 1, e.g. 0.70 for 70%."""

PositiveDecimal = Annotated[Decimal, Field(gt=0)]


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProfileStatus(StrEnum):
    """Lifecycle stage. Promotion rules: docs/backtesting.md section 7."""

    RESEARCH = "research"
    PAPER = "paper"
    LIVE = "live"


class ProfileMeta(_Section):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    version: str = Field(pattern=r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
    status: ProfileStatus
    description: str = Field(min_length=1)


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
    benchmark: str
    ma_period: int = Field(ge=2, le=500)

    @field_validator("benchmark")
    @classmethod
    def _canonical(cls, value: str) -> str:
        return parse_symbol(value)


class Profile(_Section):
    """A complete, validated strategy profile."""

    profile: ProfileMeta
    allocation: Allocation
    holdings: Holdings
    sizing: Sizing
    concentration: Concentration
    stops: Stops
    take_profit: TakeProfit
    circuit_breaker: CircuitBreaker
    regime: Regime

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
        return self
