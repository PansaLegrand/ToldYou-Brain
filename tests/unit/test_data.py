from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from toldyou_brain.core import (
    Bar,
    CorporateAction,
    DataQualityError,
    LookAheadError,
    QualityGrade,
    RatePoint,
    min_quality,
    parse_symbol,
)
from toldyou_brain.data import (
    CsvDirBarProvider,
    CsvRateProvider,
    MarketHistory,
    SyntheticBarProvider,
    SyntheticRateProvider,
    decision_timestamps_utc,
    is_nyse_session,
    load_snapshot,
    next_nyse_session,
    nyse_sessions,
    parse_fred_csv,
    resolve_data_dir,
    validate_dataset,
    write_snapshot,
)

AAPL = parse_symbol("AAPL")
SPY = parse_symbol("SPY")


def test_nyse_calendar_holidays_and_friday_expiry() -> None:
    # 2026-11-26 is US Thanksgiving (closed); Friday 11-27 is open; next session is Monday 11-30.
    assert is_nyse_session(date(2026, 11, 26)) is False
    assert is_nyse_session(date(2026, 11, 27)) is True
    assert next_nyse_session(date(2026, 11, 25)) == date(2026, 11, 27)
    assert next_nyse_session(date(2026, 11, 27)) == date(2026, 11, 30)
    assert nyse_sessions(date(2026, 11, 30), date(2026, 11, 20)) == ()

    created, valid_until = decision_timestamps_utc(date(2026, 11, 27))
    assert created.date() == date(2026, 11, 27)
    assert valid_until.date() == date(2026, 11, 30)


def test_aapl_2020_4_for_1_split_point_in_time_golden() -> None:
    """Golden test: AAPL 2020-08-31 4-for-1 split has zero look-ahead before ex_date."""
    b_pre = Bar(
        symbol=AAPL,
        session=date(2020, 8, 28),
        open=Decimal("504.05"),
        high=Decimal("505.77"),
        low=Decimal("498.31"),
        close=Decimal("499.23"),
        volume=46_907_400,
    )
    b_post = Bar(
        symbol=AAPL,
        session=date(2020, 8, 31),
        open=Decimal("127.58"),
        high=Decimal("131.00"),
        low=Decimal("126.00"),
        close=Decimal("129.04"),
        volume=225_702_700,
    )
    split = CorporateAction(
        symbol=AAPL,
        ex_date=date(2020, 8, 31),
        split_ratio=Decimal(4),
        cash_dividend=Decimal(0),
    )
    rates = [
        RatePoint(session=date(2020, 8, 28), annual_rate=Decimal("0.001")),
        RatePoint(session=date(2020, 8, 31), annual_rate=Decimal("0.001")),
    ]
    # Quality gate must allow the -74% raw close drop because split_ratio=4 explains it!
    summary = validate_dataset(
        [b_pre, b_post], rates, [AAPL], min_sessions=2, corporate_actions=[split]
    )
    assert summary.corporate_actions == 1

    history = MarketHistory([b_pre, b_post], rates, corporate_actions=[split])

    # As of Friday 2020-08-28 (before split): AAPL close must still be unadjusted 499.23!
    pre_view = history.view(as_of=date(2020, 8, 28))
    assert pre_view.latest_bar(AAPL, adjusted=True) == b_pre

    # As of Monday 2020-08-31 (on ex_date): Friday's adjusted close becomes 499.23 / 4 = 124.8075,
    # while Monday's adjusted close equals Monday's raw traded close 129.04.
    post_view = history.view(as_of=date(2020, 8, 31))
    adj_bars = post_view.bars(AAPL, adjusted=True)
    assert adj_bars[0].close == Decimal("124.807500")
    assert adj_bars[1].close == Decimal("129.04")
    # Raw bar on Friday remains 499.23 when adjusted=False.
    assert post_view.bars(AAPL, adjusted=False)[0].close == Decimal("499.23")


def test_min_quality() -> None:
    assert min_quality([]) is QualityGrade.PROTOTYPE
    assert min_quality([QualityGrade.VALIDATED, QualityGrade.RESEARCH]) is QualityGrade.RESEARCH


def test_resolve_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert resolve_data_dir(tmp_path) == tmp_path.resolve()
    monkeypatch.setenv("TOLDYOU_DATA_DIR", str(tmp_path / "env_data"))
    assert resolve_data_dir() == (tmp_path / "env_data").resolve()
    monkeypatch.delenv("TOLDYOU_DATA_DIR", raising=False)
    assert resolve_data_dir().name == "data"


def test_parse_fred_csv() -> None:
    csv_text = "observation_date,DTB3\n2026-01-02,.\n2026-01-05,4.32\n2026-01-06,4.35\n"
    pts = parse_fred_csv(csv_text, start=date(2026, 1, 1), end=date(2026, 1, 10))
    assert len(pts) == 2
    assert pts[0].annual_rate == Decimal("0.0432")

    with pytest.raises(DataQualityError, match="header"):
        parse_fred_csv("bad\n", start=date(2026, 1, 1), end=date(2026, 1, 10))
    with pytest.raises(DataQualityError, match="no valid FRED"):
        parse_fred_csv("DATE,DTB3\n2026-01-02,.\n", start=date(2026, 1, 1), end=date(2026, 1, 10))


