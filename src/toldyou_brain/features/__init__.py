"""Layer 2: pure technical and regime indicators computed over ``Bar`` sequences."""

from collections.abc import Sequence
from decimal import Decimal
from math import sqrt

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


def rsi(bars: Sequence[Bar], period: int) -> Decimal | None:
    """Wilder's smoothed Relative Strength Index (0..100) over ``bars`` (needs ``period + 1``)."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(bars) < period + 1:
        return None

    deltas = [bars[i].close - bars[i - 1].close for i in range(1, len(bars))]
    p_dec = Decimal(period)
    avg_gain = sum((max(Decimal(0), d) for d in deltas[:period]), start=Decimal(0)) / p_dec
    avg_loss = sum((max(Decimal(0), -d) for d in deltas[:period]), start=Decimal(0)) / p_dec

    for d in deltas[period:]:
        gain = max(Decimal(0), d)
        loss = max(Decimal(0), -d)
        avg_gain = (avg_gain * Decimal(period - 1) + gain) / p_dec
        avg_loss = (avg_loss * Decimal(period - 1) + loss) / p_dec

    if avg_loss == 0:
        return Decimal(100) if avg_gain > 0 else Decimal(50)
    rs = avg_gain / avg_loss
    return Decimal(100) - (Decimal(100) / (Decimal(1) + rs))


def realised_volatility(bars: Sequence[Bar], period: int) -> Decimal | None:
    """Annualised sample volatility of daily close-to-close returns over ``period`` sessions."""
    if period < 2:
        raise ValueError("period must be >= 2")
    if len(bars) < period + 1:
        return None
    window = bars[-(period + 1) :]
    rets = [
        float((window[i].close - window[i - 1].close) / window[i - 1].close)
        for i in range(1, len(window))
    ]
    mean_r = sum(rets) / len(rets)
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    ann_vol = sqrt(var) * sqrt(252.0)
    return Decimal(f"{ann_vol:.6f}")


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


__all__ = ["atr", "is_regime_bullish", "momentum_return", "realised_volatility", "rsi", "sma"]
