"""Data providers: local CSV, synthetic offline generator, Yahoo Finance, and FRED CSV."""

import csv
import hashlib
import io
import urllib.request
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Protocol

import numpy as np

from toldyou_brain.core import Bar, DataQualityError, QualityGrade, RatePoint, Symbol, to_decimal


class BarProvider(Protocol):
    """Interface implemented by every market bar source."""

    @property
    def name(self) -> str: ...

    @property
    def quality_grade(self) -> QualityGrade: ...

    def fetch_bars(self, symbols: Sequence[Symbol], start: date, end: date) -> list[Bar]: ...


class RateProvider(Protocol):
    """Interface implemented by risk-free cash yield sources."""

    @property
    def name(self) -> str: ...

    @property
    def quality_grade(self) -> QualityGrade: ...

    def fetch_rates(self, series_id: str, start: date, end: date) -> list[RatePoint]: ...


def _weekdays(start: date, end: date) -> list[date]:
    days: list[date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _quant4(value: float) -> Decimal:
    return Decimal(f"{value:.4f}")


class SyntheticBarProvider:
    """Deterministic offline bar generator for fast tests and offline smoke runs."""

    name = "synthetic"
    quality_grade = QualityGrade.PROTOTYPE

    def __init__(self, base_seed: int = 20261130) -> None:
        self._base_seed = base_seed

    def fetch_bars(self, symbols: Sequence[Symbol], start: date, end: date) -> list[Bar]:
        sessions = _weekdays(start, end)
        bars: list[Bar] = []
        for symbol in sorted(set(symbols)):
            digest = hashlib.sha256(f"{self._base_seed}:{symbol}".encode()).digest()
            seed = int.from_bytes(digest[:8], "big")
            rng = np.random.default_rng(seed)

            is_bench = symbol == "SPY"
            drift = 0.00055 if is_bench else float(rng.uniform(0.0002, 0.0011))
            vol = 0.009 if is_bench else float(rng.uniform(0.011, 0.021))
            price = 450.0 if is_bench else float(rng.uniform(75.0, 320.0))

            for idx, session in enumerate(sessions):
                # Mild regime wave so some names trend, pull back, and rotate over a year.
                wave = 0.0004 * float(np.sin((idx + (seed % 50)) / 28.0))
                ret = float(rng.normal(drift + wave, vol))
                open_gap = float(rng.normal(0.0, vol * 0.35))
                open_px = max(5.0, price * (1.0 + open_gap))
                close_px = max(5.0, open_px * (1.0 + ret))
                intraday_span = abs(float(rng.normal(0.0, vol * 0.75)))
                high_px = max(open_px, close_px) * (1.0 + intraday_span)
                low_px = max(1.0, min(open_px, close_px) * (1.0 - intraday_span))
                volume = int(rng.integers(3_000_000, 45_000_000))

                o_dec = _quant4(open_px)
                c_dec = _quant4(close_px)
                h_dec = max(_quant4(high_px), o_dec, c_dec)
                l_dec = min(_quant4(low_px), o_dec, c_dec)
                bars.append(
                    Bar(
                        symbol=symbol,
                        session=session,
                        open=o_dec,
                        high=h_dec,
                        low=l_dec,
                        close=c_dec,
                        volume=volume,
                    )
                )
                price = close_px
        return bars


class SyntheticRateProvider:
    """Deterministic offline T-bill yield series (~4.25% annualised)."""

    name = "synthetic-rates"
    quality_grade = QualityGrade.PROTOTYPE

    def __init__(self, annual_rate: Decimal = Decimal("0.0425")) -> None:
        self._annual_rate = annual_rate

    def fetch_rates(self, series_id: str, start: date, end: date) -> list[RatePoint]:
        _ = series_id
        return [
            RatePoint(session=session, annual_rate=self._annual_rate)
            for session in _weekdays(start, end)
        ]


class CsvDirBarProvider:
    """Read ``<directory>/<SYMBOL>.csv`` with columns ``session,open,high,low,close,volume``."""

    name = "local-csv"
    quality_grade = QualityGrade.RESEARCH

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def fetch_bars(self, symbols: Sequence[Symbol], start: date, end: date) -> list[Bar]:
        bars: list[Bar] = []
        for symbol in sorted(set(symbols)):
            path = self._directory / f"{symbol}.csv"
            if not path.exists():
                raise DataQualityError(f"missing CSV file for {symbol}: {path}")
            with path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    session = date.fromisoformat(row["session"].strip())
                    if start <= session <= end:
                        bars.append(
                            Bar(
                                symbol=symbol,
                                session=session,
                                open=to_decimal(row["open"].strip()),
                                high=to_decimal(row["high"].strip()),
                                low=to_decimal(row["low"].strip()),
                                close=to_decimal(row["close"].strip()),
                                volume=int(row["volume"].strip()),
                            )
                        )
        return bars


class CsvRateProvider:
    """Read ``<directory>/rates.csv`` with columns ``session,annual_rate``."""

    name = "local-csv-rates"
    quality_grade = QualityGrade.RESEARCH

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def fetch_rates(self, series_id: str, start: date, end: date) -> list[RatePoint]:
        _ = series_id
        path = self._directory / "rates.csv"
        if not path.exists():
            raise DataQualityError(f"missing rates CSV file: {path}")
        points: list[RatePoint] = []
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                session = date.fromisoformat(row["session"].strip())
                if start <= session <= end:
                    points.append(
                        RatePoint(
                            session=session,
                            annual_rate=to_decimal(row["annual_rate"].strip()),
                        )
                    )
        return points


class YFinanceBarProvider:
    """Yahoo Finance daily total-return-adjusted bars (free, zero API key, prototype grade)."""

    name = "yfinance"
    quality_grade = QualityGrade.PROTOTYPE

    def fetch_bars(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> list[Bar]:  # pragma: no cover - network adapter
        import yfinance as yf  # type: ignore[import-untyped]

        bars: list[Bar] = []
        end_exclusive = (end + timedelta(days=1)).isoformat()
        for symbol in sorted(set(symbols)):
            yf_ticker = str(symbol).replace(".", "-")
            history = yf.Ticker(yf_ticker).history(
                start=start.isoformat(),
                end=end_exclusive,
                interval="1d",
                auto_adjust=True,
            )
            if history.empty:
                raise DataQualityError(f"yfinance returned no rows for {symbol}")
            for ts, row in history.iterrows():
                session = ts.date()
                if not (start <= session <= end):
                    continue
                open_f = float(row["Open"])
                high_f = float(row["High"])
                low_f = float(row["Low"])
                close_f = float(row["Close"])
                vol_i = max(0, int(row["Volume"]))
                if min(open_f, high_f, low_f, close_f) <= 0:
                    raise DataQualityError(f"non-positive price from yfinance for {symbol} on {session}")
                o_dec = _quant4(open_f)
                c_dec = _quant4(close_f)
                h_dec = max(_quant4(high_f), o_dec, c_dec)
                l_dec = min(_quant4(low_f), o_dec, c_dec)
                bars.append(
                    Bar(
                        symbol=symbol,
                        session=session,
                        open=o_dec,
                        high=h_dec,
                        low=l_dec,
                        close=c_dec,
                        volume=vol_i,
                    )
                )
        return bars


class FredCsvRateProvider:
    """Public keyless FRED CSV endpoint (e.g. ``FRED:DTB3``), falling back to Yahoo ``^IRX``."""

    name = "fred-csv"
    quality_grade = QualityGrade.VALIDATED

    def fetch_rates(
        self, series_id: str, start: date, end: date
    ) -> list[RatePoint]:  # pragma: no cover - network adapter
        code = series_id.split(":", maxsplit=1)[-1]
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={code}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ToldYou-Brain/0.1"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8")
            return parse_fred_csv(body, start=start, end=end)
        except Exception:
            import yfinance as yf

            hist = yf.Ticker("^IRX").history(
                start=start.isoformat(),
                end=(end + timedelta(days=1)).isoformat(),
                interval="1d",
            )
            points: list[RatePoint] = []
            for ts, row in hist.iterrows():
                session = ts.date()
                if start <= session <= end and float(row["Close"]) >= 0:
                    pct = Decimal(f"{float(row['Close']):.4f}") / Decimal(100)
                    points.append(RatePoint(session=session, annual_rate=min(Decimal(1), pct)))
            if not points:
                raise DataQualityError("unable to fetch cash yield from FRED or ^IRX") from None
            return points


def parse_fred_csv(csv_text: str, start: date, end: date) -> list[RatePoint]:
    """Parse FRED CSV text (``DATE,<SERIES>`` where values are percent e.g. ``4.35`` or ``.``)."""
    reader = csv.reader(io.StringIO(csv_text))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise DataQualityError("invalid FRED CSV header")
    points: list[RatePoint] = []
    for row in reader:
        if len(row) < 2:
            continue
        raw_date, raw_val = row[0].strip(), row[1].strip()
        if not raw_val or raw_val == ".":
            continue
        session = date.fromisoformat(raw_date)
        if start <= session <= end:
            pct = to_decimal(raw_val) / Decimal(100)
            clamped = max(Decimal(0), min(Decimal(1), pct))
            points.append(RatePoint(session=session, annual_rate=clamped))
    if not points:
        raise DataQualityError(f"no valid FRED rate observations between {start} and {end}")
    return points
