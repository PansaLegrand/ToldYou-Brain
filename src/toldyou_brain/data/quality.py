"""Quality gate that fails closed before creating a data snapshot."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.core import (
    Bar,
    CorporateAction,
    DataQualityError,
    FundamentalPoint,
    RatePoint,
    Symbol,
)
from toldyou_brain.data.calendar import is_nyse_session, nyse_sessions


class QualitySummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol_count: int
    total_bars: int
    corporate_actions: int = 0
    fundamental_points: int = 0
    rate_points: int
    first_session: date
    last_session: date
    min_bars_per_symbol: int


def validate_dataset(
    bars: Sequence[Bar],
    rates: Sequence[RatePoint],
    required_symbols: Sequence[Symbol],
    min_sessions: int,
    corporate_actions: Sequence[CorporateAction] = (),
    fundamentals: Sequence[FundamentalPoint] = (),
    max_single_day_move: Decimal = Decimal("0.65"),
    check_nyse_calendar: bool = True,
) -> QualitySummary:
    """Validate bars, corporate actions, and rates; fail closed with ``DataQualityError``."""
    if not bars:
        raise DataQualityError("bar dataset is empty")
    if not rates:
        raise DataQualityError("cash rate dataset is empty")

    action_map: dict[tuple[Symbol, date], CorporateAction] = {}
    for act in corporate_actions:
        key = (act.symbol, act.ex_date)
        if key in action_map:
            raise DataQualityError(f"duplicate corporate action for {act.symbol} on {act.ex_date}")
        action_map[key] = act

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
        observed_dates: set[date] = set()
        for bar in series:
            if check_nyse_calendar and not is_nyse_session(bar.session):
                raise DataQualityError(f"{symbol} has bar on non-NYSE session {bar.session}")
            if prev_bar is not None:
                if bar.session == prev_bar.session:
                    raise DataQualityError(f"duplicate bar for {symbol} on {bar.session}")
                # Account for splits/dividends on ex_date before flagging extreme jumps.
                bar_act = action_map.get((symbol, bar.session))
                ref_prev_close = prev_bar.close
                if bar_act is not None:
                    ref_prev_close = max(
                        Decimal("0.0001"),
                        (prev_bar.close / bar_act.split_ratio) - bar_act.cash_dividend,
                    )
                move = abs(bar.close - ref_prev_close) / ref_prev_close
                if move > max_single_day_move:
                    raise DataQualityError(
                        f"unexplained {move:.1%} single-day move for {symbol} on {bar.session}"
                    )
            observed_dates.add(bar.session)
            prev_bar = bar

        if check_nyse_calendar:
            expected = set(nyse_sessions(series[0].session, series[-1].session))
            missing_days = sorted(expected - observed_dates)
            if missing_days:
                raise DataQualityError(
                    f"{symbol} missing {len(missing_days)} NYSE sessions (first: {missing_days[0]})"
                )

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

    assert min_count is not None
    assert first_session is not None
    assert last_session is not None
    return QualitySummary(
        symbol_count=len(by_symbol),
        total_bars=len(bars),
        corporate_actions=len(corporate_actions),
        fundamental_points=len(fundamentals),
        rate_points=len(rates),
        first_session=first_session,
        last_session=last_session,
        min_bars_per_symbol=min_count,
    )
