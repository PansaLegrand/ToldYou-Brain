"""Layer 3: pluggable signal strategies typed via discriminated ``SignalConfig`` unions."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config.profile import (
    LowestPeSectorConfig,
    PullbackUptrendConfig,
    RelativeStrengthConfig,
    SignalConfig,
    TrendMomentumConfig,
)
from toldyou_brain.core import Symbol, ToldYouError
from toldyou_brain.data import MarketView
from toldyou_brain.features import momentum_return, realised_volatility, rsi, sma


class UnknownStrategyError(ToldYouError):
    """Requested signal strategy name is not registered."""


class SignalAssessment(BaseModel):
    """Per-symbol signal output evaluated strictly at ``view.as_of``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: Symbol
    entry_eligible: bool
    score: Decimal
    thesis_invalidated: bool
    rationale: str


def _eval_trend_momentum(
    view: MarketView, symbols: Sequence[Symbol], config: TrendMomentumConfig
) -> dict[Symbol, SignalAssessment]:
    needed = config.required_bars
    out: dict[Symbol, SignalAssessment] = {}
    for symbol in sorted(set(symbols)):
        bars = view.bars(symbol, lookback=needed)
        fast = sma(bars, config.fast_ma_period)
        slow = sma(bars, config.slow_ma_period)
        mom = momentum_return(bars, config.momentum_lookback)
        if not bars or fast is None or slow is None or mom is None:
            out[symbol] = SignalAssessment(
                symbol=symbol,
                entry_eligible=False,
                score=Decimal(0),
                thesis_invalidated=False,
                rationale="insufficient history for trend-momentum",
            )
            continue

        close = bars[-1].close
        thesis_floor = slow * (Decimal(1) - config.thesis_break_below_slow_ma_pct)
        broken = close < thesis_floor
        uptrend = close > fast > slow and mom > 0

        if broken:
            rationale = f"close {close:.2f} broke below thesis floor {thesis_floor:.2f}"
        elif uptrend:
            rationale = (
                f"uptrend close {close:.2f} > SMA{config.fast_ma_period} {fast:.2f} "
                f"> SMA{config.slow_ma_period} {slow:.2f}, mom={mom:.2%}"
            )
        else:
            rationale = f"neutral/pullback (close={close:.2f}, mom={mom:.2%})"

        out[symbol] = SignalAssessment(
            symbol=symbol,
            entry_eligible=uptrend,
            score=mom,
            thesis_invalidated=broken,
            rationale=rationale,
        )
    return out


def _eval_pullback_uptrend(
    view: MarketView, symbols: Sequence[Symbol], config: PullbackUptrendConfig
) -> dict[Symbol, SignalAssessment]:
    """Buy controlled RSI consolidations/dips turning back up inside confirmed uptrends."""
    needed = config.required_bars
    out: dict[Symbol, SignalAssessment] = {}
    for symbol in sorted(set(symbols)):
        bars = view.bars(symbol, lookback=needed)
        anchor = sma(bars, config.anchor_ma_period)
        trend = sma(bars, config.trend_ma_period)
        rsi_val = rsi(bars, config.rsi_period)
        if len(bars) < 2 or anchor is None or trend is None or rsi_val is None:
            out[symbol] = SignalAssessment(
                symbol=symbol,
                entry_eligible=False,
                score=Decimal(0),
                thesis_invalidated=False,
                rationale="insufficient history for pullback-uptrend",
            )
            continue

        close = bars[-1].close
        prev_close = bars[-2].close
        thesis_floor = trend * (Decimal(1) - config.thesis_break_below_trend_ma_pct)
        broken = close < thesis_floor

        in_structural_uptrend = close > trend and anchor > trend
        in_rsi_zone = config.rsi_min <= rsi_val <= config.rsi_max
        bouncing = close > prev_close
        eligible = in_structural_uptrend and in_rsi_zone and bouncing
        trend_strength = (close - trend) / trend

        if broken:
            rationale = f"close {close:.2f} broke below trend floor {thesis_floor:.2f}"
        elif eligible:
            rationale = (
                f"pullback bounce in uptrend: close {close:.2f} > SMA{config.trend_ma_period} "
                f"{trend:.2f}, RSI{config.rsi_period}={rsi_val:.1f}"
            )
        else:
            rationale = f"waiting for pullback/bounce (close={close:.2f}, RSI={rsi_val:.1f})"

        out[symbol] = SignalAssessment(
            symbol=symbol,
            entry_eligible=eligible,
            score=trend_strength,
            thesis_invalidated=broken,
            rationale=rationale,
        )
    return out


