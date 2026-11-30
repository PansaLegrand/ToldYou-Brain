"""Quality gate that fails closed before creating a data snapshot."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.core import Bar, DataQualityError, RatePoint, Symbol


class QualitySummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol_count: int
    total_bars: int
    rate_points: int
    first_session: date
    last_session: date
    min_bars_per_symbol: int


def validate_dataset(
    bars: Sequence[Bar],
    rates: Sequence[RatePoint],
    required_symbols: Sequence[Symbol],
    min_sessions: int,
    max_single_day_move: Decimal = Decimal("0.65"),
) -> QualitySummary:
    """Validate bars and rates; raise ``DataQualityError`` on any integrity failure."""
    if not bars:
        raise DataQualityError("bar dataset is empty")
    if not rates:
        raise DataQualityError("cash rate dataset is empty")

    by_symbol: dict[Symbol, list[Bar]] = defaultdict(list)
    for bar in bars:
        by_symbol[bar.symbol].append(bar)

    missing = sorted(set(required_symbols) - set(by_symbol))
    if missing:
        raise DataQualityError(f"missing required symbols in dataset: {missing}")

    min_count: int | None = None
    first_session: date | None = None
    last_session: date | None = None

    for symbol in sorted(by_symbol):
        series = sorted(by_symbol[symbol], key=lambda item: item.session)
        if len(series) < min_sessions:
            raise DataQualityError(
                f"{symbol} has {len(series)} sessions, fewer than required {min_sessions}"
            )
        prev_bar: Bar | None = None
        for bar in series:
            if prev_bar is not None:
                if bar.session == prev_bar.session:
                    raise DataQualityError(f"duplicate bar for {symbol} on {bar.session}")
                move = abs(bar.close - prev_bar.close) / prev_bar.close
                if move > max_single_day_move:
                    raise DataQualityError(
                        f"unexplained {move:.1%} single-day move for {symbol} on {bar.session}"
                    )
            prev_bar = bar

        count = len(series)
        min_count = count if min_count is None else min(min_count, count)
        first_session = (
            series[0].session if first_session is None else min(first_session, series[0].session)
        )
        last_session = (
            series[-1].session if last_session is None else max(last_session, series[-1].session)
        )

    seen_rate_dates: set[date] = set()
    for point in rates:
        if point.session in seen_rate_dates:
            raise DataQualityError(f"duplicate rate observation on {point.session}")
        seen_rate_dates.add(point.session)

    assert min_count is not None and first_session is not None and last_session is not None
    return QualitySummary(
        symbol_count=len(by_symbol),
        total_bars=len(bars),
        rate_points=len(rates),
        first_session=first_session,
        last_session=last_session,
        min_bars_per_symbol=min_count,
    )
