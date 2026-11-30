from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from toldyou_brain.analytics import render_markdown_report, summarize_backtest
from toldyou_brain.backtest import run_backtest
from toldyou_brain.config import load_profile
from toldyou_brain.contracts import (
    AccountSnapshot,
    IntentReason,
    OrderIntent,
    OrderType,
    PositionRecord,
)
from toldyou_brain.core import Bar, QualityGrade, RatePoint, ReconciliationError, Side, parse_symbol
from toldyou_brain.data import (
    SyntheticBarProvider,
    SyntheticRateProvider,
    load_snapshot,
    validate_dataset,
    write_snapshot,
)
from toldyou_brain.live import run_live_session

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO_ROOT / "profiles" / "core70.toml")


def test_deterministic_backtest_replay_and_live_reconciliation(tmp_path: Path) -> None:
    end = date(2026, 11, 27)
    start = end - timedelta(days=750)
    bars = SyntheticBarProvider().fetch_bars(PROFILE.required_symbols, start, end)
    rates = SyntheticRateProvider().fetch_rates("FRED:DTB3", start, end)
    summary = validate_dataset(bars, rates, PROFILE.required_symbols, min_sessions=460)
    manifest = write_snapshot(
        tmp_path,
        bars,
        rates,
        summary,
        providers=["synthetic"],
        grades=[QualityGrade.PROTOTYPE],
    )
    snap = load_snapshot(tmp_path, manifest.snapshot_id)

    run1 = run_backtest(snap, PROFILE, tmp_path / "r1", evaluation_sessions=252)
    run2 = run_backtest(snap, PROFILE, tmp_path / "r2", evaluation_sessions=252)

    # Identical inputs must yield identical trades and equity curves.
    assert run1.equity_curve == run2.equity_curve
    assert run1.fills == run2.fills
    assert len(run1.equity_curve) == 252
    stats = summarize_backtest(run1)
    md = render_markdown_report(run1, stats)
    assert "Mandate Check" in md
    assert (run1.run_dir / "equity.parquet").exists()
    assert (run1.run_dir / "trades.parquet").exists()

    # Live runner reconciliation: open orders or unknown symbols fail closed.
    bad_open_orders = tmp_path / "open_orders.json"
    bad_open_orders.write_text(
        AccountSnapshot(
            as_of=end,
            cash=Decimal("100000"),
            equity_high_water_mark=Decimal("100000"),
            open_order_symbols=(parse_symbol("AAPL"),),
        ).model_dump_json()
    )
    with pytest.raises(ReconciliationError, match="open orders"):
        run_live_session(snap, PROFILE, tmp_path, account_path=bad_open_orders)

    bad_unknown = tmp_path / "unknown_pos.json"
    bad_unknown.write_text(
        AccountSnapshot(
            as_of=end,
            cash=Decimal("50000"),
            equity_high_water_mark=Decimal("100000"),
            positions=(
                PositionRecord(
                    symbol=parse_symbol("TSLA"),
                    sector="auto",
                    quantity=10,
                    entry_price=Decimal("250"),
                    entry_session=date(2026, 10, 1),
                    initial_stop=Decimal("220"),
                    current_stop=Decimal("220"),
                    sessions_held=5,
                    highest_close=Decimal("260"),
                ),
            ),
        ).model_dump_json()
    )
    with pytest.raises(ReconciliationError, match="outside profile universe"):
        run_live_session(snap, PROFILE, tmp_path, account_path=bad_unknown)


def test_gap_through_stop_fills_at_open_not_stop_price(tmp_path: Path) -> None:
    """Verify STOP-4: an overnight gap below the stop fills at the gapped open, not the stop."""
    # Construct a controlled dataset where AAPL trends up cleanly to trigger an entry,
    # then gaps down -18% overnight well below its ~9% ATR initial stop.
    sessions = [
        date(2025, 1, 1) + timedelta(days=i)
        for i in range(520)
        if (date(2025, 1, 1) + timedelta(days=i)).weekday() < 5
    ][:320]
    bars: list[Bar] = []
    for sym in PROFILE.required_symbols:
        for idx, sess in enumerate(sessions):
            if sym == "AAPL" and idx == len(sessions) - 2:
                # Gap down from ~164 to 110 at the open!
                px_o, px_h, px_l, px_c = (
                    Decimal("110"),
                    Decimal("112"),
                    Decimal("108"),
                    Decimal("109"),
                )
            elif sym == "AAPL" and idx == len(sessions) - 1:
                px_o, px_h, px_l, px_c = (
                    Decimal("109"),
                    Decimal("110"),
                    Decimal("107"),
                    Decimal("108"),
                )
            else:
                base = Decimal("100") + Decimal(idx) * Decimal("0.20")
                px_o = base
                px_h = base + Decimal("1.50")
                px_l = base - Decimal("1.00")
                px_c = base + Decimal("0.15")
            bars.append(
                Bar(
                    symbol=sym,
                    session=sess,
                    open=px_o,
                    high=px_h,
                    low=px_l,
                    close=px_c,
                    volume=10_000_000,
                )
            )
    rates = [RatePoint(session=s, annual_rate=Decimal("0.04")) for s in sessions]
    summary = validate_dataset(
        bars, rates, PROFILE.required_symbols, min_sessions=300, max_single_day_move=Decimal("0.90")
    )
    manifest = write_snapshot(
        tmp_path, bars, rates, summary, providers=["test"], grades=[QualityGrade.RESEARCH]
    )
    snap = load_snapshot(tmp_path, manifest.snapshot_id)
    res = run_backtest(snap, PROFILE, tmp_path / "gap_bt", evaluation_sessions=30)

    aapl_stops = [
        f
        for f in res.fills
        if f.symbol == "AAPL" and f.side is Side.SELL and f.session == sessions[-2]
    ]
    assert aapl_stops, "expected AAPL protective stop to trigger on gap-down session"
    # Stop was well above $140, but bar gapped open at $110 -> fill must be <= $110, never ~$140!
    assert aapl_stops[0].fill_price <= Decimal("110.00")


def test_contract_validation_invariants() -> None:
    t0 = datetime(2026, 11, 30, 21, 30, tzinfo=UTC)
    with pytest.raises(ValidationError, match="limit_price"):
        OrderIntent(
            intent_id="id-1",
            run_id="run-1",
            session=date(2026, 11, 30),
            created_at=t0,
            valid_until=t0 + timedelta(hours=1),
            symbol=parse_symbol("AAPL"),
            side=Side.BUY,
            quantity=10,
            order_type=OrderType.LIMIT,
            reason=IntentReason.ENTRY,
            rationale="missing limit price",
            strategy="core70/trend-momentum",
        )
    with pytest.raises(ValidationError, match="timezone-aware"):
        OrderIntent(
            intent_id="id-2",
            run_id="run-1",
            session=date(2026, 11, 30),
            created_at=datetime(2026, 11, 30, 21, 30),  # noqa: DTZ001
            valid_until=t0 + timedelta(hours=1),
            symbol=parse_symbol("AAPL"),
            side=Side.BUY,
            quantity=10,
            order_type=OrderType.MARKET,
            reason=IntentReason.ENTRY,
            rationale="naive dt",
            strategy="core70/trend-momentum",
        )
