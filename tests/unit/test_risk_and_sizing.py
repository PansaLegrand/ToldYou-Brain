from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from toldyou_brain.config import load_profile
from toldyou_brain.contracts import IntentReason, PositionRecord, PositionStage
from toldyou_brain.core import Bar, parse_symbol
from toldyou_brain.features import atr, momentum_return, sma
from toldyou_brain.portfolio import select_entries, size_position
from toldyou_brain.risk import (
    evaluate_circuit_breaker,
    evaluate_position_risk,
    plan_exposure_reductions,
)
from toldyou_brain.signals import SignalAssessment, UnknownStrategyError, get_strategy

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO_ROOT / "profiles" / "core70.toml")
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
        sector="consumer-tech",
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
    b1 = Bar(
        symbol=AAPL,
        session=date(2026, 1, 2),
        open=Decimal(100),
        high=Decimal(104),
        low=Decimal(98),
        close=Decimal(102),
        volume=100,
    )
    b2 = Bar(
        symbol=AAPL,
        session=date(2026, 1, 5),
        open=Decimal(102),
        high=Decimal(108),
        low=Decimal(101),
        close=Decimal(107),
        volume=100,
    )
    assert sma([b1], 2) is None
    assert sma([b1, b2], 2) == Decimal("104.5")
    assert atr([b1], 1) is None
    assert atr([b1, b2], 1) == Decimal("7")
    assert momentum_return([b1], 1) is None
    assert momentum_return([b1, b2], 1) == Decimal("5") / Decimal("102")

    with pytest.raises(ValueError, match="positive"):
        sma([b1], 0)
    with pytest.raises(ValueError, match="positive"):
        atr([b1], 0)
    with pytest.raises(ValueError, match="positive"):
        momentum_return([b1], 0)
    with pytest.raises(UnknownStrategyError):
        get_strategy("nonexistent")


def test_circuit_breaker_trip_and_staged_recovery() -> None:
    # 6% drawdown trips breaker -> 35% exposure cap.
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

    # Still in 4% drawdown and bearish regime -> stays at 35%.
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

    # Regime turns bullish -> step 1 of 2 -> 52.5% cap.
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

    # Next session -> step 2 of 2 -> clears back to 70%.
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
        sector="consumer-tech",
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

    # 2. Trail stop triggered when close drops below 20d MA in SCALED_OUT.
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

    # 3. Thesis stop exits immediately.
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

    # 4. Time stop after 60 sessions in ENTERED.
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
        sector="consumer-tech",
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
        sector="software",
        quantity=300,
        entry_price=Decimal("100"),
        entry_session=date(2026, 1, 2),
        initial_stop=Decimal("90"),
        current_stop=Decimal("90"),
        sessions_held=10,
        highest_close=Decimal("105"),
    )
    # Stock value = 400*120 + 300*100 = 78,000 on 100,000 equity (78% > 75% trim_above).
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
    assert trims[0].symbol == AAPL  # largest gainer trimmed first
    assert trims[0].reason is IntentReason.REBALANCE_TRIM

    # Circuit breaker cuts weakest first (MSFT at 0% before AAPL at +20%).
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

    # Selection never breaches 30% cash floor or breaker block.
    cand = size_position(
        AAPL,
        "consumer-tech",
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
            Decimal("32000"),  # only $2k above $30k floor, less than cand.notional
            Decimal("0.70"),
            False,
            PROFILE.allocation,
            PROFILE.holdings,
            PROFILE.concentration,
        )
        == []
    )
