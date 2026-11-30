"""Layer 6: pure decision engine shared identically by backtesting and live runs."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config import Profile
from toldyou_brain.contracts import (
    AccountSnapshot,
    IntentReason,
    OrderIntent,
    OrderType,
    PositionRecord,
)
from toldyou_brain.core import Side, Symbol
from toldyou_brain.data import MarketView
from toldyou_brain.features import atr, is_regime_bullish, sma
from toldyou_brain.portfolio import SizedEntry, select_entries, size_position
from toldyou_brain.risk import (
    BreakerDecision,
    evaluate_circuit_breaker,
    evaluate_position_risk,
    plan_exposure_reductions,
)
from toldyou_brain.signals import get_strategy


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
    created_at = datetime(session.year, session.month, session.day, 21, 30, tzinfo=UTC)
    valid_until = created_at + timedelta(hours=24)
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
    strategy = get_strategy(profile.signal.strategy)
    assessments = strategy.evaluate(view, leaders, profile.signal)

    intents: list[OrderIntent] = []
    surviving: list[PositionRecord] = []
    notes: list[str] = [breaker.note]
    seq = 1

    # 1. Per-position stops, thesis stops, Stage-1 scale-out, time stops, and Stage-2 trails.
    for pos in sorted(account.positions, key=lambda p: str(p.symbol)):
        latest_bar = view.latest_bar(pos.symbol)
        if latest_bar is None:
            surviving.append(pos)
            continue
        atr_bars = view.bars(pos.symbol, lookback=profile.stops.atr_period + 1)
        trail_bars = view.bars(pos.symbol, lookback=profile.take_profit.trail_ma_period)
        atr_val = atr(atr_bars, profile.stops.atr_period)
        trail_ma = sma(trail_bars, profile.take_profit.trail_ma_period)
        sig = assessments.get(pos.symbol)
        thesis_bad = sig.thesis_invalidated if sig is not None else False

        action = evaluate_position_risk(
            position=pos,
            bar=latest_bar,
            atr_value=atr_val,
            trail_ma_value=trail_ma,
            thesis_invalidated=thesis_bad,
            stops=profile.stops,
            tp=profile.take_profit,
        )
        if action.sell_shares > 0 and action.reason is not None:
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
                    reason=action.reason,
                    rationale=action.rationale,
                    strategy=strategy_tag,
                )
            )
            seq += 1
            notes.append(f"{pos.symbol}: SELL {action.sell_shares} ({action.reason.value})")
        if action.updated_position is not None:
            surviving.append(action.updated_position)

    # 2. Portfolio-level reductions (circuit breaker cap or >75% rebalance trim).
    reductions, kept_positions = plan_exposure_reductions(
        surviving_positions=surviving,
        mark_prices=mark_prices,
        total_equity=total_equity,
        exposure_cap=breaker.exposure_cap,
        breaker_active=breaker.breaker_active,
        allocation=profile.allocation,
    )
    for red in reductions:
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

    entries = select_entries(
        candidates=sized_candidates,
        assessments=assessments,
        open_positions=kept_positions,
        mark_prices=mark_prices,
        equity=total_equity,
        cash_available=projected_cash,
        exposure_cap=breaker.exposure_cap,
        breaker_active=breaker.breaker_active,
        allocation=profile.allocation,
        holdings=profile.holdings,
        concentration=profile.concentration,
    )
    for entry in entries:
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
