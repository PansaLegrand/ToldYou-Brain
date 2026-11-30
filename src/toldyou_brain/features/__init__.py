"""Layer 2: pure technical and regime indicators computed over ``Bar`` sequences."""

from collections.abc import Sequence
from decimal import Decimal

from toldyou_brain.core import Bar, Symbol
from toldyou_brain.data import MarketView


def sma(bars: Sequence[Bar], period: int) -> Decimal | None:
    """Simple moving average of ``close`` over the last ``period`` bars."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(bars) < period:
        return None
    window = bars[-period:]
    total = sum((bar.close for bar in window), start=Decimal(0))
    return total / Decimal(period)


def atr(bars: Sequence[Bar], period: int) -> Decimal | None:
    """Simple Average True Range over the last ``period`` sessions (needs ``period + 1`` bars)."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(bars) < period + 1:
        return None
    window = bars[-(period + 1) :]
    tr_sum = Decimal(0)
    for idx in range(1, len(window)):
        prev_close = window[idx - 1].close
        cur = window[idx]
        true_range = max(
            cur.high - cur.low,
            abs(cur.high - prev_close),
            abs(cur.low - prev_close),
        )
        tr_sum += true_range
    return tr_sum / Decimal(period)


def momentum_return(bars: Sequence[Bar], lookback: int) -> Decimal | None:
    """Total fractional return over ``lookback`` sessions."""
    if lookback <= 0:
        raise ValueError("lookback must be positive")
    if len(bars) < lookback + 1:
        return None
    start_close = bars[-(lookback + 1)].close
    end_close = bars[-1].close
    return (end_close - start_close) / start_close


def is_regime_bullish(view: MarketView, benchmark: Symbol, ma_period: int) -> bool:
    """True when ``benchmark`` closes strictly above its ``ma_period`` simple moving average."""
    bars = view.bars(benchmark, lookback=ma_period)
    avg = sma(bars, ma_period)
    if avg is None or not bars:
        return False
    return bars[-1].close > avg


__all__ = ["atr", "is_regime_bullish", "momentum_return", "sma"]
