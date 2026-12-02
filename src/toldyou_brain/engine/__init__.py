"""Layer 6: pure decision engine shared identically by backtesting and live runs."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config import Profile
from toldyou_brain.config.profile import CushionRunnerTakeProfit
from toldyou_brain.contracts import (
    AccountSnapshot,
    IntentReason,
    OrderIntent,
    OrderType,
    PositionRecord,
)
from toldyou_brain.core import Side, Symbol
from toldyou_brain.data import MarketView, decision_timestamps_utc
from toldyou_brain.features import atr, is_regime_bullish, sma
from toldyou_brain.portfolio import SizedEntry, select_entries, size_position
from toldyou_brain.risk import (
    BreakerDecision,
    evaluate_circuit_breaker,
    evaluate_position_risk,
    plan_exposure_reductions,
)
from toldyou_brain.signals import evaluate_signals


class Decision(BaseModel):
    """Complete, deterministic output of one post-close decision pass."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    session_as_of: str
    equity: Decimal
    cash: Decimal
    regime_bullish: bool
    breaker: BreakerDecision
    intents: tuple[OrderIntent, ...]
    surviving_positions: tuple[PositionRecord, ...]
    notes: tuple[str, ...]


def decide(
    view: MarketView,
    account: AccountSnapshot,
    profile: Profile,
    run_id: str | None = None,
) -> Decision:
    """Compute target state and order intents from ``view``, ``account``, and ``profile``."""
    session = view.as_of
    effective_run_id = run_id or f"{session.isoformat()}-{profile.profile.name}"
    created_at, valid_until = decision_timestamps_utc(session)
    strategy_tag = f"{profile.profile.name}/{profile.signal.strategy}"

    mark_prices: dict[Symbol, Decimal] = {}
    for pos in account.positions:
        latest = view.latest_bar(pos.symbol)
        mark_prices[pos.symbol] = latest.close if latest is not None else pos.entry_price

    stock_value = sum(
        (Decimal(p.quantity) * mark_prices[p.symbol] for p in account.positions),
        start=Decimal(0),
    )
    total_equity = account.cash + stock_value

    regime_bullish = is_regime_bullish(view, profile.regime.benchmark, profile.regime.ma_period)
    breaker = evaluate_circuit_breaker(
        total_equity=total_equity,
        prev_hwm=account.equity_high_water_mark,
        was_active=account.breaker_active,
        prev_rerisk_step=account.rerisk_step,
        regime_bullish=regime_bullish,
        allocation=profile.allocation,
        cb=profile.circuit_breaker,
    )

    leaders = sorted(profile.universe.leaders.keys())
    assessments = evaluate_signals(
        view=view,
        symbols=leaders,
        config=profile.signal,
        benchmark=profile.regime.benchmark,
        sectors=profile.universe.leaders,
    )

    intents: list[OrderIntent] = []
    surviving: list[PositionRecord] = []
    notes: list[str] = [breaker.note]
    seq = 1
    tp_cfg = profile.take_profit

    # 1. Per-position stops, thesis stops, staged scale-outs, time stops, and trails.
    for pos in sorted(account.positions, key=lambda p: str(p.symbol)):
        latest_bar = view.latest_bar(pos.symbol)
        if latest_bar is None:
            surviving.append(pos)
            continue
        atr_bars = view.bars(pos.symbol, lookback=profile.stops.atr_period + 1)
        atr_val = atr(atr_bars, profile.stops.atr_period)

        if isinstance(tp_cfg, CushionRunnerTakeProfit):
            swing_bars = view.bars(pos.symbol, lookback=tp_cfg.swing_ma_period)
            runner_bars = view.bars(pos.symbol, lookback=tp_cfg.runner_ma_period)
            trail_ma = sma(swing_bars, tp_cfg.swing_ma_period)
            runner_ma = sma(runner_bars, tp_cfg.runner_ma_period)
        else:
            trail_bars = view.bars(pos.symbol, lookback=tp_cfg.trail_ma_period)
            trail_ma = sma(trail_bars, tp_cfg.trail_ma_period)
            runner_ma = None

        sig = assessments.get(pos.symbol)
        thesis_bad = sig.thesis_invalidated if sig is not None else False

        action = evaluate_position_risk(
            position=pos,
            bar=latest_bar,
            atr_value=atr_val,
            trail_ma_value=trail_ma,
            thesis_invalidated=thesis_bad,
            stops=profile.stops,
            tp=tp_cfg,
            runner_ma_value=runner_ma,
        )
        if action.sell_shares > 0 and action.reason is not None:
            raw_bar = view.latest_bar(pos.symbol, adjusted=False)
            ref_px = raw_bar.close if raw_bar is not None else latest_bar.close
            intents.append(
                OrderIntent(
                    intent_id=f"{effective_run_id}-{pos.symbol}-{seq:03d}",
                    run_id=effective_run_id,
                    session=session,
                    created_at=created_at,
                    valid_until=valid_until,
                    symbol=pos.symbol,
                    side=Side.SELL,
                    quantity=action.sell_shares,
                    order_type=OrderType.MARKET,
                    reference_price=ref_px,
                    reason=action.reason,
                    rationale=action.rationale,
                    strategy=strategy_tag,
                )
            )
            seq += 1
            notes.append(f"{pos.symbol}: SELL {action.sell_shares} ({action.reason.value})")
        if action.updated_position is not None:
            surviving.append(action.updated_position)

    # 2. Portfolio-level reductions (single-name runaway cap, circuit breaker, or >75% trim).
    max_single_wt = (
        tp_cfg.max_single_position_weight if isinstance(tp_cfg, CushionRunnerTakeProfit) else None
    )
    laggards_first = (
        tp_cfg.trim_laggards_first if isinstance(tp_cfg, CushionRunnerTakeProfit) else False
    )

    reductions, kept_positions = plan_exposure_reductions(
        surviving_positions=surviving,
        mark_prices=mark_prices,
        total_equity=total_equity,
        exposure_cap=breaker.exposure_cap,
        breaker_active=breaker.breaker_active,
        allocation=profile.allocation,
        max_single_weight=max_single_wt,
        trim_laggards_first=laggards_first,
    )
    for red in reductions:
        raw_red_bar = view.latest_bar(red.symbol, adjusted=False)
        red_ref_px = raw_red_bar.close if raw_red_bar is not None else mark_prices.get(red.symbol)
        intents.append(
            OrderIntent(
                intent_id=f"{effective_run_id}-{red.symbol}-{seq:03d}",
                run_id=effective_run_id,
                session=session,
                created_at=created_at,
                valid_until=valid_until,
                symbol=red.symbol,
                side=Side.SELL,
                quantity=red.sell_shares,
                order_type=OrderType.MARKET,
                reference_price=red_ref_px,
                reason=red.reason,
                rationale=red.rationale,
                strategy=strategy_tag,
            )
        )
        seq += 1
        notes.append(f"{red.symbol}: SELL {red.sell_shares} ({red.reason.value})")

    # 3. Size and select new entries from eligible universe leaders.
    est_sell_proceeds = sum(
        (
            Decimal(intent.quantity) * mark_prices.get(intent.symbol, Decimal(0))
            for intent in intents
            if intent.side is Side.SELL
        ),
        start=Decimal(0),
    )
    projected_cash = account.cash + est_sell_proceeds

    sized_candidates: list[SizedEntry] = []
    for symbol in leaders:
        sig = assessments.get(symbol)
        if sig is None or not sig.entry_eligible:
            continue
        latest_bar = view.latest_bar(symbol)
        atr_bars = view.bars(symbol, lookback=profile.stops.atr_period + 1)
        atr_val = atr(atr_bars, profile.stops.atr_period)
        if latest_bar is None or atr_val is None:
            continue
        sized = size_position(
            symbol=symbol,
            sector=profile.universe.leaders[symbol],
            equity=total_equity,
            entry_price=latest_bar.close,
            atr_value=atr_val,
            sizing=profile.sizing,
            stops=profile.stops,
            rationale=sig.rationale,
        )
        if sized is not None:
            sized_candidates.append(sized)

    entry_exposure_cap = (
        min(breaker.exposure_cap, tp_cfg.bear_regime_exposure_cap)
        if (not regime_bullish and isinstance(tp_cfg, CushionRunnerTakeProfit))
        else breaker.exposure_cap
    )

    entries = select_entries(
        candidates=sized_candidates,
        assessments=assessments,
        open_positions=kept_positions,
        mark_prices=mark_prices,
        equity=total_equity,
        cash_available=projected_cash,
        exposure_cap=entry_exposure_cap,
        breaker_active=breaker.breaker_active,
        allocation=profile.allocation,
        holdings=profile.holdings,
        concentration=profile.concentration,
    )
    for entry in entries:
        raw_entry_bar = view.latest_bar(entry.symbol, adjusted=False)
        entry_ref_px = raw_entry_bar.close if raw_entry_bar is not None else entry.entry_price
        intents.append(
            OrderIntent(
                intent_id=f"{effective_run_id}-{entry.symbol}-{seq:03d}",
                run_id=effective_run_id,
                session=session,
                created_at=created_at,
                valid_until=valid_until,
                symbol=entry.symbol,
                side=Side.BUY,
                quantity=entry.shares,
                order_type=OrderType.MARKET,
                reference_price=entry_ref_px,
                protective_stop=entry.initial_stop,
                reason=IntentReason.ENTRY,
                rationale=entry.rationale,
                risk_at_stop_pct_equity=entry.risk_pct_equity.quantize(Decimal("0.0001")),
                strategy=strategy_tag,
            )
        )
        seq += 1
        notes.append(
            f"{entry.symbol}: BUY {entry.shares} @ ~{entry.entry_price:.2f} "
            f"(stop {entry.initial_stop:.2f}, risk {entry.risk_pct_equity:.2%})"
        )

    return Decision(
        run_id=effective_run_id,
        session_as_of=session.isoformat(),
        equity=total_equity,
        cash=account.cash,
        regime_bullish=regime_bullish,
        breaker=breaker,
        intents=tuple(intents),
        surviving_positions=tuple(kept_positions),
        notes=tuple(notes),
    )


__all__ = ["Decision", "decide"]
