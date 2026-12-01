"""Point-in-time MarketView with look-ahead guard, adjustments, and filing-date P/E."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

from toldyou_brain.core import (
    Bar,
    CorporateAction,
    FundamentalPoint,
    LookAheadError,
    RatePoint,
    Symbol,
)

_QUANT6 = Decimal("0.000001")


class MarketHistory:
    """Indexed raw bar, corporate-action, fundamental, and rate history."""

    def __init__(
        self,
        bars: Sequence[Bar],
        rates: Sequence[RatePoint],
        corporate_actions: Sequence[CorporateAction] = (),
        fundamentals: Sequence[FundamentalPoint] = (),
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

        fund_grouped: dict[Symbol, list[FundamentalPoint]] = defaultdict(list)
        for fpt in fundamentals:
            fund_grouped[fpt.symbol].append(fpt)

        self._fundamentals: dict[Symbol, tuple[FundamentalPoint, ...]] = {}
        self._fund_avail_dates: dict[Symbol, tuple[date, ...]] = {}
        for symbol, fpts in fund_grouped.items():
            ordered_f = tuple(sorted(fpts, key=lambda f: (f.available_at, f.period_end)))
            self._fundamentals[symbol] = ordered_f
            self._fund_avail_dates[symbol] = tuple(f.available_at for f in ordered_f)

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
    """Adjust ``raw_series`` backward using only ``actions`` already visible at ``as_of``."""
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


def _compute_asof_ttm_eps(
    visible_pts: Sequence[FundamentalPoint],
    visible_actions: Sequence[CorporateAction],
    cutoff: date,
) -> Decimal | None:
    """Compute point-in-time TTM diluted EPS in ``cutoff``'s share basis (no look-ahead)."""
    if not visible_pts:
        return None

    def _split_adj_eps(pt: FundamentalPoint) -> Decimal:
        eps = pt.diluted_eps
        for act in visible_actions:
            if pt.available_at < act.ex_date <= cutoff and act.split_ratio != Decimal(1):
                eps = eps / act.split_ratio
        return eps

    quarters: list[tuple[date, date, Decimal]] = []
    annuals: list[tuple[date, date, Decimal]] = []
    for pt in visible_pts:
        days = (pt.period_end - pt.period_start).days
        adj_val = _split_adj_eps(pt)
        if 70 <= days <= 110:
            quarters.append((pt.period_start, pt.period_end, adj_val))
        elif 345 <= days <= 380:
            annuals.append((pt.period_start, pt.period_end, adj_val))

    quarters.sort(key=lambda x: x[1])
    annuals.sort(key=lambda x: x[1])

    latest_end = max(
        [q[1] for q in quarters] + [a[1] for a in annuals],
        default=None,
    )
    if latest_end is None or (cutoff - latest_end) > timedelta(days=200):
        return None

    latest_ann = annuals[-1] if annuals else None
    # Case 1: Most recent period end is a full-year 10-K.
    if latest_ann is not None and latest_ann[1] == latest_end:
        return latest_ann[2]

    # Case 2: Try 4 consecutive contiguous ~90d quarters spanning ~1 year.
    non_overlap_q: list[tuple[date, date, Decimal]] = []
    for q_s, q_e, q_val in reversed(quarters):
        if not non_overlap_q:
            non_overlap_q.append((q_s, q_e, q_val))
        else:
            gap_days = (non_overlap_q[-1][0] - q_e).days
            if -5 <= gap_days <= 15:
                non_overlap_q.append((q_s, q_e, q_val))
        if len(non_overlap_q) == 4:
            break
    if len(non_overlap_q) == 4 and (non_overlap_q[0][1] - non_overlap_q[3][0]).days <= 385:
        return sum((q[2] for q in non_overlap_q), start=Decimal(0))

    # Case 3: Standard LTM stub formula: FY_10K + newer_10Qs - matching_prior_year_10Qs.
    if latest_ann is not None:
        ann_start, ann_end, ann_eps = latest_ann
        newer_qs = [q for q in quarters if q[1] > ann_end]
        dedup_new: list[tuple[date, date, Decimal]] = []
        for q in newer_qs:
            prev_end = dedup_new[-1][1] if dedup_new else ann_end
            if -5 <= (q[0] - prev_end).days <= 15:
                dedup_new.append(q)
        k = len(dedup_new)
        if 1 <= k <= 3:
            inside_ann = [
                q
                for q in quarters
                if q[0] >= ann_start - timedelta(days=10) and q[1] <= ann_end + timedelta(days=10)
            ]
            matched_old: list[Decimal] = []
            for q_new in dedup_new:
                candidates_old = [
                    q_old for q_old in inside_ann if 345 <= (q_new[1] - q_old[1]).days <= 385
                ]
                if candidates_old:
                    matched_old.append(candidates_old[-1][2])
            if len(matched_old) == k:
                new_sum = sum((q[2] for q in dedup_new), start=Decimal(0))
                old_sum = sum(matched_old, start=Decimal(0))
                return ann_eps + new_sum - old_sum
        return ann_eps

    return None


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

    def ttm_eps(self, symbol: Symbol, up_to: date | None = None) -> Decimal | None:
        """Trailing-12-month diluted EPS strictly from filings with ``available_at <= as_of``."""
        cutoff = self._guard(up_to)
        avail_dates = self._history._fund_avail_dates.get(symbol)
        if not avail_dates:
            return None
        f_end = bisect_right(avail_dates, cutoff)
        visible_pts = self._history._fundamentals[symbol][:f_end]

        act_dates = self._history._action_dates.get(symbol)
        visible_actions = (
            self._history._actions[symbol][: bisect_right(act_dates, cutoff)] if act_dates else ()
        )
        return _compute_asof_ttm_eps(visible_pts, visible_actions, cutoff=cutoff)

    def pe_ratio(self, symbol: Symbol, up_to: date | None = None) -> Decimal | None:
        """Point-in-time trailing P/E (``raw_close / ttm_eps``) when ``ttm_eps > 0``."""
        cutoff = self._guard(up_to)
        raw_bar = self.latest_bar(symbol, up_to=cutoff, adjusted=False)
        eps = self.ttm_eps(symbol, up_to=cutoff)
        if raw_bar is None or eps is None or eps <= 0:
            return None
        return (raw_bar.close / eps).quantize(Decimal("0.01"))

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
