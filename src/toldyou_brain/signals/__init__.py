"""Layer 3: pluggable signal generation and reference ``trend-momentum`` strategy."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config.profile import SignalConfig
from toldyou_brain.core import Symbol, ToldYouError
from toldyou_brain.data import MarketView
from toldyou_brain.features import momentum_return, sma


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


class Strategy(Protocol):
    @property
    def name(self) -> str: ...

    def evaluate(
        self, view: MarketView, symbols: Sequence[Symbol], config: SignalConfig
    ) -> dict[Symbol, SignalAssessment]: ...


class TrendMomentumStrategy:
    """Reference long-only trend + momentum strategy for liquid sector leaders.

    - Entry: ``close > SMA(fast) > SMA(slow)`` and ``momentum(lookback) > 0``.
    - Ranking score: ``momentum(lookback)``.
    - Thesis break (``STOP-2``): ``close < SMA(slow) * (1 - thesis_break_below_slow_ma_pct)``.
    """

    name = "trend-momentum"

    def evaluate(
        self, view: MarketView, symbols: Sequence[Symbol], config: SignalConfig
    ) -> dict[Symbol, SignalAssessment]:
        needed = max(config.slow_ma_period, config.momentum_lookback + 1)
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
                    rationale="insufficient bar history for moving averages/momentum",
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


_STRATEGIES: dict[str, Strategy] = {
    TrendMomentumStrategy.name: TrendMomentumStrategy(),
}


def get_strategy(name: str) -> Strategy:
    strategy = _STRATEGIES.get(name)
    if strategy is None:
        raise UnknownStrategyError(
            f"unknown signal strategy {name!r}; registered: {sorted(_STRATEGIES)}"
        )
    return strategy


__all__ = [
    "SignalAssessment",
    "Strategy",
    "TrendMomentumStrategy",
    "UnknownStrategyError",
    "get_strategy",
]
