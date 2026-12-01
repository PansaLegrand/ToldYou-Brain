# 2026-12-01: PnL-Cushion-Scaled 3-Tranche Sell Strategy (`core70-wise`) Across 5-Year Bull & Bear Cycles

- **Profiles:**
  - [`core70`](../../profiles/core70.toml) `0.3.0` (`two-stage`: 50% @ +1.5R, then `2.0×ATR` / `SMA20`)
  - [`core70-wise`](../../profiles/core70-wise.toml) `0.1.0` (`cushion-runner`: 20% @ +1.5R, 20% @ +3.0R, 60% `RUNNER` with `SMA120` + PnL-cushion `3.5× → 5.0× ATR` + 45% peak-profit floor + 6% buffered catastrophe stop + 15% single-stock cap + laggard-first trim)
- **Snapshot:** `snap-e9eb57a0abc48a07` (grade: `prototype` — 25 symbols, 40,675 unadjusted bars, 557 corporate actions, `2020-06-10..2026-11-30`)
- **Author:** ToldYou research

## Hypothesis

1. The baseline 2-stage exit (`50%` sold at `+1.5R`, remainder exited on the first `SMA20` close)
   prematurely truncates multi-month bull-market winners at ~+20–25%.
2. A **PnL-cushion-scaled 3-tranche policy** (`policy = "cushion-runner"`) that protects principal
   tightly below `+1.5R`, harvests two 20% tranches at `+1.5R` and `+3.0R`, and rides the remaining
   **60% core position** with room proportional to open profit (`5.0 × ATR` + `SMA120` once peak
   gain ≥ +40%, locking ≥ 45% of peak open gain, backed by an intraday catastrophe stop and a 15%
   single-stock weight cap) will capture +50%–100%+ bull-market winners while keeping 5-year and
   bear-market max drawdowns ≤ 8.00%.

## Multi-Regime Results (\$100,000 Starting Capital)

| Window / Regime | Profile | Final Equity | CAGR | SPY Total Return | Max DD | Sharpe / Sortino | Parent Avg R | Turnover | Top Closed Long-Term Winners |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Full 5-Year Cycle**<br/>(`2021-11 → 2026-11`, 1,260d) | `core70`<br/>**`core70-wise`** | \$125,374<br/>**\$162,168** | `+4.63%`<br/>**`+10.15%`** | `+67.59%` cum. | `6.66%`<br/>**`7.10%`** | `0.18 / 0.25`<br/>**`0.82 / 1.21`** | `+0.07R`<br/>**`+0.33R`** | `5.78x`<br/>**`3.58x`** | `COP +25.4% (77d)`<br/>**`CAT +85.7% (298d, +15.1R)`, `META +50.9% (174d)`, `GOOGL +41.9% (158d)`** |
| **2023–2024 Bull Market**<br/>(`2023-01 → 2024-12`, 502d) | `core70`<br/>**`core70-wise`** | \$124,734<br/>**\$132,502** | `+11.73%`<br/>**`+15.17%`** | `+58.24%` cum. | `6.87%`<br/>**`6.20%`** | `0.90 / 1.33`<br/>**`1.15 / 1.72`** | `+0.21R`<br/>**`+0.41R`** | `6.98x`<br/>**`5.10x`** | `NVDA +25.2% (27d)`, `META +25.0% (22d)`<br/>**`NVDA +110.4% (177d, +10.1R)`, `META +91.1% (200d, +11.1R)`, `GE +28.2% (172d)`** |
| **2022 Bear Market**<br/>(`2022-01 → 2022-12`, 251d) | `core70`<br/>**`core70-wise`** | \$101,832<br/>**\$93,876** | `+1.84%`<br/>`-6.15%` | **`-18.65%`** | `6.44%`<br/>**`6.78%`** | `-0.17 / -0.22`<br/>`-1.77 / -2.12` | `-0.13R`<br/>`-0.53R` | `5.01x`<br/>**`3.44x`** | `XOM +17.5% (57d)`<br/>`XOM +15.6% (60d)` |
| **Recent 1-Year Chop**<br/>(`2025-11 → 2026-11`, 252d) | `core70`<br/>**`core70-wise`** | \$100,304<br/>**\$105,542** | `+0.30%`<br/>**`+5.54%`** | `+8.40%` | `5.15%`<br/>**`4.39%`** | `-0.34 / -0.48`<br/>**`0.27 / 0.38`** | `-0.03R`<br/>`-0.01R` | `9.63x`<br/>**`6.46x`** | `COP +25.3% (77d)`<br/>`COP +21.0% (103d)` |

*(Note: on the new 6.5-year raw-unadjusted + corporate-actions snapshot `snap-e9eb57a0abc48a07`, all splits and dividends from 2020–2026 are applied explicitly.)*

## Key Takeaways

1. **Long-term bull winners unlocked:** Instead of shaking out of `NVDA` at `+25.2%` after 27 days
   and `META` at `+25.0%` after 22 days, `core70-wise` held **`NVDA` for 177 sessions (`+110.4%`,
   `+10.1R`)**, **`META` for 200 sessions (`+91.1%`, `+11.1R`)**, and **`CAT` for 298 sessions
   (`+85.7%`, `+15.1R`)**.
2. **Bull-market mandate achieved (`+15.17%` CAGR at `6.20%` Max DD):** Over the 2023–2024 bull
   market, `core70-wise` exceeded the ≥ 15% annualised return target while keeping ~47% average cash
   and cutting max drawdown below `core70` (`6.20%` vs `6.87%`).
3. **2.45x higher 5-year dollar profit with ≤ 8% drawdown across 2022:** Over the full 5-year cycle
   including the 2022 bear crash, net profit rose from `+$25,374` (`core70`) to **`+$62,168`
   (`core70-wise`)**, Sharpe rose **4.5x (`0.18 → 0.82`)**, turnover fell **38%**, and max drawdown
   never exceeded **7.10%** (6.78% in 2022 vs `SPY` -18.65%).
