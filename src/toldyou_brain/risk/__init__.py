"""Layer 5: stops, cushion-scaled 3-tranche exits, and account-level circuit breaker."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from math import ceil

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config.profile import (
    Allocation,
    CircuitBreaker,
    CushionRunnerTakeProfit,
    Stops,
    TakeProfit,
    TwoStageTakeProfit,
)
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


def _eval_two_stage(
    position: PositionRecord,
    bar: Bar,
    new_high: Decimal,
    held: int,
    atr_value: Decimal | None,
    trail_ma_value: Decimal | None,
    thesis_invalidated: bool,
    stops: Stops,
    tp: TwoStageTakeProfit,
) -> PositionAction:
    if stops.thesis_stop and thesis_invalidated:
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=IntentReason.THESIS_STOP,
            rationale="entry thesis invalidated below slow trend floor",
            updated_position=None,
        )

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

        return PositionAction(
            symbol=position.symbol,
            sell_shares=0,
            reason=None,
            rationale="hold (stage=entered)",
            updated_position=position.model_copy(
                update={"sessions_held": held, "highest_close": new_high}
            ),
        )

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

    return PositionAction(
        symbol=position.symbol,
        sell_shares=0,
        reason=None,
        rationale=f"hold (stage=scaled_out, stop={next_stop:.2f})",
        updated_position=position.model_copy(
            update={"current_stop": next_stop, "sessions_held": held, "highest_close": new_high}
        ),
    )


def _runner_stops(
    position: PositionRecord,
    new_high: Decimal,
    atr_value: Decimal | None,
    tp: CushionRunnerTakeProfit,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return ``(close_trail, hard_catastrophe_stop, peak_gain_pct)`` for a ``RUNNER``."""
    entry = position.entry_price
    peak_gain_pct = (new_high - entry) / entry
    atr_mult = (
        tp.high_cushion_atr_multiple
        if peak_gain_pct >= tp.high_cushion_gain_pct
        else tp.base_runner_atr_multiple
    )
    profit_floor = (
        entry + tp.profit_lock_floor_ratio * (new_high - entry)
        if peak_gain_pct >= Decimal("0.20")
        else entry
    )
    atr_trail = (
        (new_high - atr_mult * atr_value)
        if (atr_value is not None and atr_value > 0)
        else profit_floor
    )
    close_trail = round_to_tick(max(entry, profit_floor, atr_trail), Rounding.DOWN)
    cat_raw = close_trail * (Decimal(1) - tp.catastrophe_buffer_pct)
    hard_stop = max(
        position.current_stop,
        round_to_tick(entry, Rounding.DOWN),
        round_to_tick(cat_raw, Rounding.DOWN),
    )
    return close_trail, hard_stop, peak_gain_pct