def test_csv_providers_and_snapshot_tamper_detection(tmp_path: Path) -> None:
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    for sym, px in [("AAPL", "210.00"), ("SPY", "520.00")]:
        (csv_dir / f"{sym}.csv").write_text(
            "session,open,high,low,close,volume\n"
            f"2026-01-02,{px},{px},{px},{px},1000000\n"
            f"2026-01-05,{px},{px},{px},{px},1000000\n"
        )
    (csv_dir / "corporate_actions.csv").write_text(
        "symbol,ex_date,split_ratio,cash_dividend\nAAPL,2026-01-05,1,0.25\n"
    )
    (csv_dir / "rates.csv").write_text(
        "session,annual_rate\n2026-01-02,0.0400\n2026-01-05,0.0410\n"
    )

    bars, actions = CsvDirBarProvider(csv_dir).fetch_bars_and_actions(
        [AAPL, SPY], date(2026, 1, 1), date(2026, 1, 10)
    )
    rates = CsvRateProvider(csv_dir).fetch_rates("FRED:DTB3", date(2026, 1, 1), date(2026, 1, 10))
    summary = validate_dataset(bars, rates, [AAPL, SPY], min_sessions=2, corporate_actions=actions)

    store_dir = tmp_path / "store"
    manifest = write_snapshot(
        store_dir,
        bars,
        rates,
        summary,
        providers=["local-csv"],
        grades=[QualityGrade.RESEARCH],
        corporate_actions=actions,
    )
    loaded = load_snapshot(store_dir)
    assert loaded.manifest.snapshot_id == manifest.snapshot_id
    assert len(loaded.corporate_actions) == 1

    bars_file = store_dir / "snapshots" / manifest.snapshot_id / "bars.parquet"
    bars_file.write_bytes(b"corrupted")
    with pytest.raises(DataQualityError, match="SHA-256 mismatch"):
        load_snapshot(store_dir, manifest.snapshot_id)

    with pytest.raises(DataQualityError, match="missing CSV"):
        CsvDirBarProvider(csv_dir).fetch_bars_and_actions(
            [parse_symbol("MSFT")], date(2026, 1, 1), date(2026, 1, 10)
        )


def test_quality_gate_rejects_bad_datasets() -> None:
    b1 = Bar(
        symbol=AAPL,
        session=date(2026, 1, 2),
        open=Decimal(100),
        high=Decimal(101),
        low=Decimal(99),
        close=Decimal(100),
        volume=100,
    )
    r1 = RatePoint(session=date(2026, 1, 2), annual_rate=Decimal("0.04"))

    with pytest.raises(DataQualityError, match="empty"):
        validate_dataset([], [r1], [AAPL], min_sessions=1)
    with pytest.raises(DataQualityError, match="cash rate"):
        validate_dataset([b1], [], [AAPL], min_sessions=1)
    with pytest.raises(DataQualityError, match="missing required"):
        validate_dataset([b1], [r1], [AAPL, SPY], min_sessions=1)
    with pytest.raises(DataQualityError, match="fewer than required"):
        validate_dataset([b1], [r1], [AAPL], min_sessions=2)
    with pytest.raises(DataQualityError, match="duplicate bar"):
        validate_dataset([b1, b1], [r1], [AAPL], min_sessions=1)
    with pytest.raises(DataQualityError, match="duplicate rate"):
        validate_dataset([b1], [r1, r1], [AAPL], min_sessions=1)

    # Sunday bar rejected by NYSE calendar check.
    sunday_bar = Bar(
        symbol=AAPL,
        session=date(2026, 1, 4),
        open=Decimal(100),
        high=Decimal(101),
        low=Decimal(99),
        close=Decimal(100),
        volume=100,
    )
    with pytest.raises(DataQualityError, match="non-NYSE"):
        validate_dataset([b1, sunday_bar], [r1], [AAPL], min_sessions=2)

    # Missing NYSE session (skipping Monday 2026-01-05 straight to Tuesday 2026-01-06).
    b_tue = Bar(
        symbol=AAPL,
        session=date(2026, 1, 6),
        open=Decimal(100),
        high=Decimal(101),
        low=Decimal(99),
        close=Decimal(100),
        volume=100,
    )
    with pytest.raises(DataQualityError, match="missing 1 NYSE"):
        validate_dataset([b1, b_tue], [r1], [AAPL], min_sessions=2)

    jump = Bar(
        symbol=AAPL,
        session=date(2026, 1, 5),
        open=Decimal(200),
        high=Decimal(200),
        low=Decimal(200),
        close=Decimal(200),
        volume=100,
    )
    with pytest.raises(DataQualityError, match="single-day move"):
        validate_dataset([b1, jump], [r1], [AAPL], min_sessions=2)


def test_market_view_blocks_lookahead() -> None:
    bars, _ = SyntheticBarProvider().fetch_bars_and_actions(
        [AAPL, SPY], date(2026, 1, 1), date(2026, 1, 25)
    )
    rates = SyntheticRateProvider().fetch_rates("DTB3", date(2026, 1, 1), date(2026, 1, 25))
    history = MarketHistory(bars, rates)
    mid = history.sessions[5]
    future = history.sessions[6]

    view = history.view(as_of=mid)
    visible = view.bars(AAPL)
    assert all(b.session <= mid for b in visible)
    assert view.bars(AAPL, lookback=0) == ()
    assert view.bars(parse_symbol("MSFT")) == ()

    with pytest.raises(LookAheadError):
        view.bars(AAPL, up_to=future)
    with pytest.raises(LookAheadError):
        view.cash_rate(up_to=future)
