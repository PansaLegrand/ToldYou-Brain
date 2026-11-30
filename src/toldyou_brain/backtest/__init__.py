"""Layer 7: event-driven daily backtester wrapping ``engine.decide()``."""

import json
from decimal import Decimal
from pathlib import Path

import polars as pl

from toldyou_brain.config import Profile, fingerprint
from toldyou_brain.contracts import (
    AccountSnapshot,
    BacktestResult,
    ClosedSlice,
    EquityPoint,
    IntentReason,
    OrderIntent,
    PositionRecord,
    PositionStage,
    TradeFill,
)
from toldyou_brain.core import (
    PENNY,
    DataQualityError,
    Rounding,
    Side,
    Symbol,
    floor_shares,
    round_to_tick,
)
from toldyou_brain.data import LoadedSnapshot, MarketHistory
from toldyou_brain.engine import Decision, decide

_BPS_DIVISOR = Decimal(10_000)
_TRADING_DAYS_PER_YEAR = Decimal(252)


def _commission(shares: int, per_share: Decimal, minimum: Decimal) -> Decimal:
    if shares <= 0 or (per_share == 0 and minimum == 0):
        return Decimal(0)
    return max(minimum, (Decimal(shares) * per_share).quantize(Decimal("0.0001")))


def _buy_fill_price(raw_price: Decimal, slippage_bps: Decimal) -> Decimal:
    slipped = raw_price * (Decimal(1) + slippage_bps / _BPS_DIVISOR)
    return round_to_tick(slipped, Rounding.UP)


def _sell_fill_price(raw_price: Decimal, slippage_bps: Decimal) -> Decimal:
    slipped = raw_price * (Decimal(1) - slippage_bps / _BPS_DIVISOR)
    return round_to_tick(max(PENNY, slipped), Rounding.DOWN)


