"""Layer 7: event-driven daily backtester wrapping ``engine.decide()``."""

import json
from dataclasses import dataclass
from datetime import date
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
    ParentTrade,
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


@dataclass
class _ParentAccumulator:
    """Mutable tracker accumulating partial exits until a parent position closes."""

    trade_id: str
    symbol: Symbol
    sector: str
    entry_session: date
    initial_quantity: int
    entry_price: Decimal
    initial_stop: Decimal
    gross_invested: Decimal
    initial_risk_dollars: Decimal
    regime_bullish_at_entry: bool
    total_proceeds: Decimal = Decimal(0)
    scaled_out: bool = False


def _finalize_parent(
    acc: _ParentAccumulator,
    exit_session: date,
    final_reason: IntentReason,
    sessions_held: int,
    regime_bullish_at_exit: bool,
) -> ParentTrade:
    net_pnl = acc.total_proceeds - acc.gross_invested
    ret_pct = net_pnl / acc.gross_invested if acc.gross_invested > 0 else Decimal(0)
    r_mult = net_pnl / acc.initial_risk_dollars if acc.initial_risk_dollars > 0 else Decimal(0)
    return ParentTrade(
        trade_id=acc.trade_id,
        symbol=acc.symbol,
        sector=acc.sector,
        entry_session=acc.entry_session,
        exit_session=exit_session,
        initial_quantity=acc.initial_quantity,
        entry_price=acc.entry_price,
        initial_stop=acc.initial_stop,
        gross_invested=acc.gross_invested.quantize(Decimal("0.01")),
        initial_risk_dollars=acc.initial_risk_dollars.quantize(Decimal("0.01")),
        total_proceeds=acc.total_proceeds.quantize(Decimal("0.01")),
        net_pnl=net_pnl.quantize(Decimal("0.01")),
        return_pct=ret_pct.quantize(Decimal("0.0001")),
        r_multiple=r_mult.quantize(Decimal("0.0001")),
        scaled_out=acc.scaled_out,
        final_reason=final_reason,
        sessions_held=sessions_held,
        regime_bullish_at_entry=acc.regime_bullish_at_entry,
        regime_bullish_at_exit=regime_bullish_at_exit,
    )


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


def _apply_ex_date_actions(
    session: date,
    positions: dict[Symbol, PositionRecord],
    parent_accs: dict[Symbol, _ParentAccumulator],
    surviving_meta: dict[Symbol, PositionRecord],
    history: MarketHistory,
) -> tuple[Decimal, dict[Symbol, Decimal]]:
    """Apply cash dividends and share splits on ``ex_date == session`` before open fills."""
    added_cash = Decimal(0)
    split_ratios: dict[Symbol, Decimal] = {}

    for sym in sorted(positions.keys()):
        act = history.action_on(sym, session)
        if act is None:
            continue
        pos = positions[sym]
        if act.cash_dividend > 0:
            div_amount = Decimal(pos.quantity) * act.cash_dividend
            added_cash += div_amount
            if sym in parent_accs:
                parent_accs[sym].total_proceeds += div_amount

        if act.split_ratio != Decimal(1):
            ratio = act.split_ratio
            split_ratios[sym] = ratio
            exact_qty = Decimal(pos.quantity) * ratio
            new_qty = int(exact_qty)
            frac = exact_qty - Decimal(new_qty)
            raw_bar = history.bar_on(sym, session)
            if frac > 0 and raw_bar is not None:
                lieu = frac * raw_bar.open
                added_cash += lieu
                if sym in parent_accs:
                    parent_accs[sym].total_proceeds += lieu

            if new_qty <= 0:
                del positions[sym]
                parent_accs.pop(sym, None)
                surviving_meta.pop(sym, None)
                continue

            new_entry = max(PENNY, (pos.entry_price / ratio).quantize(Decimal("0.0001")))
            new_init = round_to_tick(max(PENNY, pos.initial_stop / ratio), Rounding.DOWN)
            if new_init >= new_entry:
                new_init = max(PENNY, new_entry - PENNY)
            new_cur = round_to_tick(max(PENNY, pos.current_stop / ratio), Rounding.DOWN)
            new_high = max(new_entry, (pos.highest_close / ratio).quantize(Decimal("0.0001")))

            positions[sym] = pos.model_copy(
                update={
                    "quantity": new_qty,
                    "entry_price": new_entry,
                    "initial_stop": new_init,
                    "current_stop": new_cur,
                    "highest_close": new_high,
                }
            )
            if sym in parent_accs:
                p_acc = parent_accs[sym]
                p_acc.initial_quantity = max(1, int(Decimal(p_acc.initial_quantity) * ratio))
                p_acc.entry_price = new_entry
                p_acc.initial_stop = new_init

            if sym in surviving_meta:
                meta = surviving_meta[sym]
                meta_cur = round_to_tick(max(PENNY, meta.current_stop / ratio), Rounding.DOWN)
                meta_high = max(new_entry, (meta.highest_close / ratio).quantize(Decimal("0.0001")))
                surviving_meta[sym] = meta.model_copy(
                    update={
                        "quantity": max(1, int(Decimal(meta.quantity) * ratio)),
                        "entry_price": new_entry,
                        "initial_stop": new_init,
                        "current_stop": meta_cur,
                        "highest_close": meta_high,
                    }
                )

    return added_cash, split_ratios


