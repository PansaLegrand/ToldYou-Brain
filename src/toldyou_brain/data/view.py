"""Point-in-time MarketView with look-ahead guard and as-of split/dividend adjustment."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from toldyou_brain.core import Bar, CorporateAction, LookAheadError, RatePoint, Symbol

_QUANT6 = Decimal("0.000001")


class MarketHistory:
    """Indexed raw bar, corporate-action, and rate history supporting fast ``as_of`` slicing."""

    def __init__(
        self,
        bars: Sequence[Bar],
        rates: Sequence[RatePoint],
        corporate_actions: Sequence[CorporateAction] = (),
    ) -> None:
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

        act_grouped: dict[Symbol, list[CorporateAction]] = defaultdict(list)
        self._action_lookup: dict[tuple[Symbol, date], CorporateAction] = {}
        for act in corporate_actions:
            act_grouped[act.symbol].append(act)
            self._action_lookup[(act.symbol, act.ex_date)] = act

        self._actions: dict[Symbol, tuple[CorporateAction, ...]] = {}
        self._action_dates: dict[Symbol, tuple[date, ...]] = {}
        for symbol, acts in act_grouped.items():
            ordered_acts = tuple(sorted(acts, key=lambda a: a.ex_date))
            self._actions[symbol] = ordered_acts
            self._action_dates[symbol] = tuple(a.ex_date for a in ordered_acts)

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
        """Exact raw unadjusted bar for ``symbol`` on ``session`` (used by simulator fills)."""
        dates = self._bar_dates.get(symbol)
        if not dates:
            return None
        idx = bisect_right(dates, session) - 1
        if idx >= 0 and dates[idx] == session:
            return self._bars[symbol][idx]
        return None

    def action_on(self, symbol: Symbol, session: date) -> CorporateAction | None:
        """Corporate action taking effect on ``ex_date == session``, if any."""
        return self._action_lookup.get((symbol, session))

    def view(self, as_of: date) -> "MarketView":
        """Create a strict as-of view whose visibility stops at ``as_of`` inclusive."""
        return MarketView(self, as_of=as_of)


def _backward_adjust(
    raw_series: tuple[Bar, ...], actions: tuple[CorporateAction, ...]
) -> tuple[Bar, ...]:
    """Adjust ``raw_series`` backward using only ``actions`` already visible at ``as_of``.

    The newest bar in ``raw_series`` has adjustment factor ``1`` (matching its actual traded
    price on ``as_of``), while earlier bars prior to each ``ex_date`` are scaled for splits and
    cash dividends so moving averages, RSI, ATR, and momentum remain continuous.
    """
    if not raw_series or not actions:
        return raw_series

    first_date = raw_series[0].session
    relevant = [a for a in actions if a.ex_date > first_date]
    if not relevant:
        return raw_series

    out: list[Bar] = [raw_series[-1]]
    price_mult = Decimal(1)
    split_mult = Decimal(1)
    act_idx = len(relevant) - 1

    for idx in range(len(raw_series) - 1, 0, -1):
        cur_bar = raw_series[idx]
        prev_bar = raw_series[idx - 1]

        while act_idx >= 0 and relevant[act_idx].ex_date > prev_bar.session:
            act = relevant[act_idx]
            if act.ex_date <= cur_bar.session:
                if act.split_ratio != Decimal(1):
                    price_mult /= act.split_ratio
                    split_mult *= act.split_ratio
                if act.cash_dividend > 0 and prev_bar.close > act.cash_dividend:
                    div_factor = (prev_bar.close - act.cash_dividend) / prev_bar.close
                    price_mult *= div_factor
            act_idx -= 1

        if price_mult == Decimal(1):
            out.append(prev_bar)
        else:
            o_px = max(_QUANT6, (prev_bar.open * price_mult).quantize(_QUANT6))
            c_px = max(_QUANT6, (prev_bar.close * price_mult).quantize(_QUANT6))
            h_px = max(o_px, c_px, (prev_bar.high * price_mult).quantize(_QUANT6))
            l_px = min(o_px, c_px, max(_QUANT6, (prev_bar.low * price_mult).quantize(_QUANT6)))
            adj_vol = max(0, int(Decimal(prev_bar.volume) * split_mult))
            out.append(
                Bar(
                    symbol=prev_bar.symbol,
                    session=prev_bar.session,
                    open=o_px,
                    high=h_px,
                    low=l_px,
                    close=c_px,
                    volume=adj_vol,
                )
            )

    out.reverse()
    return tuple(out)


class MarketView:
    """Read-only market window at ``as_of``. Asking past ``as_of`` raises ``LookAheadError``."""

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
        self,
        symbol: Symbol,
        lookback: int | None = None,
        up_to: date | None = None,
        adjusted: bool = True,
    ) -> tuple[Bar, ...]:
        """Bars for ``symbol`` up to ``min(up_to, as_of)`` (point-in-time adjusted by default)."""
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
        if not adjusted or not series:
            return series

        act_dates = self._history._action_dates.get(symbol)
        if not act_dates:
            return series
        act_end = bisect_right(act_dates, cutoff)
        visible_actions = self._history._actions[symbol][:act_end]
        return _backward_adjust(series, visible_actions)

    def latest_bar(
        self, symbol: Symbol, up_to: date | None = None, adjusted: bool = True
    ) -> Bar | None:
        series = self.bars(symbol, lookback=1, up_to=up_to, adjusted=adjusted)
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