def _eval_relative_strength(
    view: MarketView,
    symbols: Sequence[Symbol],
    config: RelativeStrengthConfig,
    benchmark: Symbol,
) -> dict[Symbol, SignalAssessment]:
    """Rank leaders by volatility-adjusted excess return over ``benchmark`` inside uptrends."""
    needed = config.required_bars
    bm_bars = view.bars(benchmark, lookback=needed)
    bm_short = momentum_return(bm_bars, config.short_lookback)
    bm_long = momentum_return(bm_bars, config.long_lookback)

    out: dict[Symbol, SignalAssessment] = {}
    for symbol in sorted(set(symbols)):
        bars = view.bars(symbol, lookback=needed)
        trend = sma(bars, config.trend_ma_period)
        s_ret = momentum_return(bars, config.short_lookback)
        l_ret = momentum_return(bars, config.long_lookback)
        vol = realised_volatility(bars, config.vol_period)

        if (
            not bars
            or trend is None
            or s_ret is None
            or l_ret is None
            or vol is None
            or bm_short is None
            or bm_long is None
        ):
            out[symbol] = SignalAssessment(
                symbol=symbol,
                entry_eligible=False,
                score=Decimal(0),
                thesis_invalidated=False,
                rationale="insufficient history for relative-strength",
            )
            continue

        close = bars[-1].close
        thesis_floor = trend * (Decimal(1) - config.thesis_break_below_trend_ma_pct)
        broken = close < thesis_floor

        short_excess = s_ret - bm_short
        long_excess = l_ret - bm_long
        blended_excess = Decimal("0.4") * short_excess + Decimal("0.6") * long_excess
        denom = max(vol, Decimal("0.08"))
        rs_score = blended_excess / denom

        eligible = (
            close > trend
            and l_ret > 0
            and long_excess >= config.min_excess_return
            and blended_excess > 0
        )

        if broken:
            rationale = f"close {close:.2f} broke below trend floor {thesis_floor:.2f}"
        elif eligible:
            rationale = (
                f"RS leader: +{long_excess:.1%} vs {benchmark} ({config.long_lookback}d), "
                f"vol-adj score={rs_score:.2f}"
            )
        else:
            rationale = f"lagging/below trend (excess={long_excess:+.1%}, close={close:.2f})"

        out[symbol] = SignalAssessment(
            symbol=symbol,
            entry_eligible=eligible,
            score=rs_score,
            thesis_invalidated=broken,
            rationale=rationale,
        )
    return out


