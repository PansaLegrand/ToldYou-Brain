from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from toldyou_brain.config import load_profile
from toldyou_brain.contracts import IntentReason, PositionRecord, PositionStage
from toldyou_brain.core import Bar, parse_symbol
from toldyou_brain.features import atr, momentum_return, realised_volatility, rsi, sma
from toldyou_brain.portfolio import select_entries, size_position
from toldyou_brain.risk import (
    evaluate_circuit_breaker,
    evaluate_position_risk,
    plan_exposure_reductions,
)
from toldyou_brain.signals import SignalAssessment

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO_ROOT / "profiles" / "core70.toml")
WISE_PROFILE = load_profile(REPO_ROOT / "profiles" / "core70-wise.toml")
AAPL = parse_symbol("AAPL")
MSFT = parse_symbol("MSFT")


@given(
    equity=st.decimals(min_value="25000", max_value="5000000", places=2, allow_nan=False),
    price=st.decimals(min_value="10", max_value="1500", places=2, allow_nan=False),
    atr_pct=st.decimals(min_value="0.01", max_value="0.08", places=4, allow_nan=False),
)
def test_size_position_never_breaches_risk_or_weight_caps(
    equity: Decimal, price: Decimal, atr_pct: Decimal
) -> None:
    atr_val = price * atr_pct
    sized = size_position(
        symbol=AAPL,
        sector="technology",
        equity=equity,
        entry_price=price,
        atr_value=atr_val,
        sizing=PROFILE.sizing,
        stops=PROFILE.stops,
    )
    if sized is not None:
        assert sized.shares >= 1
        assert sized.initial_stop < sized.entry_price
        assert sized.weight <= PROFILE.sizing.max_position_weight
        assert sized.risk_pct_equity <= PROFILE.sizing.max_risk_per_position


def test_features_edge_cases() -> None:
    bars = [
        Bar(
            symbol=AAPL,
            session=date(2026, 1, 2 + i),
            open=Decimal(100 + i),
            high=Decimal(103 + i),
            low=Decimal(99 + i),
            close=Decimal(101 + i),
            volume=100,
        )
        for i in range(6)
    ]
    assert sma(bars[:1], 2) is None
    assert sma(bars[:2], 2) == Decimal("101.5")
    assert atr(bars[:1], 1) is None
    assert rsi(bars[:2], 5) is None
    assert rsi(bars, 4) == Decimal(100)  # strictly rising closes -> RSI 100
    assert realised_volatility(bars[:2], 5) is None
    rv = realised_volatility(bars, 4)
    assert rv is not None
    assert rv >= 0
    assert momentum_return(bars[:1], 1) is None

    with pytest.raises(ValueError, match="positive"):
        sma(bars, 0)
    with pytest.raises(ValueError, match="positive"):
        atr(bars, 0)
    with pytest.raises(ValueError, match="positive"):
        rsi(bars, 0)
    with pytest.raises(ValueError, match=">= 2"):
        realised_volatility(bars, 1)
    with pytest.raises(ValueError, match="positive"):
        momentum_return(bars, 0)


def test_circuit_breaker_trip_and_staged_recovery() -> None:
    tripped = evaluate_circuit_breaker(
        total_equity=Decimal("94000"),
        prev_hwm=Decimal("100000"),
        was_active=False,
        prev_rerisk_step=0,
        regime_bullish=False,
        allocation=PROFILE.allocation,
        cb=PROFILE.circuit_breaker,
    )
    assert tripped.breaker_active is True
    assert tripped.exposure_cap == Decimal("0.35")

    held = evaluate_circuit_breaker(
        total_equity=Decimal("96000"),
        prev_hwm=Decimal("100000"),
        was_active=True,
        prev_rerisk_step=0,
        regime_bullish=False,
        allocation=PROFILE.allocation,
        cb=PROFILE.circuit_breaker,
    )
    assert held.breaker_active is True
    assert held.exposure_cap == Decimal("0.35")

    step1 = evaluate_circuit_breaker(
        total_equity=Decimal("96000"),
        prev_hwm=Decimal("100000"),
        was_active=True,
        prev_rerisk_step=0,
        regime_bullish=True,
        allocation=PROFILE.allocation,
        cb=PROFILE.circuit_breaker,
    )
    assert step1.breaker_active is True
    assert step1.rerisk_step == 1
    assert step1.exposure_cap == Decimal("0.525")

    cleared = evaluate_circuit_breaker(
        total_equity=Decimal("98000"),
        prev_hwm=Decimal("100000"),
        was_active=True,
        prev_rerisk_step=1,
        regime_bullish=True,
        allocation=PROFILE.allocation,
        cb=PROFILE.circuit_breaker,
    )
    assert cleared.breaker_active is False
    assert cleared.exposure_cap == Decimal("0.70")


