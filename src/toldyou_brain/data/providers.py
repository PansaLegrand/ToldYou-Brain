"""Data providers: local CSV, synthetic NYSE generator, Yahoo Finance, and FRED CSV."""

import csv
import hashlib
import io
import time
import urllib.request
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Protocol

import numpy as np

from toldyou_brain.core import (
    Bar,
    CorporateAction,
    DataQualityError,
    QualityGrade,
    RatePoint,
    Symbol,
    to_decimal,
)
from toldyou_brain.data.calendar import nyse_sessions


class BarProvider(Protocol):
    """Interface implemented by every market bar and corporate-action source."""

    @property
    def name(self) -> str: ...

    @property
    def quality_grade(self) -> QualityGrade: ...

    def fetch_bars_and_actions(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> tuple[list[Bar], list[CorporateAction]]: ...


class RateProvider(Protocol):
    """Interface implemented by risk-free cash yield sources."""

    @property
    def name(self) -> str: ...

    @property
    def quality_grade(self) -> QualityGrade: ...

    def fetch_rates(self, series_id: str, start: date, end: date) -> list[RatePoint]: ...


def _quant4(value: float | Decimal) -> Decimal:
    return Decimal(f"{float(value):.4f}")


class SyntheticBarProvider:
    """Deterministic offline NYSE-calendar bar generator for fast tests and smoke runs."""

    name = "synthetic"
    quality_grade = QualityGrade.PROTOTYPE

    def __init__(self, base_seed: int = 20261130) -> None:
        self._base_seed = base_seed

    def fetch_bars_and_actions(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> tuple[list[Bar], list[CorporateAction]]:
        sessions = nyse_sessions(start, end)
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
        return bars, []


class SyntheticRateProvider:
    """Deterministic offline T-bill yield series (~4.25% annualised) on NYSE sessions."""

    name = "synthetic-rates"
    quality_grade = QualityGrade.PROTOTYPE

    def __init__(self, annual_rate: Decimal = Decimal("0.0425")) -> None:
        self._annual_rate = annual_rate

    def fetch_rates(self, series_id: str, start: date, end: date) -> list[RatePoint]:
        _ = series_id
        return [
            RatePoint(session=session, annual_rate=self._annual_rate)
            for session in nyse_sessions(start, end)
        ]


class CsvDirBarProvider:
    """Read ``<directory>/<SYMBOL>.csv`` and optional ``<directory>/corporate_actions.csv``."""

    name = "local-csv"
    quality_grade = QualityGrade.RESEARCH

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def fetch_bars_and_actions(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> tuple[list[Bar], list[CorporateAction]]:
        requested = set(symbols)
        bars: list[Bar] = []
        for symbol in sorted(requested):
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

        actions: list[CorporateAction] = []
        actions_path = self._directory / "corporate_actions.csv"
        if actions_path.exists():
            with actions_path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    sym_raw = row["symbol"].strip()
                    ex_dt = date.fromisoformat(row["ex_date"].strip())
                    act = CorporateAction(
                        symbol=Symbol(sym_raw),
                        ex_date=ex_dt,
                        split_ratio=to_decimal(row.get("split_ratio", "1").strip() or "1"),
                        cash_dividend=to_decimal(row.get("cash_dividend", "0").strip() or "0"),
                    )
                    if act.symbol in requested and start <= act.ex_date <= end:
                        actions.append(act)
        return bars, actions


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
    """Yahoo Finance raw unadjusted OHLCV + splits/dividends (free, 0 API key, prototype grade).

    Persists per-symbol raw Parquet files under ``cache_dir`` (``$TOLDYOU_DATA_DIR/raw/yfinance``)
    so successful symbol downloads are cached immediately and never re-fetched unnecessarily.
    """

    name = "yfinance"
    quality_grade = QualityGrade.PROTOTYPE

    def __init__(self, cache_dir: Path | None = None) -> None:
        self._cache_dir = cache_dir

    def _load_cached(
        self, symbol: Symbol, start: date, end: date
    ) -> tuple[list[Bar], list[CorporateAction]] | None:  # pragma: no cover - network cache
        if self._cache_dir is None:
            return None
        import polars as pl

        b_path = self._cache_dir / f"{symbol}_bars.parquet"
        a_path = self._cache_dir / f"{symbol}_actions.parquet"
        if not b_path.exists() or not a_path.exists():
            return None
        b_df = pl.read_parquet(b_path)
        if b_df.is_empty():
            return None
        sessions = [date.fromisoformat(s) for s in b_df["session"].to_list()]
        if min(sessions) > start + timedelta(days=7) or max(sessions) < end:
            return None
        sym_bars = [
            Bar(
                symbol=symbol,
                session=date.fromisoformat(r["session"]),
                open=to_decimal(r["open"]),
                high=to_decimal(r["high"]),
                low=to_decimal(r["low"]),
                close=to_decimal(r["close"]),
                volume=int(r["volume"]),
            )
            for r in b_df.iter_rows(named=True)
            if start <= date.fromisoformat(r["session"]) <= end
        ]
        a_df = pl.read_parquet(a_path)
        sym_acts = [
            CorporateAction(
                symbol=symbol,
                ex_date=date.fromisoformat(r["ex_date"]),
                split_ratio=to_decimal(r["split_ratio"]),
                cash_dividend=to_decimal(r["cash_dividend"]),
            )
            for r in a_df.iter_rows(named=True)
            if start <= date.fromisoformat(r["ex_date"]) <= end
        ]
        return sym_bars, sym_acts

    def _save_cached(
        self, symbol: Symbol, sym_bars: list[Bar], sym_acts: list[CorporateAction]
    ) -> None:  # pragma: no cover - network cache
        if self._cache_dir is None:
            return
        import polars as pl

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        pl.DataFrame(
            {
                "session": [b.session.isoformat() for b in sym_bars],
                "open": [format(b.open, "f") for b in sym_bars],
                "high": [format(b.high, "f") for b in sym_bars],
                "low": [format(b.low, "f") for b in sym_bars],
                "close": [format(b.close, "f") for b in sym_bars],
                "volume": [b.volume for b in sym_bars],
            }
        ).write_parquet(self._cache_dir / f"{symbol}_bars.parquet")
        if sym_acts:
            pl.DataFrame(
                {
                    "ex_date": [a.ex_date.isoformat() for a in sym_acts],
                    "split_ratio": [format(a.split_ratio, "f") for a in sym_acts],
                    "cash_dividend": [format(a.cash_dividend, "f") for a in sym_acts],
                }
            ).write_parquet(self._cache_dir / f"{symbol}_actions.parquet")
        else:
            pl.DataFrame(
                schema={
                    "ex_date": pl.String,
                    "split_ratio": pl.String,
                    "cash_dividend": pl.String,
                }
            ).write_parquet(self._cache_dir / f"{symbol}_actions.parquet")

    def fetch_bars_and_actions(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> tuple[list[Bar], list[CorporateAction]]:  # pragma: no cover - network adapter
        import yfinance as yf  # type: ignore[import-untyped]

        bars: list[Bar] = []
        actions: list[CorporateAction] = []
        end_exclusive = (end + timedelta(days=1)).isoformat()

        for symbol in sorted(set(symbols)):
            cached = self._load_cached(symbol, start, end)
            if cached is not None:
                bars.extend(cached[0])
                actions.extend(cached[1])
                continue

            yf_ticker = str(symbol).replace(".", "-")
            history = None
            last_err: Exception | None = None
            for attempt in range(4):
                try:
                    cand = yf.Ticker(yf_ticker).history(
                        start=start.isoformat(),
                        end=end_exclusive,
                        interval="1d",
                        auto_adjust=False,
                        actions=True,
                        timeout=8,
                    )
                    if cand is not None and not cand.empty:
                        history = cand
                        break
                except Exception as exc:
                    last_err = exc
                time.sleep(0.6 * (attempt + 1))

            if history is None or history.empty:
                raise DataQualityError(f"yfinance returned no rows for {symbol}: {last_err}")

            raw_rows: list[tuple[date, float, float, float, float, int, float, float]] = []
            splits_in_window: list[tuple[date, float]] = []

            for ts, row in history.iterrows():
                session = ts.date()
                if not (start <= session <= end):
                    continue
                open_f = float(row["Open"])
                high_f = float(row["High"])
                low_f = float(row["Low"])
                close_f = float(row["Close"])
                vol_i = max(0, int(row["Volume"]))
                div_f = float(row["Dividends"]) if "Dividends" in row else 0.0
                split_f = float(row["Stock Splits"]) if "Stock Splits" in row else 0.0
                if min(open_f, high_f, low_f, close_f) <= 0:
                    raise DataQualityError(
                        f"non-positive price from yfinance for {symbol} on {session}"
                    )
                if split_f > 0 and abs(split_f - 1.0) > 1e-6:
                    splits_in_window.append((session, split_f))
                raw_rows.append((session, open_f, high_f, low_f, close_f, vol_i, div_f, split_f))

            sym_bars: list[Bar] = []
            sym_acts: list[CorporateAction] = []
            for session, open_f, high_f, low_f, close_f, vol_i, div_f, split_f in raw_rows:
                later_split_mult = 1.0
                for split_dt, ratio in splits_in_window:
                    if session < split_dt:
                        later_split_mult *= ratio

                o_dec = _quant4(open_f * later_split_mult)
                c_dec = _quant4(close_f * later_split_mult)
                h_dec = max(_quant4(high_f * later_split_mult), o_dec, c_dec)
                l_dec = min(_quant4(low_f * later_split_mult), o_dec, c_dec)
                unadj_vol = max(0, round(vol_i / later_split_mult))

                sym_bars.append(
                    Bar(
                        symbol=symbol,
                        session=session,
                        open=o_dec,
                        high=h_dec,
                        low=l_dec,
                        close=c_dec,
                        volume=unadj_vol,
                    )
                )

                has_split = split_f > 0 and abs(split_f - 1.0) > 1e-6
                has_div = div_f > 0
                if has_split or has_div:
                    sym_acts.append(
                        CorporateAction(
                            symbol=symbol,
                            ex_date=session,
                            split_ratio=_quant4(split_f) if has_split else Decimal(1),
                            cash_dividend=_quant4(div_f * later_split_mult)
                            if has_div
                            else Decimal(0),
                        )
                    )
            self._save_cached(symbol, sym_bars, sym_acts)
            bars.extend(sym_bars)
            actions.extend(sym_acts)
        return bars, actions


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
