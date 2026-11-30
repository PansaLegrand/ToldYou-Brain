"""Layer 4: equal-risk position sizing, concentration checks, and candidate selection."""

from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config.profile import Allocation, Concentration, Holdings, Sizing, Stops
from toldyou_brain.contracts import PositionRecord
from toldyou_brain.core import PENNY, Rounding, Symbol, floor_shares, round_to_tick
from toldyou_brain.signals import SignalAssessment


class SizedEntry(BaseModel):
    """A candidate new position sized to obey risk and weight limits."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: Symbol
    sector: str
    shares: int
    entry_price: Decimal
    initial_stop: Decimal
    notional: Decimal
    weight: Decimal
    risk_pct_equity: Decimal
    rationale: str


def size_position(
    symbol: Symbol,
    sector: str,
    equity: Decimal,
    entry_price: Decimal,
    atr_value: Decimal,
    sizing: Sizing,
    stops: Stops,
    rationale: str = "entry",
) -> SizedEntry | None:
    """Compute whole-share position size for ``symbol`` under ``SIZE-1..3`` and ``STOP-1``.

    Returns ``None`` if the stop would be non-positive, wider than ``min_position_weight``
    permits, or if less than 1 whole share fits.
    """
    if equity <= 0 or entry_price <= 0 or atr_value <= 0:
        return None

    raw_stop = entry_price - stops.atr_multiple * atr_value
    if raw_stop < PENNY:
        return None

    initial_stop = round_to_tick(raw_stop, Rounding.DOWN)
    if initial_stop >= entry_price:
        return None

    stop_distance = entry_price - initial_stop
    stop_pct = stop_distance / entry_price
    raw_weight = sizing.risk_per_position / stop_pct

    # SIZE-3: if the stop is so wide that equal-risk weight falls below min_position_weight, skip.
    if raw_weight < sizing.min_position_weight:
        return None

    target_weight = min(raw_weight, sizing.max_position_weight)
    max_risk_shares = floor_shares(equity * sizing.max_risk_per_position, stop_distance)
    target_shares = floor_shares(equity * target_weight, entry_price)
    shares = min(target_shares, max_risk_shares)
    if shares <= 0:
        return None

    notional = Decimal(shares) * entry_price
    weight = notional / equity
    risk_pct = (Decimal(shares) * stop_distance) / equity

    return SizedEntry(
        symbol=symbol,
        sector=sector,
        shares=shares,
        entry_price=entry_price,
        initial_stop=initial_stop,
        notional=notional,
        weight=weight,
        risk_pct_equity=risk_pct,
        rationale=rationale,
    )


def select_entries(
    candidates: Sequence[SizedEntry],
    assessments: Mapping[Symbol, SignalAssessment],
    open_positions: Sequence[PositionRecord],
    mark_prices: Mapping[Symbol, Decimal],
    equity: Decimal,
    cash_available: Decimal,
    exposure_cap: Decimal,
    breaker_active: bool,
    allocation: Allocation,
    holdings: Holdings,
    concentration: Concentration,
) -> list[SizedEntry]:
    """Select ranked new entries respecting ``ALLOC``, ``HOLD``, and ``CONC`` constraints."""
    if breaker_active or equity <= 0:
        return []

    held_symbols = {pos.symbol for pos in open_positions}
    current_stock_value = sum(
        (
            Decimal(pos.quantity) * mark_prices.get(pos.symbol, pos.entry_price)
            for pos in open_positions
        ),
        start=Decimal(0),
    )
    current_exposure = current_stock_value / equity

    # ALLOC-3: if we already satisfy min_positions and exposure is inside the [refill_below, cap]
    # band, do not churn tiny top-ups; refill once exposure is below refill_below or slots are open.
    if (
        len(open_positions) >= holdings.min_positions
        and current_exposure >= allocation.refill_below
    ):
        return []

    sector_counts: Counter[str] = Counter(pos.sector for pos in open_positions)
    sector_notional: dict[str, Decimal] = {}
    for pos in open_positions:
        px = mark_prices.get(pos.symbol, pos.entry_price)
        sector_notional[pos.sector] = sector_notional.get(pos.sector, Decimal(0)) + (
            Decimal(pos.quantity) * px
        )

    max_stock_notional = equity * exposure_cap
    min_cash_reserve = equity * allocation.cash_floor
    spendable_cash = max(Decimal(0), cash_available - min_cash_reserve)
    remaining_exposure_budget = max(Decimal(0), max_stock_notional - current_stock_value)
    remaining_budget = min(spendable_cash, remaining_exposure_budget)

    # Sort by descending signal score, breaking ties deterministically by symbol.
    ranked = sorted(
        (
            cand
            for cand in candidates
            if cand.symbol not in held_symbols
            and assessments.get(cand.symbol) is not None
            and assessments[cand.symbol].entry_eligible
        ),
        key=lambda c: (-assessments[c.symbol].score, str(c.symbol)),
    )

    chosen: list[SizedEntry] = []
    open_count = len(open_positions)
    max_sector_notional = equity * concentration.max_sector_weight

    for cand in ranked:
        if open_count >= holdings.max_positions:
            break
        if sector_counts[cand.sector] >= concentration.max_names_per_sector:
            continue
        sec_used = sector_notional.get(cand.sector, Decimal(0))
        if sec_used + cand.notional > max_sector_notional:
            continue
        if cand.notional > remaining_budget:
            continue

        chosen.append(cand)
        open_count += 1
        sector_counts[cand.sector] += 1
        sector_notional[cand.sector] = sec_used + cand.notional
        remaining_budget -= cand.notional

    return chosen


__all__ = ["SizedEntry", "select_entries", "size_position"]