def _select_sim_sessions(
    all_sessions: tuple[date, ...],
    evaluation_sessions: int | None,
    start_session: date | None,
    end_session: date | None,
    default_sessions: int,
) -> tuple[date, ...]:
    if start_session is not None or end_session is not None:
        lo = start_session or all_sessions[0]
        hi = end_session or all_sessions[-1]
        window = tuple(s for s in all_sessions if lo <= s <= hi)
        if not window:
            raise DataQualityError(f"no sessions found between {lo} and {hi}")
        return window

    eval_len = evaluation_sessions or default_sessions
    if len(all_sessions) < eval_len:
        raise DataQualityError(
            f"snapshot has {len(all_sessions)} sessions, fewer than evaluation window {eval_len}"
        )
    return all_sessions[-eval_len:]


def run_backtest(
    snapshot: LoadedSnapshot,
    profile: Profile,
    data_dir: Path,
    evaluation_sessions: int | None = None,
    start_session: date | None = None,
    end_session: date | None = None,
    persist_artefacts: bool = True,
) -> BacktestResult:
    """Run an event-driven daily simulation over a session window of ``snapshot``."""
    if profile.signal.requires_fundamentals and not snapshot.fundamentals:
        raise DataQualityError(
            f"profile {profile.profile.name!r} requires point-in-time fundamentals, "
            f"but snapshot {snapshot.manifest.snapshot_id!r} contains none"
        )
    history = MarketHistory(
        snapshot.bars, snapshot.rates, snapshot.corporate_actions, snapshot.fundamentals
    )
    sim_sessions = _select_sim_sessions(
        all_sessions=history.sessions,
        evaluation_sessions=evaluation_sessions,
        start_session=start_session,
        end_session=end_session,
        default_sessions=profile.backtest.evaluation_sessions,
    )

    end_bench_bars = history.view(sim_sessions[-1]).bars(
        profile.regime.benchmark, lookback=len(sim_sessions), adjusted=True
    )
    bench_tr_map: dict[date, Decimal] = {b.session: b.close for b in end_bench_bars}

    prof_fp = fingerprint(profile)
    short_fp = prof_fp.removeprefix("sha256:")[:10]
    run_id = (
        f"bt-{profile.profile.name}-{sim_sessions[0].strftime('%Y%m%d')}"
        f"-{sim_sessions[-1].strftime('%Y%m%d')}-{short_fp}"
    )
    run_dir = data_dir / "runs" / run_id
    if persist_artefacts:
        run_dir.mkdir(parents=True, exist_ok=True)

    bt = profile.backtest
    cash = bt.initial_cash
    hwm = bt.initial_cash
    breaker_active = False
    rerisk_step = 0
    positions: dict[Symbol, PositionRecord] = {}
    parent_accs: dict[Symbol, _ParentAccumulator] = {}
    queued_decision: Decision | None = None

    equity_curve: list[EquityPoint] = []
    fills: list[TradeFill] = []
    closed_slices: list[ClosedSlice] = []
    parent_trades: list[ParentTrade] = []
    decision_lines: list[str] = []

    for session in sim_sessions:
        view = history.view(as_of=session)
        regime_now = queued_decision.regime_bullish if queued_decision is not None else False
        surviving_meta = (
            {p.symbol: p for p in queued_decision.surviving_positions}
            if queued_decision is not None
            else {}
        )

        # 0. Apply splits and cash dividends effective on today's ex_date.
        div_cash, split_ratios = _apply_ex_date_actions(
            session=session,
            positions=positions,
            parent_accs=parent_accs,
            surviving_meta=surviving_meta,
            history=history,
        )
        cash += div_cash

        # 1. Execute queued orders from prior close at today's raw open (sells first, then buys).
        if queued_decision is not None:
            sell_intents = [i for i in queued_decision.intents if i.side is Side.SELL]
            buy_intents = [i for i in queued_decision.intents if i.side is Side.BUY]

            for intent in sell_intents:
                pos = positions.get(intent.symbol)
                bar = history.bar_on(intent.symbol, session)
                if pos is None or bar is None:
                    continue
                ratio = split_ratios.get(intent.symbol, Decimal(1))
                scaled_intent_qty = max(1, int(Decimal(intent.quantity) * ratio))
                qty = min(pos.quantity, scaled_intent_qty)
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

                acc = parent_accs.get(pos.symbol)
                if acc is not None:
                    acc.total_proceeds += proceeds
                    if intent.reason in (IntentReason.TAKE_PROFIT_1, IntentReason.TAKE_PROFIT_2):
                        acc.scaled_out = True

                rem = pos.quantity - qty
                if rem <= 0:
                    if acc is not None:
                        parent_trades.append(
                            _finalize_parent(
                                acc=acc,
                                exit_session=session,
                                final_reason=intent.reason,
                                sessions_held=pos.sessions_held,
                                regime_bullish_at_exit=regime_now,
                            )
                        )
                        del parent_accs[pos.symbol]
                    del positions[pos.symbol]
                elif pos.symbol in surviving_meta:
                    positions[pos.symbol] = surviving_meta[pos.symbol].model_copy(
                        update={"quantity": rem}
                    )
                else:
                    positions[pos.symbol] = pos.model_copy(update={"quantity": rem})

            for sym, meta in surviving_meta.items():
                if sym in positions:
                    positions[sym] = meta.model_copy(update={"quantity": positions[sym].quantity})

            for intent in buy_intents:
                if intent.symbol in positions:
                    continue
                bar = history.bar_on(intent.symbol, session)
                if bar is None:
                    continue
                act_today = history.action_on(intent.symbol, session)
                b_ratio = act_today.split_ratio if act_today is not None else Decimal(1)
                desired_qty = max(1, int(Decimal(intent.quantity) * b_ratio))

                fill_px = _buy_fill_price(bar.open, bt.slippage_bps)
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
                qty = min(desired_qty, affordable)
                if qty <= 0:
                    continue
                comm = _commission(qty, bt.commission_per_share, bt.min_commission)
                total_cost = Decimal(qty) * fill_px + comm
                if total_cost > cash:
                    continue
                cash -= total_cost

                ref_close_bars = view.bars(intent.symbol, lookback=2, adjusted=True)
                prev_close = ref_close_bars[-2].close if len(ref_close_bars) >= 2 else fill_px
                planned_stop = (
                    (intent.protective_stop / b_ratio)
                    if intent.protective_stop is not None
                    else (fill_px * Decimal("0.90"))
                )
                stop_dist = max(PENNY, prev_close - planned_stop)
                raw_stop = max(PENNY, fill_px - stop_dist)
                init_stop = round_to_tick(raw_stop, Rounding.DOWN)
                if init_stop >= fill_px:
                    init_stop = round_to_tick(fill_px * Decimal("0.92"), Rounding.DOWN)

                sector = profile.universe.leaders[intent.symbol]
                positions[intent.symbol] = PositionRecord(
                    symbol=intent.symbol,
                    sector=sector,
                    quantity=qty,
                    entry_price=fill_px,
                    entry_session=session,
                    initial_stop=init_stop,
                    current_stop=init_stop,
                    stage=PositionStage.ENTERED,
                    sessions_held=0,
                    highest_close=fill_px,
                )
                parent_accs[intent.symbol] = _ParentAccumulator(
                    trade_id=f"{intent.symbol}-{session.isoformat()}",
                    symbol=intent.symbol,
                    sector=sector,
                    entry_session=session,
                    initial_quantity=qty,
                    entry_price=fill_px,
                    initial_stop=init_stop,
                    gross_invested=total_cost,
                    initial_risk_dollars=Decimal(qty) * (fill_px - init_stop),
                    regime_bullish_at_entry=regime_now,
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
            acc = parent_accs.pop(sym, None)
            if acc is not None:
                acc.total_proceeds += proceeds
                parent_trades.append(
                    _finalize_parent(
                        acc=acc,
                        exit_session=session,
                        final_reason=stop_reason,
                        sessions_held=pos.sessions_held,
                        regime_bullish_at_exit=regime_now,
                    )
                )
            del positions[sym]

        # 3. Close: accrue daily T-bill yield on uninvested cash and mark portfolio to raw close.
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

        bench_bar = view.latest_bar(profile.regime.benchmark, adjusted=True)
        bench_close = bench_tr_map.get(
            session, bench_bar.close if bench_bar is not None else Decimal(1)
        )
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
        if persist_artefacts:
            decision_lines.append(json.dumps(decision.model_dump(mode="json"), sort_keys=True))

    if persist_artefacts:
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

        if parent_trades:
            pl.DataFrame([p.model_dump(mode="json") for p in parent_trades]).write_parquet(
                run_dir / "parent_trades.parquet"
            )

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
        parent_trades=tuple(parent_trades),
    )


__all__ = ["OrderIntent", "run_backtest"]
