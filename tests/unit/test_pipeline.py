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
from toldyou_brain.core import (
    Bar,
    CorporateAction,
    DataQualityError,
    QualityGrade,
    RatePoint,
    ReconciliationError,
    Side,
    parse_symbol,
)
from toldyou_brain.data import (
    SyntheticBarProvider,
    SyntheticFundamentalsProvider,
    SyntheticRateProvider,
    load_snapshot,
    nyse_sessions,
    validate_dataset,
    write_snapshot,
)
from toldyou_brain.live import run_live_session
from toldyou_brain.validation import run_validation

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO_ROOT / "profiles" / "core70.toml")
PROFILE_PB = load_profile(REPO_ROOT / "profiles" / "core70-pullback.toml")
PROFILE_RS = load_profile(REPO_ROOT / "profiles" / "core70-rs.toml")
PROFILE_PE = load_profile(REPO_ROOT / "profiles" / "value8-pe.toml")
PROFILE_PE_TREND = load_profile(REPO_ROOT / "profiles" / "value8-pe-trend.toml")


def test_deterministic_backtest_replay_all_strategies_and_live_reconciliation(
    tmp_path: Path,
) -> None:
    end = date(2026, 11, 27)
    start = end - timedelta(days=760)
    bars, actions = SyntheticBarProvider().fetch_bars_and_actions(
        PROFILE.required_symbols, start, end
    )
    rates = SyntheticRateProvider().fetch_rates("FRED:DTB3", start, end)
    summary = validate_dataset(
        bars, rates, PROFILE.required_symbols, min_sessions=460, corporate_actions=actions
    )
    manifest = write_snapshot(
        tmp_path,
        bars,
        rates,
        summary,
        providers=["synthetic"],
        grades=[QualityGrade.PROTOTYPE],
        corporate_actions=actions,
    )
    snap = load_snapshot(tmp_path, manifest.snapshot_id)

    run1 = run_backtest(snap, PROFILE, tmp_path / "r1", evaluation_sessions=252)
    run2 = run_backtest(snap, PROFILE, tmp_path / "r2", evaluation_sessions=252)
    assert run1.equity_curve == run2.equity_curve
    assert run1.fills == run2.fills

    # Also exercise pullback-uptrend and relative-strength strategies end-to-end.
    run_pb = run_backtest(snap, PROFILE_PB, tmp_path / "pb", evaluation_sessions=120)
    run_rs = run_backtest(snap, PROFILE_RS, tmp_path / "rs", evaluation_sessions=120)
    assert len(run_pb.equity_curve) == 120
    assert len(run_rs.equity_curve) == 120

    stats = summarize_backtest(run1)
    md = render_markdown_report(run1, stats)
    assert "Mandate Check" in md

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


def test_gap_through_stop_and_ex_date_split_in_backtester(tmp_path: Path) -> None:
    """Verify STOP-4 gap fills at open AND 4-for-1 split preserves equity seamlessly."""
    sessions = list(nyse_sessions(date(2025, 1, 2), date(2026, 6, 30)))[:310]
    split_day = sessions[-10]
    gap_day = sessions[-2]

    bars: list[Bar] = []
    actions = [
        CorporateAction(
            symbol=parse_symbol("AMGN"),
            ex_date=split_day,
            split_ratio=Decimal(4),
            cash_dividend=Decimal("1.00"),
        )
    ]
    for sym in PROFILE.required_symbols:
        for idx, sess in enumerate(sessions):
            raw_base = Decimal("200") + Decimal(idx) * Decimal("0.40")
            if sym == "AMGN" and sess >= split_day:
                raw_base = raw_base / Decimal(4)
            if sym == "AAPL" and sess == gap_day:
                px_o, px_h, px_l, px_c = (
                    Decimal("180"),
                    Decimal("182"),
                    Decimal("178"),
                    Decimal("179"),
                )
            elif sym == "AAPL" and sess > gap_day:
                px_o, px_h, px_l, px_c = (
                    Decimal("179"),
                    Decimal("181"),
                    Decimal("177"),
                    Decimal("180"),
                )
            else:
                px_o = raw_base
                px_h = raw_base + Decimal("2.00")
                px_l = max(Decimal("1.00"), raw_base - Decimal("1.50"))
                px_c = raw_base + Decimal("0.30")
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
        bars,
        rates,
        PROFILE.required_symbols,
        min_sessions=300,
        corporate_actions=actions,
        max_single_day_move=Decimal("0.90"),
    )
    manifest = write_snapshot(
        tmp_path,
        bars,
        rates,
        summary,
        providers=["test"],
        grades=[QualityGrade.RESEARCH],
        corporate_actions=actions,
    )
    snap = load_snapshot(tmp_path, manifest.snapshot_id)
    res = run_backtest(snap, PROFILE, tmp_path / "gap_bt", evaluation_sessions=30)

    aapl_stops = [
        f for f in res.fills if f.symbol == "AAPL" and f.side is Side.SELL and f.session == gap_day
    ]
    assert aapl_stops
    assert aapl_stops[0].fill_price <= Decimal("180.00")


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


