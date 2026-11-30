"""Layer 5: stops, staged take-profit state machine, and account-level circuit breaker."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from math import ceil

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config.profile import Allocation, CircuitBreaker, Stops, TakeProfit
from toldyou_brain.contracts import IntentReason, PositionRecord, PositionStage
from toldyou_brain.core import Bar, Rounding, Symbol, round_to_tick


class BreakerDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    equity_high_water_mark: Decimal
    drawdown: Decimal
    breaker_active: bool
    rerisk_step: int
    exposure_cap: Decimal
    note: str


def evaluate_circuit_breaker(
    total_equity: Decimal,
    prev_hwm: Decimal,
    was_active: bool,
    prev_rerisk_step: int,
    regime_bullish: bool,
    allocation: Allocation,
    cb: CircuitBreaker,
) -> BreakerDecision:
    """Update high-water mark, drawdown, and exposure cap under ``CB-1`` and ``CB-2``."""
    hwm = max(prev_hwm, total_equity)
    drawdown = (hwm - total_equity) / hwm if hwm > 0 else Decimal(0)
    target = allocation.target_stock_exposure
    reduced = cb.reduced_stock_exposure

    if drawdown >= cb.drawdown_trigger:
        return BreakerDecision(
            equity_high_water_mark=hwm,
            drawdown=drawdown,
            breaker_active=True,
            rerisk_step=0,
            exposure_cap=reduced,
            note=f"circuit breaker active: drawdown {drawdown:.2%} >= {cb.drawdown_trigger:.2%}",
        )

    if was_active:
        can_recover = drawdown < cb.reset_drawdown or (cb.reset_on_regime and regime_bullish)
        if can_recover:
            next_step = prev_rerisk_step + 1
            if next_step >= cb.rerisk_steps:
                return BreakerDecision(
                    equity_high_water_mark=hwm,
                    drawdown=drawdown,
                    breaker_active=False,
                    rerisk_step=0,
                    exposure_cap=target,
                    note="circuit breaker cleared after staged recovery",
                )
            cap = reduced + (target - reduced) * Decimal(next_step) / Decimal(cb.rerisk_steps)
            return BreakerDecision(
                equity_high_water_mark=hwm,
                drawdown=drawdown,
                breaker_active=True,
                rerisk_step=next_step,
                exposure_cap=cap,
                note=f"circuit breaker recovery step {next_step}/{cb.rerisk_steps} (cap {cap:.1%})",
            )
        return BreakerDecision(
            equity_high_water_mark=hwm,
            drawdown=drawdown,
            breaker_active=True,
            rerisk_step=prev_rerisk_step,
            exposure_cap=reduced,
            note=f"circuit breaker held: drawdown {drawdown:.2%}, regime_bullish={regime_bullish}",
        )

    return BreakerDecision(
        equity_high_water_mark=hwm,
        drawdown=drawdown,
        breaker_active=False,
        rerisk_step=0,
        exposure_cap=target,
        note=f"normal regime (drawdown {drawdown:.2%})",
    )


class PositionAction(BaseModel):
    """Result of evaluating one open position at session close."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: Symbol
    sell_shares: int
    reason: IntentReason | None
    rationale: str
    updated_position: PositionRecord | None


