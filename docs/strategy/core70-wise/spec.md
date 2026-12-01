# core70-wise: strategy specification

- Profile: [`profiles/core70-wise.toml`](../../../profiles/core70-wise.toml)
- Profile version: `0.2.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

Shares the 24 North American ≥ \$10B industry-leader universe, 30% cash floor, 0.6% equal-risk
entry sizing, 25% macro-sector cap, and 5% drawdown circuit breaker of [core70](../core70/spec.md),
replacing the rigid 2-stage swing exit with a **PnL-Cushion-Scaled 3-Tranche Sell & Protection
Policy (`policy = "cushion-runner"`)**.

## Design Philosophy

1. **Zero principal complacency (`0%` to `+12%` open gain):** Tight `2.25 × ATR(20)` stop, `SMA(50)`
   thesis invalidation, and `75`-session time stop.
2. **Progressive profit harvesting (`+1.5R` and `+3.0R`):** Bank 20% at `+1.5R` (moving the hard
   broker stop to breakeven), harvest a second 20% swing tranche (`25%` of remaining) at `+3.0R`
   (or on a `SMA20` dip above `+2.0R` while `SMA120` holds), and promote the remaining **60% core
   block** into a long-term `RUNNER`.
3. **PnL-cushion giveback curve (`RUNNER` stage):** Once a position sits on large open profit
   (`>= +40%`), widen daily-close trailing room to `5.0 × ATR(20)` and structural `SMA(120)` while
   locking at least **45% of peak open dollar profit** (`entry + 0.45 × (highest_close - entry)`).
4. **Dual-layer overnight & blowup protection:**
   - **Broker catastrophe stop (`current_stop`):** Always live `6%` below the close-only trail (and
     never below breakeven after Stage 1), preventing intraday stop-hunts while guarding against
     flash crashes and overnight gaps.
   - **Single-stock runaway cap (`15%`):** If a multi-bagger grows past 15% of total account equity,
     skim excess back to 12% into cash.
   - **Laggard-first trim (`trim_laggards_first = true`):** When total stock exposure drifts above
     75%, trim weakest-PnL laggards back to 70% instead of cutting the strongest bull-market winners.
   - **Bear-regime new-entry throttle (`bear_regime_exposure_cap = 0.20`):** Whenever `SPY` closes
     at or below `SMA(200)` (`regime_bullish == false`), new entries may not push total stock
     exposure above **20%** (keeping ≥ 80% in T-bills while still allowing 2–3 rare counter-trend or
     early-turnaround leaders).