def test_position_lifecycle_tp1_trail_thesis_and_time_stop() -> None:
    pos = PositionRecord(
        symbol=AAPL,
        sector="technology",
        quantity=40,
        entry_price=Decimal("100.00"),
        entry_session=date(2026, 1, 2),
        initial_stop=Decimal("90.00"),
        current_stop=Decimal("90.00"),
        stage=PositionStage.ENTERED,
        sessions_held=5,
        highest_close=Decimal("102.00"),
    )
    # 1. Reach +1.5R ($115) -> sell 20 shares, stop >= breakeven ($100), stage -> SCALED_OUT.
    bar_tp1 = Bar(
        symbol=AAPL,
        session=date(2026, 1, 12),
        open=Decimal("113"),
        high=Decimal("116"),
        low=Decimal("112"),
        close=Decimal("115.00"),
        volume=1000,
    )
    tp1 = evaluate_position_risk(
        pos, bar_tp1, Decimal("4.00"), Decimal("105.00"), False, PROFILE.stops, PROFILE.take_profit
    )
    assert tp1.reason is IntentReason.TAKE_PROFIT_1
    assert tp1.sell_shares == 20
    assert tp1.updated_position is not None
    assert tp1.updated_position.stage is PositionStage.SCALED_OUT
    assert tp1.updated_position.current_stop >= Decimal("100.00")

    bar_below_ma = Bar(
        symbol=AAPL,
        session=date(2026, 1, 13),
        open=Decimal("110"),
        high=Decimal("111"),
        low=Decimal("108"),
        close=Decimal("109.00"),
        volume=1000,
    )
    trailed = evaluate_position_risk(
        tp1.updated_position,
        bar_below_ma,
        Decimal("2.00"),
        Decimal("110.00"),
        False,
        PROFILE.stops,
        PROFILE.take_profit,
    )
    assert trailed.reason is IntentReason.TRAIL_STOP
    assert trailed.sell_shares == 20
    assert trailed.updated_position is None

    bar_flat = Bar(
        symbol=AAPL,
        session=date(2026, 1, 12),
        open=Decimal("99"),
        high=Decimal("100"),
        low=Decimal("98"),
        close=Decimal("99"),
        volume=1000,
    )
    thesis = evaluate_position_risk(
        pos, bar_flat, Decimal("4.00"), Decimal("100.00"), True, PROFILE.stops, PROFILE.take_profit
    )
    assert thesis.reason is IntentReason.THESIS_STOP
    assert thesis.updated_position is None

    stale = pos.model_copy(update={"sessions_held": 59})
    timed = evaluate_position_risk(
        stale,
        bar_flat,
        Decimal("4.00"),
        Decimal("98.00"),
        False,
        PROFILE.stops,
        PROFILE.take_profit,
    )
    assert timed.reason is IntentReason.TIME_STOP


def test_exposure_reductions_and_cash_floor_selection() -> None:
    p1 = PositionRecord(
        symbol=AAPL,
        sector="technology",
        quantity=400,
        entry_price=Decimal("100"),
        entry_session=date(2026, 1, 2),
        initial_stop=Decimal("90"),
        current_stop=Decimal("90"),
        sessions_held=10,
        highest_close=Decimal("120"),
    )
    p2 = PositionRecord(
        symbol=MSFT,
        sector="technology",
        quantity=300,
        entry_price=Decimal("100"),
        entry_session=date(2026, 1, 2),
        initial_stop=Decimal("90"),
        current_stop=Decimal("90"),
        sessions_held=10,
        highest_close=Decimal("105"),
    )
    marks = {AAPL: Decimal("120"), MSFT: Decimal("100")}
    trims, _kept = plan_exposure_reductions(
        [p1, p2],
        marks,
        total_equity=Decimal("100000"),
        exposure_cap=Decimal("0.70"),
        breaker_active=False,
        allocation=PROFILE.allocation,
    )
    assert trims
    assert trims[0].symbol == AAPL
    assert trims[0].reason is IntentReason.REBALANCE_TRIM

    cb_cuts, _ = plan_exposure_reductions(
        [p1, p2],
        marks,
        total_equity=Decimal("100000"),
        exposure_cap=Decimal("0.35"),
        breaker_active=True,
        allocation=PROFILE.allocation,
    )
    assert cb_cuts
    assert cb_cuts[0].symbol == MSFT
    assert cb_cuts[0].reason is IntentReason.CIRCUIT_BREAKER

    cand = size_position(
        AAPL,
        "technology",
        Decimal("100000"),
        Decimal("100"),
        Decimal("4"),
        PROFILE.sizing,
        PROFILE.stops,
    )
    assert cand is not None
    assessments = {
        AAPL: SignalAssessment(
            symbol=AAPL,
            entry_eligible=True,
            score=Decimal("0.15"),
            thesis_invalidated=False,
            rationale="ok",
        )
    }
    assert (
        select_entries(
            [cand],
            assessments,
            [],
            {},
            Decimal("100000"),
            Decimal("32000"),
            Decimal("0.70"),
            False,
            PROFILE.allocation,
            PROFILE.holdings,
            PROFILE.concentration,
        )
        == []
    )


