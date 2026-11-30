"""Point-in-time MarketView that makes look-ahead access impossible."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from toldyou_brain.core import Bar, LookAheadError, RatePoint, Symbol


class MarketHistory:
    """Indexed multi-symbol bar and rate history supporting fast ``as_of`` slicing."""

    def __init__(self, bars: Sequence[Bar], rates: Sequence[RatePoint]) -> None:
        grouped: dict[Symbol, list[Bar]] = defaultdict(list)
        for bar in bars:
            grouped[bar.symbol].append(bar)

        self._bars: dict[Symbol, tuple[Bar, ...]] = {}
        self._bar_dates: dict[Symbol, tuple[date, ...]] = {}
        all_sessions: set[date] = set()
        for symbol, series in grouped.items():
            ordered = tuple(sorted(series, key=lambda b: b.session))
            self._bars[symbol] = ordered
            self._bar_dates[symbol] = tuple(b.session for b in ordered)
            all_sessions.update(self._bar_dates[symbol])

        ordered_rates = tuple(sorted(rates, key=lambda r: r.session))
        self._rates = ordered_rates
        self._rate_dates = tuple(r.session for r in ordered_rates)
        self._sessions = tuple(sorted(all_sessions))

    @property
    def sessions(self) -> tuple[date, ...]:
        return self._sessions

    @property
    def symbols(self) -> tuple[Symbol, ...]:
        return tuple(sorted(self._bars))

    def bar_on(self, symbol: Symbol, session: date) -> Bar | None:
        """Exact bar for ``symbol`` on ``session`` (used by simulator open/intraday execution)."""
        dates = self._bar_dates.get(symbol)
        if not dates:
            return None
        idx = bisect_right(dates, session) - 1
        if idx >= 0 and dates[idx] == session:
            return self._bars[symbol][idx]
        return None

    def view(self, as_of: date) -> "MarketView":
        """Create a strict as-of view whose visibility stops at ``as_of`` inclusive."""
        return MarketView(self, as_of=as_of)


class MarketView:
    """Read-only market window bounded at ``as_of``. Asking past ``as_of`` raises ``LookAheadError``."""

    def __init__(self, history: MarketHistory, as_of: date) -> None:
        self._history = history
        self._as_of = as_of

    @property
    def as_of(self) -> date:
        return self._as_of

    def _guard(self, up_to: date | None) -> date:
        if up_to is None:
            return self._as_of
        if up_to > self._as_of:
            raise LookAheadError(
                f"requested data at {up_to}, which is after MarketView.as_of ({self._as_of})"
            )
        return up_to

    def bars(
        self, symbol: Symbol, lookback: int | None = None, up_to: date | None = None
    ) -> tuple[Bar, ...]:
        """Bars for ``symbol`` with ``session <= min(up_to, as_of)``, optionally last ``lookback``."""
        cutoff = self._guard(up_to)
        dates = self._history._bar_dates.get(symbol)
        if not dates:
            return ()
        end_idx = bisect_right(dates, cutoff)
        series = self._history._bars[symbol][:end_idx]
        if lookback is not None:
            if lookback <= 0:
                return ()
            series = series[-lookback:]
        return series

    def latest_bar(self, symbol: Symbol, up_to: date | None = None) -> Bar | None:
        series = self.bars(symbol, lookback=1, up_to=up_to)
        return series[-1] if series else None

    def cash_rate(self, up_to: date | None = None) -> Decimal:
        """Latest known annualised risk-free rate on or before ``as_of``."""
        cutoff = self._guard(up_to)
        dates = self._history._rate_dates
        if not dates:
            return Decimal(0)
        idx = bisect_right(dates, cutoff) - 1
        if idx < 0:
            return self._history._rates[0].annual_rate
        return self._history._rates[idx].annual_rate