def _eval_cushion_runner(
    position: PositionRecord,
    bar: Bar,
    new_high: Decimal,
    held: int,
    atr_value: Decimal | None,
    swing_ma_value: Decimal | None,
    runner_ma_value: Decimal | None,
    thesis_invalidated: bool,
    stops: Stops,
    tp: CushionRunnerTakeProfit,
) -> PositionAction:
    entry = position.entry_price
    breakeven = round_to_tick(entry, Rounding.DOWN)

    # Phase 1: ENTERED (principal at risk — tight discipline).
    if position.stage is PositionStage.ENTERED:
        if stops.thesis_stop and thesis_invalidated:
            return PositionAction(
                symbol=position.symbol,
                sell_shares=position.quantity,
                reason=IntentReason.THESIS_STOP,
                rationale="entry thesis invalidated before Stage-1 cushion",
                updated_position=None,
            )

        tp1_price = entry + tp.stage1_r_multiple * position.initial_r
        if bar.close >= tp1_price and position.quantity >= 2:
            sell_qty = max(
                1, min(position.quantity - 1, int(Decimal(position.quantity) * tp.stage1_fraction))
            )
            rem_qty = position.quantity - sell_qty
            new_stop = max(position.current_stop, breakeven)
            return PositionAction(
                symbol=position.symbol,
                sell_shares=sell_qty,
                reason=IntentReason.TAKE_PROFIT_1,
                rationale=(
                    f"Tranche-1 +{tp.stage1_r_multiple}R ({bar.close:.2f} >= {tp1_price:.2f}); "
                    f"hard stop -> breakeven {new_stop:.2f}"
                ),
                updated_position=position.model_copy(
                    update={
                        "quantity": rem_qty,
                        "current_stop": new_stop,
                        "stage": PositionStage.SCALED_OUT,
                        "sessions_held": held,
                        "highest_close": new_high,
                    }
                ),
            )

        if held >= stops.time_stop_sessions:
            return PositionAction(
                symbol=position.symbol,
                sell_shares=position.quantity,
                reason=IntentReason.TIME_STOP,
                rationale=f"held {held} sessions without reaching Stage-1 target",
                updated_position=None,
            )

        return PositionAction(
            symbol=position.symbol,
            sell_shares=0,
            reason=None,
            rationale="hold (stage=entered)",
            updated_position=position.model_copy(
                update={"sessions_held": held, "highest_close": new_high}
            ),
        )

    # Phase 2: SCALED_OUT (building swing cushion; promote core shares to RUNNER).
    if position.stage is PositionStage.SCALED_OUT:
        tp2_price = entry + tp.stage2_r_multiple * position.initial_r
        above_runner_trend = runner_ma_value is None or bar.close >= runner_ma_value
        dip_after_2r = (
            new_high >= entry + Decimal(2) * position.initial_r
            and swing_ma_value is not None
            and bar.close < swing_ma_value
            and above_runner_trend
            and bar.close > entry
        )

        if (bar.close >= tp2_price or dip_after_2r) and position.quantity >= 2:
            sell_qty = max(
                1, min(position.quantity - 1, int(Decimal(position.quantity) * tp.stage2_fraction))
            )
            rem_qty = position.quantity - sell_qty
            _c_trail, hard_stop, _pg = _runner_stops(position, new_high, atr_value, tp)
            return PositionAction(
                symbol=position.symbol,
                sell_shares=sell_qty,
                reason=IntentReason.TAKE_PROFIT_2,
                rationale=(
                    f"Tranche-2 swing harvest at {bar.close:.2f}; "
                    f"promoting {rem_qty} shares to long-term RUNNER (hard stop {hard_stop:.2f})"
                ),
                updated_position=position.model_copy(
                    update={
                        "quantity": rem_qty,
                        "current_stop": hard_stop,
                        "stage": PositionStage.RUNNER,
                        "sessions_held": held,
                        "highest_close": new_high,
                    }
                ),
            )

        swing_trail = breakeven
        if atr_value is not None and atr_value > 0:
            swing_trail = max(
                breakeven,
                round_to_tick(new_high - tp.swing_atr_multiple * atr_value, Rounding.DOWN),
            )
        if bar.close <= swing_trail or (swing_ma_value is not None and bar.close < swing_ma_value):
            return PositionAction(
                symbol=position.symbol,
                sell_shares=position.quantity,
                reason=IntentReason.TRAIL_STOP,
                rationale=f"swing close {bar.close:.2f} broke swing support",
                updated_position=None,
            )

        hard_swing = max(
            position.current_stop,
            breakeven,
            round_to_tick(swing_trail * (Decimal(1) - tp.catastrophe_buffer_pct), Rounding.DOWN),
        )
        return PositionAction(
            symbol=position.symbol,
            sell_shares=0,
            reason=None,
            rationale=f"hold (stage=scaled_out, hard_stop={hard_swing:.2f})",
            updated_position=position.model_copy(
                update={
                    "current_stop": hard_swing,
                    "sessions_held": held,
                    "highest_close": new_high,
                }
            ),
        )

    # Phase 3: RUNNER (house-money bull-market trend rider; giveback scales with PnL cushion).
    close_trail, hard_stop, peak_gain = _runner_stops(position, new_high, atr_value, tp)
    if bar.close <= close_trail:
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=IntentReason.TRAIL_STOP,
            rationale=(
                f"runner close {bar.close:.2f} <= cushion trail {close_trail:.2f} "
                f"(peak gain +{peak_gain:.1%})"
            ),
            updated_position=None,
        )
    if runner_ma_value is not None and bar.close < runner_ma_value:
        return PositionAction(
            symbol=position.symbol,
            sell_shares=position.quantity,
            reason=IntentReason.TRAIL_STOP,
            rationale=(
                f"runner close {bar.close:.2f} broke structural "
                f"{tp.runner_ma_period}d MA {runner_ma_value:.2f} (peak gain +{peak_gain:.1%})"
            ),
            updated_position=None,
        )

    return PositionAction(
        symbol=position.symbol,
        sell_shares=0,
        reason=None,
        rationale=(
            f"hold RUNNER (peak +{peak_gain:.1%}, close_trail={close_trail:.2f}, "
            f"hard_stop={hard_stop:.2f})"
        ),
        updated_position=position.model_copy(
            update={"current_stop": hard_stop, "sessions_held": held, "highest_close": new_high}
        ),
    )