def run_backtest(
    snapshot: LoadedSnapshot,
    profile: Profile,
    data_dir: Path,
    evaluation_sessions: int | None = None,
) -> BacktestResult:
    """Run an event-driven daily simulation over ``evaluation_sessions`` of ``snapshot``."""
    history = MarketHistory(snapshot.bars, snapshot.rates)
    all_sessions = history.sessions
    eval_len = evaluation_sessions or profile.backtest.evaluation_sessions
    if len(all_sessions) < eval_len:
        raise DataQualityError(
            f"snapshot has {len(all_sessions)} sessions, fewer than evaluation window {eval_len}"
        )

    sim_sessions = all_sessions[-eval_len:]
    prof_fp = fingerprint(profile)
    short_fp = prof_fp.removeprefix("sha256:")[:10]
    run_id = (
        f"bt-{profile.profile.name}-{sim_sessions[0].strftime('%Y%m%d')}"
        f"-{sim_sessions[-1].strftime('%Y%m%d')}-{short_fp}"
    )
    run_dir = data_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    bt = profile.backtest
    cash = bt.initial_cash
    hwm = bt.initial_cash
    breaker_active = False
    rerisk_step = 0
    positions: dict[Symbol, PositionRecord] = {}
    queued_decision: Decision | None = None

    equity_curve: list[EquityPoint] = []
    fills: list[TradeFill] = []
    closed_slices: list[ClosedSlice] = []
    decision_lines: list[str] = []

    for session in sim_sessions:
        view = history.view(as_of=session)
        regime_now = queued_decision.regime_bullish if queued_decision is not None else False

        # 1. Execute queued orders from prior close at today's open (sells first, then buys).
        if queued_decision is not None:
            sell_intents = [i for i in queued_decision.intents if i.side is Side.SELL]
            buy_intents = [i for i in queued_decision.intents if i.side is Side.BUY]
            surviving_meta = {p.symbol: p for p in queued_decision.surviving_positions}

            for intent in sell_intents:
                pos = positions.get(intent.symbol)
                bar = history.bar_on(intent.symbol, session)
                if pos is None or bar is None:
                    continue
                qty = min(pos.quantity, intent.quantity)
                if qty <= 0:
                    continue
                fill_px = _sell_fill_price(bar.open, bt.slippage_bps)
                comm = _commission(qty, bt.commission_per_share, bt.min_commission)
                proceeds = Decimal(qty) * fill_px - comm
                cash += proceeds

                gross_cost = Decimal(qty) * pos.entry_price
                net_pnl = proceeds - gross_cost
                ret_pct = net_pnl / gross_cost
                fills.append(
                    TradeFill(
                        session=session,
                        symbol=pos.symbol,
                        side=Side.SELL,
                        quantity=qty,
                        fill_price=fill_px,
                        commission=comm,
                        reason=intent.reason,
                        realized_pnl=net_pnl.quantize(Decimal("0.01")),
                        return_pct=ret_pct.quantize(Decimal("0.0001")),
                    )
                )
                closed_slices.append(
                    ClosedSlice(
                        symbol=pos.symbol,
                        entry_session=pos.entry_session,
                        exit_session=session,
                        quantity=qty,
                        entry_price=pos.entry_price,
                        exit_price=fill_px,
                        net_pnl=net_pnl,
                        return_pct=ret_pct,
                        reason=intent.reason,
                        regime_bullish_at_exit=regime_now,
                    )
                )

                rem = pos.quantity - qty
                if rem <= 0:
                    del positions[pos.symbol]
                elif pos.symbol in surviving_meta:
                    positions[pos.symbol] = surviving_meta[pos.symbol].model_copy(
                        update={"quantity": rem}
                    )
                else:
                    positions[pos.symbol] = pos.model_copy(update={"quantity": rem})

            # Carry forward updated stops/stages for held positions that had no sell intent.
            for sym, meta in surviving_meta.items():
                if sym in positions:
                    positions[sym] = meta.model_copy(update={"quantity": positions[sym].quantity})

            for intent in buy_intents:
                if intent.symbol in positions:
                    continue
                bar = history.bar_on(intent.symbol, session)
                if bar is None:
                    continue
                fill_px = _buy_fill_price(bar.open, bt.slippage_bps)
                # Respect cash floor on gap-ups so cash never dips below 30% of current HWM/cash.
                est_equity = cash + sum(
                    (
                        Decimal(p.quantity) * (history.bar_on(p.symbol, session) or bar).open
                        for p in positions.values()
                    ),
                    start=Decimal(0),
                )
                min_cash = est_equity * profile.allocation.cash_floor
                spendable = max(Decimal(0), cash - min_cash - bt.min_commission)
                affordable = floor_shares(spendable, fill_px + bt.commission_per_share)
                qty = min(intent.quantity, affordable)
                if qty <= 0:
                    continue
                comm = _commission(qty, bt.commission_per_share, bt.min_commission)
                total_cost = Decimal(qty) * fill_px + comm
                if total_cost > cash:
                    continue
                cash -= total_cost

                ref_close_bars = view.bars(intent.symbol, lookback=2)
                prev_close = ref_close_bars[-2].close if len(ref_close_bars) >= 2 else fill_px
                planned_stop = intent.protective_stop or (fill_px * Decimal("0.90"))
                stop_dist = max(PENNY, prev_close - planned_stop)
                raw_stop = max(PENNY, fill_px - stop_dist)
                init_stop = round_to_tick(raw_stop, Rounding.DOWN)
                if init_stop >= fill_px:
                    init_stop = round_to_tick(fill_px * Decimal("0.92"), Rounding.DOWN)

                positions[intent.symbol] = PositionRecord(
                    symbol=intent.symbol,
                    sector=profile.universe.leaders[intent.symbol],
                    quantity=qty,
                    entry_price=fill_px,
                    entry_session=session,
                    initial_stop=init_stop,
                    current_stop=init_stop,
                    stage=PositionStage.ENTERED,
                    sessions_held=0,
                    highest_close=fill_px,
                )
                fills.append(
                    TradeFill(
                        session=session,
                        symbol=intent.symbol,
                        side=Side.BUY,
                        quantity=qty,
                        fill_price=fill_px,
                        commission=comm,
                        reason=IntentReason.ENTRY,
                    )
                )

        # 2. Intraday protective stop sweep (STOP-4: gap-through fills at open, not stop).
        for sym in sorted(positions.keys()):
            pos = positions[sym]
            bar = history.bar_on(sym, session)
            if bar is None or bar.low > pos.current_stop:
                continue
            # Do not gap-fill at open on the exact session the position entered at open.
            entered_today = pos.entry_session == session
            raw_exit = (
                bar.open
                if (not entered_today and bar.open < pos.current_stop)
                else pos.current_stop
            )
            fill_px = _sell_fill_price(raw_exit, bt.slippage_bps)
            comm = _commission(pos.quantity, bt.commission_per_share, bt.min_commission)
            proceeds = Decimal(pos.quantity) * fill_px - comm
            cash += proceeds

            gross_cost = Decimal(pos.quantity) * pos.entry_price
            net_pnl = proceeds - gross_cost
            ret_pct = net_pnl / gross_cost
            stop_reason = (
                IntentReason.INITIAL_STOP
                if pos.stage is PositionStage.ENTERED
                else (
                    IntentReason.BREAKEVEN_STOP
                    if pos.current_stop <= pos.entry_price
                    else IntentReason.TRAIL_STOP
                )
            )
            fills.append(
                TradeFill(
                    session=session,
                    symbol=sym,
                    side=Side.SELL,
                    quantity=pos.quantity,
                    fill_price=fill_px,
                    commission=comm,
                    reason=stop_reason,
                    realized_pnl=net_pnl.quantize(Decimal("0.01")),
                    return_pct=ret_pct.quantize(Decimal("0.0001")),
                )
            )
            closed_slices.append(
                ClosedSlice(
                    symbol=sym,
                    entry_session=pos.entry_session,
                    exit_session=session,
                    quantity=pos.quantity,
                    entry_price=pos.entry_price,
                    exit_price=fill_px,
                    net_pnl=net_pnl,
                    return_pct=ret_pct,
                    reason=stop_reason,
                    regime_bullish_at_exit=regime_now,
                )
            )
            del positions[sym]

        # 3. Close: accrue daily T-bill yield on uninvested cash and mark portfolio to close.
        daily_rate = view.cash_rate() / _TRADING_DAYS_PER_YEAR
        cash = (cash * (Decimal(1) + daily_rate)).quantize(Decimal("0.0001"))

        stock_val = Decimal(0)
        for pos in positions.values():
            bar = history.bar_on(pos.symbol, session)
            px = bar.close if bar is not None else pos.entry_price
            stock_val += Decimal(pos.quantity) * px
        total_eq = (cash + stock_val).quantize(Decimal("0.01"))

        # 4. Post-close: invoke the shared pure decision engine.
        account_snap = AccountSnapshot(
            as_of=session,
            cash=cash.quantize(Decimal("0.01")),
            equity_high_water_mark=max(hwm, total_eq),
            breaker_active=breaker_active,
            rerisk_step=rerisk_step,
            positions=tuple(sorted(positions.values(), key=lambda p: str(p.symbol))),
        )
        decision = decide(
            view=view,
            account=account_snap,
            profile=profile,
            run_id=f"{run_id}-{session.isoformat()}",
        )
        hwm = decision.breaker.equity_high_water_mark
        breaker_active = decision.breaker.breaker_active
        rerisk_step = decision.breaker.rerisk_step
        queued_decision = decision

        bench_bar = view.latest_bar(profile.regime.benchmark)
        bench_close = bench_bar.close if bench_bar is not None else Decimal(1)
        exposure = (
            (stock_val / total_eq).quantize(Decimal("0.0001")) if total_eq > 0 else Decimal(0)
        )

        equity_curve.append(
            EquityPoint(
                session=session,
                equity=total_eq,
                cash=cash.quantize(Decimal("0.01")),
                stock_value=stock_val.quantize(Decimal("0.01")),
                exposure=exposure,
                drawdown=decision.breaker.drawdown.quantize(Decimal("0.0001")),
                holdings_count=len(positions),
                breaker_active=breaker_active,
                regime_bullish=decision.regime_bullish,
                benchmark_close=bench_close,
            )
        )
        decision_lines.append(json.dumps(decision.model_dump(mode="json"), sort_keys=True))

    # Write deterministic run artefacts.
    manifest_doc = {
        "run_id": run_id,
        "kind": "backtest",
        "profile": {
            "name": profile.profile.name,
            "version": profile.profile.version,
            "fingerprint": prof_fp,
        },
        "data": {
            "snapshot_id": snapshot.manifest.snapshot_id,
            "quality_grade": snapshot.manifest.quality_grade.value,
            "providers": list(snapshot.manifest.providers),
        },
        "config": {
            "start": sim_sessions[0].isoformat(),
            "end": sim_sessions[-1].isoformat(),
            "evaluation_sessions": len(sim_sessions),
            "initial_cash": format(bt.initial_cash, "f"),
            "slippage_bps": format(bt.slippage_bps, "f"),
            "commission_per_share": format(bt.commission_per_share, "f"),
            "min_commission": format(bt.min_commission, "f"),
        },
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest_doc, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "decisions.jsonl").write_text("\n".join(decision_lines) + "\n", encoding="utf-8")

    pl.DataFrame([pt.model_dump(mode="json") for pt in equity_curve]).write_parquet(
        run_dir / "equity.parquet"
    )
    if fills:
        pl.DataFrame([f.model_dump(mode="json") for f in fills]).write_parquet(
            run_dir / "trades.parquet"
        )
    else:
        pl.DataFrame(
            schema={
                "session": pl.String,
                "symbol": pl.String,
                "side": pl.String,
                "quantity": pl.Int64,
                "fill_price": pl.String,
                "commission": pl.String,
                "reason": pl.String,
                "realized_pnl": pl.String,
                "return_pct": pl.String,
            }
        ).write_parquet(run_dir / "trades.parquet")

    return BacktestResult(
        run_id=run_id,
        run_dir=run_dir,
        profile_name=profile.profile.name,
        profile_version=profile.profile.version,
        profile_fingerprint=prof_fp,
        snapshot_id=snapshot.manifest.snapshot_id,
        quality_grade=snapshot.manifest.quality_grade,
        initial_cash=bt.initial_cash,
        equity_curve=tuple(equity_curve),
        fills=tuple(fills),
        closed_slices=tuple(closed_slices),
    )


__all__ = ["OrderIntent", "run_backtest"]
