from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from toldyou_brain.core import (
    Bar,
    CorporateAction,
    DataQualityError,
    FundamentalPoint,
    LookAheadError,
    QualityGrade,
    RatePoint,
    min_quality,
    parse_symbol,
)
from toldyou_brain.data import (
    CsvDirBarProvider,
    CsvFundamentalsProvider,
    CsvRateProvider,
    MarketHistory,
    SyntheticBarProvider,
    SyntheticFundamentalsProvider,
    SyntheticRateProvider,
    decision_timestamps_utc,
    extract_edgar_eps_points,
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
    with pytest.raises(LookAheadError):
        view.ttm_eps(AAPL, up_to=future)
    with pytest.raises(LookAheadError):
        view.pe_ratio(AAPL, up_to=future)


def test_fundamental_point_and_edgar_xbrl_extraction() -> None:
    with pytest.raises(ValidationError, match="available_at"):
        FundamentalPoint(
            symbol=AAPL,
            period_start=date(2025, 1, 1),
            period_end=date(2025, 3, 31),
            available_at=date(2025, 3, 30),
            diluted_eps=Decimal("1.50"),
            form="10-Q",
        )

    facts_json = {
        "facts": {
            "us-gaap": {
                "EarningsPerShareDiluted": {
                    "units": {
                        "USD/shares": [
                            # Original Q1 filing at pre-split $4.00 EPS:
                            {
                                "start": "2024-01-01",
                                "end": "2024-03-31",
                                "filed": "2024-05-02",
                                "val": 4.0,
                                "form": "10-Q",
                            },
                            # Next year's comparative column retroactively restated to $1.00:
                            {
                                "start": "2024-01-01",
                                "end": "2024-03-31",
                                "filed": "2025-05-02",
                                "val": 1.0,
                                "form": "10-Q",
                            },
                            # Ignored YTD 6-month cumulative span (~181 days):
                            {
                                "start": "2024-01-01",
                                "end": "2024-06-30",
                                "filed": "2024-08-02",
                                "val": 3.5,
                                "form": "10-Q",
                            },
                        ]
                    }
                },
                # Loss quarter where ASC 260 omitted Diluted and reported only Basic:
                "EarningsPerShareBasic": {
                    "units": {
                        "USD / shares": [
                            {
                                "start": "2024-04-01",
                                "end": "2024-06-30",
                                "filed": "2024-08-02",
                                "val": -0.5,
                                "form": "10-Q",
                            }
                        ]
                    }
                },
            }
        }
    }
    pts = extract_edgar_eps_points(AAPL, facts_json, date(2024, 1, 1), date(2025, 12, 31))
    assert len(pts) == 2
    # Must preserve original $4.00 as filed on 2024-05-02, ignoring 2025 restatement!
    assert pts[0].available_at == date(2024, 5, 2)
    assert pts[0].diluted_eps == Decimal("4.0000")
    assert pts[1].diluted_eps == Decimal("-0.5000")


def test_market_view_ttm_eps_pe_no_lookahead_and_splits(tmp_path: Path) -> None:
    """Prove filing-date visibility, LTM stub math, split invariance, and CSV/Parquet round-trip."""
    bars = [
        Bar(
            symbol=AAPL,
            session=d,
            open=px,
            high=px,
            low=px,
            close=px,
            volume=1_000_000,
        )
        for d, px in [
            (date(2025, 1, 15), Decimal("80.00")),
            (date(2025, 2, 20), Decimal("80.00")),
            (date(2025, 5, 5), Decimal("90.00")),
            (date(2025, 6, 2), Decimal("45.00")),  # 2-for-1 split ex-date!
            (date(2026, 2, 2), Decimal("45.00")),  # >200 days stale without new filings
        ]
    ]
    split = CorporateAction(
        symbol=AAPL, ex_date=date(2025, 6, 2), split_ratio=Decimal(2), cash_dividend=Decimal(0)
    )
    rates = [RatePoint(session=b.session, annual_rate=Decimal("0.04")) for b in bars]
    fundamentals = [
        # Prior-year Q1 2024 ($1.00) + FY 2024 10-K ($4.00, filed Feb 20, 2025) + Q1 2025 ($1.50):
        FundamentalPoint(
            symbol=AAPL,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 3, 31),
            available_at=date(2024, 5, 3),
            diluted_eps=Decimal("1.00"),
            form="10-Q",
        ),
        FundamentalPoint(
            symbol=AAPL,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 12, 31),
            available_at=date(2025, 2, 20),
            diluted_eps=Decimal("4.00"),
            form="10-K",
        ),
        FundamentalPoint(
            symbol=AAPL,
            period_start=date(2025, 1, 1),
            period_end=date(2025, 3, 31),
            available_at=date(2025, 5, 5),
            diluted_eps=Decimal("1.50"),
            form="10-Q",
        ),
    ]
    history = MarketHistory(bars, rates, corporate_actions=[split], fundamentals=fundamentals)

    # 1. On 2025-01-15 (before FY2024 10-K is filed on Feb 20): FY2024 is NOT yet visible!
    assert history.view(date(2025, 1, 15)).ttm_eps(AAPL) is None
    assert history.view(date(2025, 1, 15)).pe_ratio(AAPL) is None

    # 2. On 2025-02-20 (filing day of FY2024 10-K): TTM EPS = 4.00, P/E = 80 / 4 = 20.00.
    assert history.view(date(2025, 2, 20)).ttm_eps(AAPL) == Decimal("4.00")
    assert history.view(date(2025, 2, 20)).pe_ratio(AAPL) == Decimal("20.00")

    # 3. On 2025-05-05 (Q1 2025 filed): LTM stub = 4.00 + 1.50 - 1.00 = 4.50, P/E = 90 / 4.5 = 20.
    assert history.view(date(2025, 5, 5)).ttm_eps(AAPL) == Decimal("4.50")
    assert history.view(date(2025, 5, 5)).pe_ratio(AAPL) == Decimal("20.00")

    # 4. On 2025-06-02 (2-for-1 split ex-date): raw close halves to 45.00 AND historical EPS
    #    halves to 2.25, keeping P/E invariant at 20.00!
    assert history.view(date(2025, 6, 2)).ttm_eps(AAPL) == Decimal("2.25")
    assert history.view(date(2025, 6, 2)).pe_ratio(AAPL) == Decimal("20.00")

    # 5. Stale fundamentals (>200 days after latest period_end) return None.
    assert history.view(date(2026, 2, 2)).pe_ratio(AAPL) is None

    # 6. CSV provider + Parquet snapshot persistence + tamper check.
    csv_dir = tmp_path / "fcsv"
    csv_dir.mkdir()
    assert (
        CsvFundamentalsProvider(csv_dir).fetch_fundamentals(
            [AAPL], date(2025, 1, 1), date(2025, 6, 5)
        )
        == []
    )
    (csv_dir / "fundamentals.csv").write_text(
        "symbol,period_start,period_end,available_at,diluted_eps,form\n"
        "AAPL,2024-01-01,2024-12-31,2025-02-20,4.00,10-K\n"
    )
    loaded_csv = CsvFundamentalsProvider(csv_dir).fetch_fundamentals(
        [AAPL], date(2025, 1, 1), date(2025, 6, 5)
    )
    assert len(loaded_csv) == 1

    syn_pts = SyntheticFundamentalsProvider().fetch_fundamentals(
        [AAPL, SPY], date(2025, 1, 1), date(2025, 12, 31)
    )
    assert syn_pts
    assert all(p.symbol == AAPL for p in syn_pts)

    b_two = bars[1:3]
    summary = validate_dataset(
        [
            Bar(
                symbol=AAPL,
                session=date(2025, 1, 2),
                open=Decimal(80),
                high=Decimal(80),
                low=Decimal(80),
                close=Decimal(80),
                volume=100,
            ),
            Bar(
                symbol=AAPL,
                session=date(2025, 1, 3),
                open=Decimal(80),
                high=Decimal(80),
                low=Decimal(80),
                close=Decimal(80),
                volume=100,
            ),
        ],
        [RatePoint(session=date(2025, 1, 2), annual_rate=Decimal("0.04"))],
        [AAPL],
        min_sessions=2,
        fundamentals=loaded_csv,
    )
    assert summary.fundamental_points == 1
    assert len(b_two) == 2
    snap_dir = tmp_path / "fstore"
    manifest = write_snapshot(
        snap_dir,
        [
            Bar(
                symbol=AAPL,
                session=date(2025, 1, 2),
                open=Decimal(80),
                high=Decimal(80),
                low=Decimal(80),
                close=Decimal(80),
                volume=100,
            ),
            Bar(
                symbol=AAPL,
                session=date(2025, 1, 3),
                open=Decimal(80),
                high=Decimal(80),
                low=Decimal(80),
                close=Decimal(80),
                volume=100,
            ),
        ],
        [RatePoint(session=date(2025, 1, 2), annual_rate=Decimal("0.04"))],
        summary,
        providers=["csv"],
        grades=[QualityGrade.RESEARCH],
        fundamentals=loaded_csv,
    )
    snap = load_snapshot(snap_dir, manifest.snapshot_id)
    assert len(snap.fundamentals) == 1
    (snap_dir / "snapshots" / manifest.snapshot_id / "fundamentals.parquet").write_bytes(b"bad")
    with pytest.raises(DataQualityError, match=r"fundamentals\.parquet"):
        load_snapshot(snap_dir, manifest.snapshot_id)