def evaluate_position_risk(
    position: PositionRecord,
    bar: Bar,
    atr_value: Decimal | None,
    trail_ma_value: Decimal | None,
    thesis_invalidated: bool,
    stops: Stops,
    tp: TakeProfit,
) -> PositionAction:
    """Advance ``position`` by one session and check stops, TP-1, time stop, and TP-2 trail."""
    new_high = max(position.highest_close, bar.close)
    held = position.sessions_held + 1

    # 1. Protective stop breached on close (if not already stopped intraday).
    if bar.close <= position.current_stop:
        stop_reason = (
            IntentReason.INITIAL_STOP
            if position.stage is PositionStage.ENTERED
            else (
                IntentReason.BREAKEVEN_STOP
                if position.current_stop <= position.entry_price
                else IntentReason.TRAIL_STOP
            )
        )
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=stop_reason,
            rationale=f"close {bar.close:.2f} <= stop {position.current_stop:.2f}",
            updated_position=None,
        )

    # 2. STOP-2: thesis invalidation.
    if stops.thesis_stop and thesis_invalidated:
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=IntentReason.THESIS_STOP,
            rationale="entry thesis invalidated below slow trend floor",
            updated_position=None,
        )

    # 3. Stage-1 take-profit (TP-1) and Time stop (STOP-3) while in ENTERED stage.
    if position.stage is PositionStage.ENTERED:
        tp1_price = position.entry_price + tp.stage1_r_multiple * position.initial_r
        if bar.close >= tp1_price and position.quantity >= 2:
            sell_qty = max(
                1, min(position.quantity - 1, int(Decimal(position.quantity) * tp.stage1_fraction))
            )
            rem_qty = position.quantity - sell_qty
            new_stop = (
                max(position.current_stop, round_to_tick(position.entry_price, Rounding.DOWN))
                if tp.breakeven_after_stage1
                else position.current_stop
            )
            if atr_value is not None and atr_value > 0:
                raw_trail = new_high - tp.trail_atr_multiple * atr_value
                if raw_trail > new_stop:
                    new_stop = round_to_tick(raw_trail, Rounding.DOWN)
            updated = position.model_copy(
                update={
                    "quantity": rem_qty,
                    "current_stop": new_stop,
                    "stage": PositionStage.SCALED_OUT,
                    "sessions_held": held,
                    "highest_close": new_high,
                }
            )
            return PositionAction(
                symbol=position.symbol,
                sell_shares=sell_qty,
                reason=IntentReason.TAKE_PROFIT_1,
                rationale=(
                    f"reached +{tp.stage1_r_multiple}R ({bar.close:.2f} >= {tp1_price:.2f}); "
                    f"stop -> {new_stop:.2f}"
                ),
                updated_position=updated,
            )

        if held >= stops.time_stop_sessions:
            return PositionAction(
                symbol=position.symbol,
                sell_shares=position.quantity,
                reason=IntentReason.TIME_STOP,
                rationale=f"held {held} sessions without reaching Stage-1 target",
                updated_position=None,
            )

        updated_entered = position.model_copy(
            update={"sessions_held": held, "highest_close": new_high}
        )
        return PositionAction(
            symbol=position.symbol,
            sell_shares=0,
            reason=None,
            rationale="hold (stage=entered)",
            updated_position=updated_entered,
        )

    # 4. Stage-2 trailing stop (TP-2) for SCALED_OUT positions.
    next_stop = position.current_stop
    if atr_value is not None and atr_value > 0:
        raw_trail = new_high - tp.trail_atr_multiple * atr_value
        if raw_trail > next_stop:
            next_stop = round_to_tick(raw_trail, Rounding.DOWN)

    if bar.close <= next_stop:
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=IntentReason.TRAIL_STOP,
            rationale=f"close {bar.close:.2f} hit trailing stop {next_stop:.2f}",
            updated_position=None,
        )
    if trail_ma_value is not None and bar.close < trail_ma_value:
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=IntentReason.TRAIL_STOP,
            rationale=(
                f"close {bar.close:.2f} closed below {tp.trail_ma_period}d MA {trail_ma_value:.2f}"
            ),
            updated_position=None,
        )

    updated_scaled = position.model_copy(
        update={
            "current_stop": next_stop,
            "sessions_held": held,
            "highest_close": new_high,
        }
    )
    return PositionAction(
        symbol=position.symbol,
        sell_shares=0,
        reason=None,
        rationale=f"hold (stage=scaled_out, stop={next_stop:.2f})",
        updated_position=updated_scaled,
    )


class ReductionOrder(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: Symbol
    sell_shares: int
    reason: IntentReason
    rationale: str


def plan_exposure_reductions(
    surviving_positions: Sequence[PositionRecord],
    mark_prices: Mapping[Symbol, Decimal],
    total_equity: Decimal,
    exposure_cap: Decimal,
    breaker_active: bool,
    allocation: Allocation,
) -> tuple[list[ReductionOrder], list[PositionRecord]]:
    """Enforce ``CB-1`` (35% cap weakest-first) and ``ALLOC-2`` (>75% winners trimmed to 70%)."""
    if total_equity <= 0 or not surviving_positions:
        return [], list(surviving_positions)

    stock_value = sum(
        (Decimal(p.quantity) * mark_prices[p.symbol] for p in surviving_positions),
        start=Decimal(0),
    )

    if breaker_active:
        cap_value = total_equity * exposure_cap
        if stock_value <= cap_value:
            return [], list(surviving_positions)
        excess = stock_value - cap_value
        # Cut weakest performers first; deterministic tie-break by symbol.
        ordered = sorted(
            surviving_positions,
            key=lambda p: ((mark_prices[p.symbol] - p.entry_price) / p.entry_price, str(p.symbol)),
        )
        reason = IntentReason.CIRCUIT_BREAKER
        label = f"circuit breaker exposure cap {exposure_cap:.0%}"
    else:
        if stock_value <= total_equity * allocation.trim_above:
            return [], list(surviving_positions)
        excess = stock_value - (total_equity * allocation.target_stock_exposure)
        # Trim largest gainers first; deterministic tie-break by symbol.
        ordered = sorted(
            surviving_positions,
            key=lambda p: (-(mark_prices[p.symbol] - p.entry_price) / p.entry_price, str(p.symbol)),
        )
        reason = IntentReason.REBALANCE_TRIM
        label = (
            f"rebalance trim from >{allocation.trim_above:.0%} "
            f"to {allocation.target_stock_exposure:.0%}"
        )

    orders: list[ReductionOrder] = []
    remaining_map: dict[Symbol, PositionRecord] = {p.symbol: p for p in surviving_positions}

    for pos in ordered:
        if excess <= 0:
            break
        px = mark_prices[pos.symbol]
        needed_shares = min(pos.quantity, ceil(excess / px))
        if needed_shares <= 0:
            continue
        orders.append(
            ReductionOrder(
                symbol=pos.symbol,
                sell_shares=needed_shares,
                reason=reason,
                rationale=label,
            )
        )
        excess -= Decimal(needed_shares) * px
        left = pos.quantity - needed_shares
        if left > 0:
            remaining_map[pos.symbol] = pos.model_copy(update={"quantity": left})
        else:
            del remaining_map[pos.symbol]

    kept = [remaining_map[p.symbol] for p in surviving_positions if p.symbol in remaining_map]
    return orders, kept


__all__ = [
    "BreakerDecision",
    "PositionAction",
    "ReductionOrder",
    "evaluate_circuit_breaker",
    "evaluate_position_risk",
    "plan_exposure_reductions",
]
