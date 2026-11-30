# core70-pullback: strategy specification

- Profile: [`profiles/core70-pullback.toml`](../../../profiles/core70-pullback.toml)
- Profile version: `0.1.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

Shares the exact universe, cash floor (30%), equal-risk sizing (0.6%), concentration caps (25%),
stops, staged take-profit, and 5% drawdown circuit breaker of [core70](../core70/spec.md), changing
**only** the `[signal]` block to `pullback-uptrend`.

## Signal rules (`pullback-uptrend`)

- **SIG-PB-1 Structural uptrend.** Require `close > SMA(120)` and `SMA(40) > SMA(120)`.
- **SIG-PB-2 Controlled RSI dip & bounce.** Require Wilder `RSI(14)` inside `[38, 60]` and
  `close > prev_close` (buyers stepping back in after consolidation, avoiding overbought breakouts).
- **SIG-PB-3 Ranking.** Rank eligible leaders by `(close - SMA(120)) / SMA(120)`.
- **STOP-2 Thesis stop.** Exit if close falls more than 4% below `SMA(120)`.
