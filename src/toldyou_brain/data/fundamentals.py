"""Point-in-time SEC EDGAR XBRL fundamentals provider (keyed strictly by filing date)."""

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import polars as pl
import requests

from toldyou_brain.core import (
    DataQualityError,
    FundamentalPoint,
    QualityGrade,
    Symbol,
    to_decimal,
)

_EPS_CONCEPTS = (
    "EarningsPerShareDiluted",
    "IncomeLossFromContinuingOperationsPerDilutedShare",
    "EarningsPerShareBasic",
)


class FundamentalsProvider(Protocol):
    """Interface for point-in-time fundamental data sources."""

    @property
    def name(self) -> str: ...

    @property
    def quality_grade(self) -> QualityGrade: ...

    def fetch_fundamentals(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> list[FundamentalPoint]: ...


class SyntheticFundamentalsProvider:
    """Deterministic offline quarterly EPS generator with realistic 35-day filing lag."""

    name = "synthetic-fundamentals"
    quality_grade = QualityGrade.PROTOTYPE

    def __init__(self, base_seed: int = 20261130) -> None:
        self._base_seed = base_seed

    def fetch_fundamentals(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> list[FundamentalPoint]:
        points: list[FundamentalPoint] = []
        q_start = start - timedelta(days=800)
        for symbol in sorted(set(symbols)):
            if symbol == "SPY":
                continue
            digest = hashlib.sha256(f"eps:{self._base_seed}:{symbol}".encode()).digest()
            rng = np.random.default_rng(int.from_bytes(digest[:8], "big"))
            base_q_eps = float(rng.uniform(0.8, 4.5))

            cur = date(q_start.year, ((q_start.month - 1) // 3) * 3 + 1, 1)
            while cur + timedelta(days=125) <= end:
                p_start = cur
                p_end = cur + timedelta(days=89)
                filed = p_end + timedelta(days=35)
                if start - timedelta(days=750) <= filed <= end:
                    val = Decimal(f"{base_q_eps * float(rng.uniform(0.85, 1.20)):.4f}")
                    points.append(
                        FundamentalPoint(
                            symbol=symbol,
                            period_start=p_start,
                            period_end=p_end,
                            available_at=filed,
                            diluted_eps=val,
                            form="10-Q",
                        )
                    )
                next_month = cur.month + 3
                cur = (
                    date(cur.year + 1, next_month - 12, 1)
                    if next_month > 12
                    else date(cur.year, next_month, 1)
                )
        return points


class CsvFundamentalsProvider:
    """Read optional ``<directory>/fundamentals.csv``."""

    name = "local-csv-fundamentals"
    quality_grade = QualityGrade.RESEARCH

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def fetch_fundamentals(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> list[FundamentalPoint]:
        path = self._directory / "fundamentals.csv"
        if not path.exists():
            return []
        requested = set(symbols)
        cutoff_start = start - timedelta(days=800)
        out: list[FundamentalPoint] = []
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                pt = FundamentalPoint(
                    symbol=Symbol(row["symbol"].strip()),
                    period_start=date.fromisoformat(row["period_start"].strip()),
                    period_end=date.fromisoformat(row["period_end"].strip()),
                    available_at=date.fromisoformat(row["available_at"].strip()),
                    diluted_eps=to_decimal(row["diluted_eps"].strip()),
                    form=row.get("form", "10-Q").strip() or "10-Q",
                )
                if pt.symbol in requested and cutoff_start <= pt.available_at <= end:
                    out.append(pt)
        return out


def extract_edgar_eps_points(
    symbol: Symbol, facts_json: Mapping[str, Any], min_filed: date, max_filed: date
) -> list[FundamentalPoint]:
    """Extract first-filed quarterly (~90d) and annual (~365d) diluted EPS from SEC XBRL JSON.

    Taking the earliest ``filed`` date for each ``(start, end)`` period guarantees we record the
    exact share-basis EPS the market saw on the original filing date, with zero look-ahead from
    later comparative restatements. Combining ``_EPS_CONCEPTS`` by priority ensures loss quarters
    (where ASC 260 anti-dilution omits ``EarningsPerShareDiluted`` in favour of ``Basic``) are
    still captured without gaps.
    """
    us_gaap = facts_json.get("facts", {}).get("us-gaap", {})
    earliest_by_span: dict[tuple[date, date], tuple[date, int, Decimal, str]] = {}

    for priority, concept in enumerate(_EPS_CONCEPTS):
        units_map = us_gaap.get(concept, {}).get("units", {})
        for unit_key, items in units_map.items():
            norm_unit = unit_key.lower().replace(" ", "")
            if "usd/shares" not in norm_unit or not isinstance(items, list):
                continue
            for item in items:
                form = str(item.get("form", ""))
                if form not in ("10-Q", "10-K"):
                    continue
                s_raw, e_raw, f_raw = item.get("start"), item.get("end"), item.get("filed")
                val_raw = item.get("val")
                if not s_raw or not e_raw or not f_raw or val_raw is None:
                    continue
                p_start = date.fromisoformat(str(s_raw))
                p_end = date.fromisoformat(str(e_raw))
                filed = date.fromisoformat(str(f_raw))
                if filed < p_end:
                    continue
                span_days = (p_end - p_start).days
                if not ((70 <= span_days <= 110) or (345 <= span_days <= 380)):
                    continue
                eps_dec = to_decimal(str(val_raw)).quantize(Decimal("0.0001"))
                key = (p_start, p_end)
                cur = earliest_by_span.get(key)
                if cur is None or (filed, priority) < (cur[0], cur[1]):
                    earliest_by_span[key] = (filed, priority, eps_dec, form)

    out: list[FundamentalPoint] = []
    for (p_start, p_end), (filed, _prio, eps_dec, form) in sorted(earliest_by_span.items()):
        if min_filed <= filed <= max_filed:
            out.append(
                FundamentalPoint(
                    symbol=symbol,
                    period_start=p_start,
                    period_end=p_end,
                    available_at=filed,
                    diluted_eps=eps_dec,
                    form=form,
                )
            )
    return out


class SecEdgarFundamentalsProvider:
    """Official SEC EDGAR XBRL Company Facts provider (free, point-in-time, validated grade)."""

    name = "sec-edgar"
    quality_grade = QualityGrade.VALIDATED

    def __init__(self, cache_dir: Path | None = None, user_agent: str | None = None) -> None:
        self._cache_dir = cache_dir
        self._user_agent = (
            user_agent
            or os.environ.get("SEC_EDGAR_USER_AGENT")
            or "ToldYou-Brain OpenSourceQuant research@toldyou.example"
        )

    def _get_json(
        self, session: requests.Session, url: str
    ) -> dict[str, Any]:  # pragma: no cover - network adapter
        last_err: Exception | None = None
        for attempt in range(4):
            try:
                resp = session.get(url, timeout=15)
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
            except Exception as exc:
                last_err = exc
                time.sleep(0.5 * (attempt + 1))
        raise DataQualityError(f"SEC EDGAR request failed for {url}: {last_err}")

    def _load_ticker_cik_map(
        self, session: requests.Session
    ) -> dict[str, int]:  # pragma: no cover - network adapter
        cache_file = self._cache_dir / "company_tickers.json" if self._cache_dir else None
        if cache_file is not None and cache_file.exists():
            raw = json.loads(cache_file.read_text(encoding="utf-8"))
        else:
            raw = self._get_json(session, "https://www.sec.gov/files/company_tickers.json")
            if cache_file is not None:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(raw), encoding="utf-8")

        mapping: dict[str, int] = {}
        for entry in raw.values():
            ticker = str(entry["ticker"]).upper().replace("-", ".")
            mapping[ticker] = int(entry["cik_str"])
        return mapping

    def fetch_fundamentals(
        self, symbols: Sequence[Symbol], start: date, end: date
    ) -> list[FundamentalPoint]:  # pragma: no cover - network adapter
        min_filed = start - timedelta(days=800)
        http = requests.Session()
        http.headers.update({"User-Agent": self._user_agent, "Accept-Encoding": "gzip, deflate"})
        cik_map = self._load_ticker_cik_map(http)

        points: list[FundamentalPoint] = []
        for symbol in sorted(set(symbols)):
            if symbol == "SPY":
                continue
            p_cache = (
                self._cache_dir / f"{symbol}_fundamentals.parquet"
                if self._cache_dir is not None
                else None
            )
            if p_cache is not None and p_cache.exists():
                df = pl.read_parquet(p_cache)
                cached_pts = [
                    FundamentalPoint(
                        symbol=symbol,
                        period_start=date.fromisoformat(r["period_start"]),
                        period_end=date.fromisoformat(r["period_end"]),
                        available_at=date.fromisoformat(r["available_at"]),
                        diluted_eps=to_decimal(r["diluted_eps"]),
                        form=str(r["form"]),
                    )
                    for r in df.iter_rows(named=True)
                ]
                if cached_pts and min(p.available_at for p in cached_pts) <= start:
                    points.extend(p for p in cached_pts if min_filed <= p.available_at <= end)
                    continue

            cik = cik_map.get(str(symbol))
            if cik is None:
                raise DataQualityError(f"symbol {symbol} not found in SEC EDGAR CIK directory")
            url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
            facts = self._get_json(http, url)
            # Extract full history for cache reuse, then filter to [min_filed, end].
            all_sym_pts = extract_edgar_eps_points(
                symbol, facts, min_filed=date(2015, 1, 1), max_filed=date(2099, 12, 31)
            )
            if not all_sym_pts:
                raise DataQualityError(f"no 10-Q/10-K diluted EPS facts in SEC EDGAR for {symbol}")

            if p_cache is not None:
                p_cache.parent.mkdir(parents=True, exist_ok=True)
                pl.DataFrame(
                    {
                        "period_start": [p.period_start.isoformat() for p in all_sym_pts],
                        "period_end": [p.period_end.isoformat() for p in all_sym_pts],
                        "available_at": [p.available_at.isoformat() for p in all_sym_pts],
                        "diluted_eps": [format(p.diluted_eps, "f") for p in all_sym_pts],
                        "form": [p.form for p in all_sym_pts],
                    }
                ).write_parquet(p_cache)

            points.extend(p for p in all_sym_pts if min_filed <= p.available_at <= end)
            time.sleep(0.15)  # Respect SEC EDGAR <= 10 req/sec fair-access policy.

        return points