def test_cushion_runner_three_tranche_lifecycle_and_runaway_cap() -> None:
    tp = WISE_PROFILE.take_profit
    pos = PositionRecord(
        symbol=AAPL,
        sector="technology",
        quantity=100,
        entry_price=Decimal("100.00"),
        entry_session=date(2026, 1, 2),
        initial_stop=Decimal("90.00"),
        current_stop=Decimal("90.00"),
        stage=PositionStage.ENTERED,
        sessions_held=5,
        highest_close=Decimal("105.00"),
    )
    # 1. Tranche 1 at +1.5R ($115): sells 20% (20 sh), hard stop -> breakeven ($100), SCALED_OUT.
    b_tp1 = Bar(
        symbol=AAPL,
        session=date(2026, 1, 12),
        open=Decimal("113"),
        high=Decimal("116"),
        low=Decimal("112"),
        close=Decimal("115.00"),
        volume=1000,
    )
    a1 = evaluate_position_risk(
        pos, b_tp1, Decimal("3.50"), Decimal("108.00"), False, WISE_PROFILE.stops, tp, Decimal("98")
    )
    assert a1.reason is IntentReason.TAKE_PROFIT_1
    assert a1.sell_shares == 20
    assert a1.updated_position is not None
    assert a1.updated_position.stage is PositionStage.SCALED_OUT
    assert a1.updated_position.current_stop == Decimal("100.00")

    # 2. Tranche 2 at +3.0R ($130): sells 25% of 80 (20 sh), promotes 60 sh to RUNNER!
    b_tp2 = Bar(
        symbol=AAPL,
        session=date(2026, 2, 2),
        open=Decimal("128"),
        high=Decimal("132"),
        low=Decimal("127"),
        close=Decimal("130.00"),
        volume=1000,
    )
    a2 = evaluate_position_risk(
        a1.updated_position,
        b_tp2,
        Decimal("4.00"),
        Decimal("120.00"),
        False,
        WISE_PROFILE.stops,
        tp,
        Decimal("105.00"),
    )
    assert a2.reason is IntentReason.TAKE_PROFIT_2
    assert a2.sell_shares == 20
    assert a2.updated_position is not None
    assert a2.updated_position.quantity == 60
    assert a2.updated_position.stage is PositionStage.RUNNER

    # 3. In RUNNER at +50% profit ($150 peak): survives a -12% pullback ($132) above SMA120 ($118)!
    runner_high = a2.updated_position.model_copy(update={"highest_close": Decimal("150.00")})
    b_pullback = Bar(
        symbol=AAPL,
        session=date(2026, 3, 2),
        open=Decimal("134"),
        high=Decimal("135"),
        low=Decimal("131"),
        close=Decimal("132.00"),
        volume=1000,
    )
    a_hold = evaluate_position_risk(
        runner_high,
        b_pullback,
        Decimal("4.00"),
        Decimal("140.00"),  # below SMA20! Ignored in RUNNER!
        True,  # thesis_invalidated ignored in RUNNER!
        WISE_PROFILE.stops,
        tp,
        Decimal("118.00"),  # above SMA120 -> holds!
    )
    assert a_hold.sell_shares == 0
    assert a_hold.updated_position is not None
    assert a_hold.updated_position.stage is PositionStage.RUNNER
    # Profit lock floor = 100 + 0.45 * 50 = 122.50; hard stop buffered 6% below (~116.56) >= 100.
    assert a_hold.updated_position.current_stop > Decimal("110.00")

    # 4. Exits RUNNER cleanly when close breaks below structural SMA120 ($118) or cushion floor.
    b_break = Bar(
        symbol=AAPL,
        session=date(2026, 3, 10),
        open=Decimal("117"),
        high=Decimal("118"),
        low=Decimal("115"),
        close=Decimal("116.00"),
        volume=1000,
    )
    a_exit = evaluate_position_risk(
        a_hold.updated_position,
        b_break,
        Decimal("4.00"),
        Decimal("125.00"),
        False,
        WISE_PROFILE.stops,
        tp,
        Decimal("118.00"),
    )
    assert a_exit.reason is IntentReason.TRAIL_STOP
    assert a_exit.sell_shares == 60

    # 5. Single-stock runaway cap (>15%) skims giant winner; >75% laggard-first trims weakest!
    giant = pos.model_copy(update={"quantity": 200, "entry_price": Decimal("50")})  # $20k = 20%
    laggard = PositionRecord(
        symbol=MSFT,
        sector="technology",
        quantity=580,
        entry_price=Decimal("100"),
        entry_session=date(2026, 1, 2),
        initial_stop=Decimal("90"),
        current_stop=Decimal("90"),
        sessions_held=10,
        highest_close=Decimal("101"),
    )
    reds, _ = plan_exposure_reductions(
        [giant, laggard],
        {AAPL: Decimal("100"), MSFT: Decimal("100")},  # total $78k on $100k equity
        total_equity=Decimal("100000"),
        exposure_cap=Decimal("0.70"),
        breaker_active=False,
        allocation=WISE_PROFILE.allocation,
        max_single_weight=Decimal("0.15"),
        trim_laggards_first=True,
    )
    assert any(r.symbol == AAPL and "single-stock" in r.rationale for r in reds)