def _eval_lowest_pe_sector(
    view: MarketView,
    symbols: Sequence[Symbol],
    config: LowestPeSectorConfig,
    benchmark: Symbol,
    sectors: Mapping[Symbol, str],
) -> dict[Symbol, SignalAssessment]:
    """Select the lowest positive trailing P/E leader in each sector (point-in-time)."""
    needed = config.required_bars
    bm_count = len(view.bars(benchmark, adjusted=False))
    is_rebalance = bm_count > 0 and (bm_count % config.rebalance_every_sessions == 0)

    sym_pe: dict[Symbol, Decimal | None] = {}
    sym_trend_ok: dict[Symbol, bool] = {}
    sym_trend_broken: dict[Symbol, bool] = {}
    contenders_by_sector: dict[str, list[tuple[Decimal, Symbol]]] = defaultdict(list)

    unique_symbols = sorted(set(symbols))
    for symbol in unique_symbols:
        pe = view.pe_ratio(symbol)
        sym_pe[symbol] = pe

        if config.trend_ma_period is not None:
            bars = view.bars(symbol, lookback=needed)
            trend_ma = sma(bars, config.trend_ma_period)
            if not bars or trend_ma is None:
                sym_trend_ok[symbol] = False
                sym_trend_broken[symbol] = False
            else:
                close = bars[-1].close
                floor = trend_ma * (Decimal(1) - config.thesis_break_below_trend_ma_pct)
                sym_trend_ok[symbol] = close > trend_ma
                sym_trend_broken[symbol] = close < floor
        else:
            sym_trend_ok[symbol] = view.latest_bar(symbol, adjusted=False) is not None
            sym_trend_broken[symbol] = False

        if pe is not None and pe <= config.max_pe and sym_trend_ok[symbol]:
            sec = sectors.get(symbol, "unclassified")
            contenders_by_sector[sec].append((pe, symbol))

    sector_winners: dict[str, tuple[Symbol, Decimal]] = {}
    for sec, items in contenders_by_sector.items():
        items_sorted = sorted(items, key=lambda x: (x[0], str(x[1])))
        win_pe, win_sym = items_sorted[0]
        sector_winners[sec] = (win_sym, win_pe)

    out: dict[Symbol, SignalAssessment] = {}
    for symbol in unique_symbols:
        pe = sym_pe[symbol]
        sec = sectors.get(symbol, "unclassified")
        winner = sector_winners.get(sec)
        is_winner = winner is not None and winner[0] == symbol
        score = (Decimal(1000) / pe).quantize(Decimal("0.0001")) if pe is not None else Decimal(0)

        # Fundamental or optional trend invalidation triggers immediately; peer rotation waits
        # for scheduled rebalance sessions and requires a meaningful P/E discount.
        pe_invalid = pe is None or pe > config.max_pe
        rotated_out = False
        if is_rebalance and not is_winner and pe is not None:
            if winner is not None:
                win_sym, win_pe = winner
                cheaper_cutoff = pe * (Decimal(1) - config.rotation_pe_discount)
                if win_pe <= cheaper_cutoff or not sym_trend_ok[symbol]:
                    rotated_out = True
            elif not sym_trend_ok[symbol]:
                rotated_out = True

        broken = pe_invalid or sym_trend_broken[symbol] or rotated_out

        if pe is None:
            rationale = f"ineligible: non-positive or unavailable TTM EPS in {sec}"
        elif pe > config.max_pe:
            rationale = f"P/E {pe:.2f} exceeds max_pe {config.max_pe:.1f} in {sec}"
        elif sym_trend_broken[symbol]:
            rationale = f"trend floor broken in {sec} (P/E={pe:.2f})"
        elif rotated_out and winner is not None:
            rationale = (
                f"sector rotation in {sec}: {winner[0]} P/E {winner[1]:.2f} "
                f"beats {symbol} P/E {pe:.2f}"
            )
        elif is_winner:
            rationale = f"lowest P/E winner in {sec}: P/E={pe:.2f} (EY={Decimal(1) / pe:.2%})"
        else:
            win_note = f"{winner[0]}@{winner[1]:.2f}" if winner is not None else "none"
            rationale = f"sector {sec} rank > 1 (P/E={pe:.2f}, leader={win_note})"

        out[symbol] = SignalAssessment(
            symbol=symbol,
            entry_eligible=is_winner,
            score=score if is_winner else Decimal(0),
            thesis_invalidated=broken,
            rationale=rationale,
        )
    return out


def evaluate_signals(
    view: MarketView,
    symbols: Sequence[Symbol],
    config: SignalConfig,
    benchmark: Symbol,
    sectors: Mapping[Symbol, str] | None = None,
) -> dict[Symbol, SignalAssessment]:
    """Dispatch signal evaluation polymorphically based on ``config``."""
    if isinstance(config, TrendMomentumConfig):
        return _eval_trend_momentum(view, symbols, config)
    if isinstance(config, PullbackUptrendConfig):
        return _eval_pullback_uptrend(view, symbols, config)
    if isinstance(config, RelativeStrengthConfig):
        return _eval_relative_strength(view, symbols, config, benchmark=benchmark)
    if isinstance(config, LowestPeSectorConfig):
        return _eval_lowest_pe_sector(
            view, symbols, config, benchmark=benchmark, sectors=sectors or {}
        )
    raise UnknownStrategyError(f"unhandled signal config: {type(config).__name__}")


__all__ = ["SignalAssessment", "UnknownStrategyError", "evaluate_signals"]
