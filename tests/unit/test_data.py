from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from toldyou_brain.core import (
    Bar,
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
    load_snapshot,
    parse_fred_csv,
    resolve_data_dir,
    validate_dataset,
    write_snapshot,
)

AAPL = parse_symbol("AAPL")
SPY = parse_symbol("SPY")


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
    (csv_dir / "rates.csv").write_text(
        "session,annual_rate\n2026-01-02,0.0400\n2026-01-05,0.0410\n"
    )

    bars = CsvDirBarProvider(csv_dir).fetch_bars([AAPL, SPY], date(2026, 1, 1), date(2026, 1, 10))
    rates = CsvRateProvider(csv_dir).fetch_rates("FRED:DTB3", date(2026, 1, 1), date(2026, 1, 10))
    summary = validate_dataset(bars, rates, [AAPL, SPY], min_sessions=2)

    store_dir = tmp_path / "store"
    manifest = write_snapshot(
        store_dir,
        bars,
        rates,
        summary,
        providers=["local-csv"],
        grades=[QualityGrade.RESEARCH],
    )
    loaded = load_snapshot(store_dir)
    assert loaded.manifest.snapshot_id == manifest.snapshot_id
    assert len(loaded.bars) == 4

    # Corrupting bars.parquet must trigger DataQualityError on load.
    bars_file = store_dir / "snapshots" / manifest.snapshot_id / "bars.parquet"
    bars_file.write_bytes(b"corrupted")
    with pytest.raises(DataQualityError, match="SHA-256 mismatch"):
        load_snapshot(store_dir, manifest.snapshot_id)

    with pytest.raises(DataQualityError, match="missing CSV"):
        CsvDirBarProvider(csv_dir).fetch_bars(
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
    bars = SyntheticBarProvider().fetch_bars([AAPL, SPY], date(2026, 1, 1), date(2026, 1, 20))
    rates = SyntheticRateProvider().fetch_rates("DTB3", date(2026, 1, 1), date(2026, 1, 20))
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
