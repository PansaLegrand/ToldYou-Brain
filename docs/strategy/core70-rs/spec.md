# core70-rs: strategy specification

- Profile: [`profiles/core70-rs.toml`](../../../profiles/core70-rs.toml)
- Profile version: `0.1.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

Shares the exact universe, cash floor (30%), equal-risk sizing (0.6%), concentration caps (25%),
stops, staged take-profit, and 5% drawdown circuit breaker of [core70](../core70/spec.md), changing
**only** the `[signal]` block to `relative-strength`.

## Signal rules (`relative-strength`)

- **SIG-RS-1 Trend & outperformance.** Require `close > SMA(100)`, positive 63-session absolute
  return, and 63-session excess return over `SPY` ≥ +2.0%.
- **SIG-RS-2 Volatility-adjusted ranking.** Rank eligible leaders by
  `(0.4 × excess_21d + 0.6 × excess_63d) / max(realised_vol_20d, 0.08)` (> 0).
- **STOP-2 Thesis stop.** Exit if close falls more than 4% below `SMA(100)`.