def evaluate_position_risk(
    position: PositionRecord,
    bar: Bar,
    atr_value: Decimal | None,
    trail_ma_value: Decimal | None,
    thesis_invalidated: bool,
    stops: Stops,
    tp: TakeProfit,
    runner_ma_value: Decimal | None = None,
) -> PositionAction:
    """Advance ``position`` by one session and check stops, scale-outs, and trailing exits."""
    new_high = max(position.highest_close, bar.close)
    held = position.sessions_held + 1

    # Hard protective stop breached on close.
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

    if isinstance(tp, CushionRunnerTakeProfit):
        return _eval_cushion_runner(
            position=position,
            bar=bar,
            new_high=new_high,
            held=held,
            atr_value=atr_value,
            swing_ma_value=trail_ma_value,
            runner_ma_value=runner_ma_value,
            thesis_invalidated=thesis_invalidated,
            stops=stops,
            tp=tp,
        )

    return _eval_two_stage(
        position=position,
        bar=bar,
        new_high=new_high,
        held=held,
        atr_value=atr_value,
        trail_ma_value=trail_ma_value,
        thesis_invalidated=thesis_invalidated,
        stops=stops,
        tp=tp,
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
    max_single_weight: Decimal | None = None,
    trim_laggards_first: bool = False,
) -> tuple[list[ReductionOrder], list[PositionRecord]]:
    """Enforce ``CB-1``, runaway single-position cap, and ``ALLOC-2`` portfolio trim."""
    if total_equity <= 0 or not surviving_positions:
        return [], list(surviving_positions)

    orders: list[ReductionOrder] = []
    remaining_map: dict[Symbol, PositionRecord] = {p.symbol: p for p in surviving_positions}

    # 1. Single-stock overnight liquidation guard: skim any runaway position > max_single_weight.
    if not breaker_active and max_single_weight is not None:
        max_val = total_equity * max_single_weight
        target_val = max_val * Decimal("0.80")
        for pos in sorted(surviving_positions, key=lambda p: str(p.symbol)):
            px = mark_prices[pos.symbol]
            pos_val = Decimal(pos.quantity) * px
            if pos_val > max_val and pos.quantity >= 2:
                skim_shares = min(pos.quantity - 1, ceil((pos_val - target_val) / px))
                if skim_shares > 0:
                    orders.append(
                        ReductionOrder(
                            symbol=pos.symbol,
                            sell_shares=skim_shares,
                            reason=IntentReason.REBALANCE_TRIM,
                            rationale=(
                                f"single-stock runaway cap >{max_single_weight:.0%} of equity"
                            ),
                        )
                    )
                    remaining_map[pos.symbol] = pos.model_copy(
                        update={"quantity": pos.quantity - skim_shares}
                    )

    active_positions = [
        remaining_map[p.symbol] for p in surviving_positions if p.symbol in remaining_map
    ]
    stock_value = sum(
        (Decimal(p.quantity) * mark_prices[p.symbol] for p in active_positions),
        start=Decimal(0),
    )

    if breaker_active:
        cap_value = total_equity * exposure_cap
        if stock_value <= cap_value:
            return orders, active_positions
        excess = stock_value - cap_value
        ordered = sorted(
            active_positions,
            key=lambda p: ((mark_prices[p.symbol] - p.entry_price) / p.entry_price, str(p.symbol)),
        )
        reason = IntentReason.CIRCUIT_BREAKER
        label = f"circuit breaker exposure cap {exposure_cap:.0%}"
    else:
        if stock_value <= total_equity * allocation.trim_above:
            return orders, active_positions
        excess = stock_value - (total_equity * allocation.target_stock_exposure)
        sign = Decimal(1) if trim_laggards_first else Decimal(-1)
        ordered = sorted(
            active_positions,
            key=lambda p: (
                sign * (mark_prices[p.symbol] - p.entry_price) / p.entry_price,
                str(p.symbol),
            ),
        )
        reason = IntentReason.REBALANCE_TRIM
        mode_str = "laggards-first" if trim_laggards_first else "winners-first"
        label = (
            f"rebalance trim ({mode_str}) from >{allocation.trim_above:.0%} "
            f"to {allocation.target_stock_exposure:.0%}"
        )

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