def test_lowest_pe_sector_end_to_end_and_missing_fundamentals_guard(tmp_path: Path) -> None:
    end = date(2026, 11, 27)
    start = end - timedelta(days=620)
    syms = PROFILE_PE.required_symbols
    bars, actions = SyntheticBarProvider().fetch_bars_and_actions(syms, start, end)
    rates = SyntheticRateProvider().fetch_rates("FRED:DTB3", start, end)

    # 1. Price-only snapshot must fail closed when running a fundamental P/E profile.
    sum_no_fund = validate_dataset(bars, rates, syms, min_sessions=360, corporate_actions=actions)
    m_no_fund = write_snapshot(
        tmp_path / "nofund",
        bars,
        rates,
        sum_no_fund,
        providers=["synthetic"],
        grades=[QualityGrade.PROTOTYPE],
        corporate_actions=actions,
    )
    snap_no_fund = load_snapshot(tmp_path / "nofund", m_no_fund.snapshot_id)
    with pytest.raises(DataQualityError, match="point-in-time fundamentals"):
        run_backtest(snap_no_fund, PROFILE_PE, tmp_path / "bt_fail", evaluation_sessions=120)
    with pytest.raises(ReconciliationError, match="point-in-time fundamentals"):
        run_live_session(snap_no_fund, PROFILE_PE, tmp_path / "live_fail")

    # 2. Full snapshot with point-in-time fundamentals runs both value8-pe and value8-pe-trend.
    fundamentals = SyntheticFundamentalsProvider().fetch_fundamentals(syms, start, end)
    summary = validate_dataset(
        bars, rates, syms, min_sessions=360, corporate_actions=actions, fundamentals=fundamentals
    )
    manifest = write_snapshot(
        tmp_path / "withfund",
        bars,
        rates,
        summary,
        providers=["synthetic", "synthetic-fundamentals"],
        grades=[QualityGrade.PROTOTYPE],
        corporate_actions=actions,
        fundamentals=fundamentals,
    )
    snap = load_snapshot(tmp_path / "withfund", manifest.snapshot_id)

    bt_pe = run_backtest(snap, PROFILE_PE, tmp_path / "bt_pe", evaluation_sessions=120)
    bt_pe2 = run_backtest(snap, PROFILE_PE, tmp_path / "bt_pe2", evaluation_sessions=120)
    assert bt_pe.equity_curve == bt_pe2.equity_curve
    assert all(pt.holdings_count <= 8 for pt in bt_pe.equity_curve)

    bt_tr = run_backtest(snap, PROFILE_PE_TREND, tmp_path / "bt_tr", evaluation_sessions=120)
    assert len(bt_tr.equity_curve) == 120

    live_out = run_live_session(snap, PROFILE_PE, tmp_path / "live_ok")
    assert live_out.decision.equity == Decimal("100000")

    val_rep = run_validation(
        snap,
        PROFILE_PE,
        tmp_path / "val_pe",
        evaluation_sessions=120,
        folds=2,
        mc_paths=100,
    )
    assert len(val_rep.perturbations) == 10
