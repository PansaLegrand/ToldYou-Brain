# 2026-12-01: Three-Strategy Signal Comparison on 24 North American Industry Leaders

- **Profiles:**
  - [`core70`](../../profiles/core70.toml) `0.3.0` (`trend-momentum`) — baseline
  - [`core70-pullback`](../../profiles/core70-pullback.toml) `0.1.0` (`pullback-uptrend`) — candidate A
  - [`core70-rs`](../../profiles/core70-rs.toml) `0.1.0` (`relative-strength`) — candidate B
- **Snapshot:** `snap-6ee8c3a0d45d4d03` (grade: `prototype` — `yfinance` raw OHLCV + 186 splits/dividends + `FRED:DTB3`)
- **Window:** 2025-11-26 → 2026-11-27 (252 NYSE sessions; warm-up from 2024-11-05)
- **Author:** ToldYou research

## Hypothesis

1. Expanding the curated universe from 12 to 24 North American ≥ \$10B sub-industry #1 leaders
   (grouped into 10 macro sectors capped at 25% / 3 names) will lift average stock exposure closer
   to the 70% target without breaching the 8.00% max drawdown mandate.
2. Entering on controlled RSI pullbacks inside structural uptrends (`pullback-uptrend`) or ranking
   by volatility-adjusted excess return over `SPY` (`relative-strength`) will improve win rate or
   payoff ratio relative to `trend-momentum`.

## Setup

All three profiles share identical universe (24 leaders + `SPY`), cash floor (30%), equal-risk
sizing (0.6% equity at 2.25 × ATR20 stop), staged take-profit (+1.5R 50% scale-out + breakeven +
trail), 60-session time stop, and 5% drawdown circuit breaker. Only the polymorphic `[signal]`
section varies.

## Results

Benchmark (`SPY` total return): **+8.31%** over the same 252 sessions.

| Profile | CAGR | Max DD | Sharpe | Alpha / Beta | Avg Exposure | Slices | Win Rate | Payoff | Expectancy |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `core70` (`0.3.0`, `trend-momentum`) | **+9.07%** | **3.99%** | **0.66** | **+7.55%** / **0.17** | 61.0% | 132 | 57.6% | 1.63 | +2.78% |
| `core70-pullback` (`0.1.0`, `pullback-uptrend`) | +3.55% | 4.85% | 0.04 | +1.40% / 0.27 | 61.0% | 109 | 56.0% | 1.50 | +2.53% |
| `core70-rs` (`0.1.0`, `relative-strength`) | -0.66% | 6.83% | -0.52 | -1.77% / 0.15 | 51.6% | 89 | 44.9% | **2.00** | +1.77% |

## Findings & Decision

1. **Hypothesis 1 confirmed:** Expanding to 24 sub-industry leaders raised `core70` average exposure
   from 44.5% (`v0.2.0`) to **61.0%** (`v0.3.0`), increasing return from +6.93% to **+9.07%** —
   outperforming `SPY` total return (+8.31%) while holding max drawdown at **3.99%** and market beta
   at **0.17** (+7.55% annualised alpha).
2. **Hypothesis 2 rejected on this 1-year window:**
   - `core70-pullback` (`RSI14` 38–60 dip-buying) missed persistent leaders and entered laggards.
   - `core70-rs` achieved a 2.00 payoff ratio, but sector rotations in 2026 whipsawed 63-day RS
     leaders (44.9% win rate). Notably, the `core70` risk engine still contained max drawdown inside
     the 8% ceiling (6.83%) even when the signal underperformed.
3. **Decision:** Keep `core70` (`0.3.0`, `trend-momentum`) as the primary baseline; retain
   `core70-pullback` and `core70-rs` as benchmark comparison profiles while building the Phase 5
   multi-year walk-forward validation harness (`toldyou validate`).
