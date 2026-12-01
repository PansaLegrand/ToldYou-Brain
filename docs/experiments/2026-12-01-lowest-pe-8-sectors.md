# Experiment: 8-Sector Lowest Trailing P/E Strategy Audit & Multi-Cycle Test

- **Date:** 2026-12-01
- **Profiles tested:**
  - [`profiles/core70-wise.toml`](../../profiles/core70-wise.toml) (`0.2.0`, `trend-momentum` baseline)
  - [`profiles/value8-pe.toml`](../../profiles/value8-pe.toml) (`0.1.0`, `sha256:992bf660fa0059696be935230a70df1a278b9378b8fdbd3737b7243ea4112512`)
  - [`profiles/value8-pe-trend.toml`](../../profiles/value8-pe-trend.toml) (`0.1.0`, `sha256:669a9a1372c591b4a7ef8e372dd3e3e8f65959b1b88dce6d53208ef0005850ea`)
- **Snapshot:** `snap-30d5e1f9bd1b01bf` (alias: `us-value8-pe-2020-2026`, grade: **`prototype`** — Yahoo Finance unadjusted prices + corporate actions, FRED `DTB3` T-bills, and **`validated`**-grade SEC EDGAR XBRL `10-Q`/`10-K` filings; overall snapshot inherits lowest input grade `prototype` because Yahoo lacks delisted-security survivorship coverage)

> [!IMPORTANT]
> Because overall price history comes from `yfinance` (`prototype` grade — fixed 32 pre-2020 S&P
> 100/500 blue-chips without delisted constituents), results below evaluate **cross-sectional signal
> & risk-engine mechanics without filing-date or split look-ahead**, not final live promotion.

## 1. Pre-Test Module Audit: What Needed Patching Before Running P/E Fairly?

Before running an 8-sector lowest-P/E test, auditing `ToldYou-Brain` (`v0.3`) surfaced **three gaps**
that would have forced an amateur or biased test if left unpatched:

1. **Point-in-time fundamental store & filing-date visibility (`FundamentalPoint`, `fundamentals.parquet`):**
   - Naive backtests use today's P/E or period-end dates (`2024-12-31`), leaking earnings 30–60 days
     before the `10-Q`/`10-K` was actually filed with the SEC.
   - Worse, SEC EDGAR XBRL comparative frames retroactively restate prior EPS after stock splits in
     later filings.
   - **Patch applied:** Added `SecEdgarFundamentalsProvider` (`src/toldyou_brain/data/fundamentals.py`)
     extracting the **earliest `filed` date** per `(period_start, period_end)` across `10-Q`/`10-K`
     filings (prioritising `EarningsPerShareDiluted` with ASC 260 loss-quarter fallback to `Basic`),
     stored in SHA-256-verified `fundamentals.parquet`.
   - **Real-world XBRL nuance discovered during ingest:** SEC EDGAR's `companyfacts` endpoint strips
     facts carrying `StatementClassOfStockAxis` dimensions (affecting multi-class issuers such as
     `V` and `BRK.B`). All 32 selected candidates across the 8 sectors were verified to have 36–59
     continuous unsegmented `10-Q`/`10-K` EPS filings through late 2026.
2. **Split-invariant LTM EPS assembly inside `MarketView` (`ttm_eps`, `pe_ratio`):**
   - Added strict `available_at <= view.as_of` lookup, handling full-year `10-K`s, 4 contiguous
     `10-Q`s, and the Wall Street LTM stub (`FY_10K + newer_10Qs - matching_prior_year_10Qs`),
     adjusting historical EPS **only** for splits with `available_at < split.ex_date <= as_of`.
3. **Cross-sectional sector ranking (`strategy = "lowest-pe-sector"`):**
   - Previous signals evaluated each ticker independently. Added `LowestPeSectorConfig` and
     `_eval_lowest_pe_sector`, passing `sectors=profile.universe.leaders` so only the #1 cheapest
     positive-P/E stock (`0 < P/E <= max_pe`) in each sector is eligible, with scheduled 21-session
     peer rotation (`rotation_pe_discount = 0.05`) and fail-closed guards if a snapshot lacks
     `fundamentals.parquet`.

## 2. Hypothesis (Written Prior to Execution)

Holding risk architecture constant (`30%` T-bill floor, `5%` drawdown circuit breaker, `20%`
bear-regime new-entry cap, `cushion-runner` exits):
- Pure `value8-pe` (`1` lowest-P/E stock per sector across 8 sectors) should **outperform**
  `core70-wise` during valuation-compression / rate-hike bear markets (`2022`) and value-rotation
  years (`2025–2026`),
- But **underperform** `core70-wise` during growth/AI bull markets (`2023–2024`) due to **value
  traps** (buying optically cheap `6x–9x` P/E stocks with peaking or declining earnings while
  excluding high-multiple compounders like `NVDA` and `LLY`),
- Adding an `SMA(100)` falling-knife filter (`value8-pe-trend`) should mitigate bull-market value
  traps and reduce drawdown during 2023–2024.

## 3. Empirical Results Across Four Market Regimes

### A. Full 5-Year Multi-Cycle (`2021-11-22 → 2026-11-30`, 1,260 NYSE Sessions, `SPY +67.59%`)

| Profile | CAGR | Max DD | Sharpe / Sortino | Alpha / Beta | Avg Exp | Parent Trades | Win% | Avg R | Turnover |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `core70-wise` (`0.2.0`) | **+10.05%** | 7.10% | **0.81 / 1.20** | +7.67% / 0.19 | 42.8% | 213 | 41.8% | +0.33R | 4.30x |
| `value8-pe` (`0.1.0`) | +5.30% | 7.11% | 0.29 / 0.42 | +3.79% / 0.13 | 35.8% | 199 | 37.2% | +0.11R | 3.58x |
| `value8-pe-trend` (`0.1.0`) | +4.46% | **6.96%** | 0.18 / 0.25 | +2.95% / 0.13 | 34.4% | 236 | 41.5% | +0.06R | 4.17x |

*(Sanity check: `core70-wise` reproduced the exact byte-for-byte `+10.05%` CAGR / `7.10%` Max DD /
`213` parent trades on `snap-30d5e1f9bd1b01bf` that it produced on `us-leaders-2020-2026`, proving
zero cross-contamination from adding 13 value tickers and 1,182 fundamental records.)*

### B. 2022 Bear Market (`2022-01-03 → 2022-12-30`, 251 Sessions, `SPY -18.65%`)

| Profile | CAGR | Max DD | Sharpe / Sortino | Alpha / Beta | Avg Exp | Parent Trades | Win% | Avg R |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `core70-wise` (`0.2.0`) | -6.48% | **6.74%** | -1.86 / -2.23 | -5.48% / 0.06 | 18.5% | 33 | 15.2% | -0.56R |
| `value8-pe` (`0.1.0`) | **-3.28%** | 6.77% | **-1.42 / -1.74** | **-1.78% / 0.08** | 17.4% | 24 | **20.8%** | **-0.42R** |
| `value8-pe-trend` (`0.1.0`) | -4.56% | 7.16% | -1.89 / -2.13 | -3.52% / 0.06 | 12.1% | 29 | 17.2% | -0.44R |

### C. 2023–2024 AI & Growth Bull Market (`2023-01-03 → 2024-12-31`, 502 Sessions, `SPY +58.24%`)

| Profile | CAGR | Max DD | Sharpe / Sortino | Alpha / Beta | Avg Exp | Parent Trades | Win% | Avg R |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `core70-wise` (`0.2.0`) | **+19.93%** | 6.19% | **1.51 / 2.32** | **+4.66% / 0.59** | 56.7% | 86 | **45.4%** | **+0.66R** |
| `value8-pe` (`0.1.0`) | +6.06% | 8.04% | 0.38 / 0.55 | +0.52% / 0.23 | 38.2% | 98 | 36.7% | +0.08R |
| `value8-pe-trend` (`0.1.0`) | +10.31% | **5.87%** | 0.88 / 1.29 | +0.73% / 0.39 | 55.7% | 130 | 44.6% | +0.18R |

### D. Recent 1-Year Rotational Window (`2025-11-28 → 2026-11-30`, 252 Sessions, `SPY +8.40%`)

| Profile | CAGR | Max DD | Sharpe / Sortino | Alpha / Beta | Avg Exp | Parent Trades | Win% | Avg R |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `core70-wise` (`0.2.0`) | +7.07% | **4.10%** | 0.44 / 0.61 | +5.52% / 0.18 | 61.4% | 60 | 41.7% | +0.06R |
| `value8-pe` (`0.1.0`) | **+12.69%** | 4.54% | **1.19 / 1.83** | **+11.04% / 0.13** | 60.2% | 53 | 37.7% | **+0.22R** |
| `value8-pe-trend` (`0.1.0`) | +4.52% | 6.20% | 0.16 / 0.22 | +2.70% / 0.22 | 60.9% | 70 | **42.9%** | +0.06R |

## 4. What Stocks Did `value8-pe` Actually Pick? (Value Winners vs. Value Traps)

Inspecting the 199 parent round-trip trades (`bt-value8-pe-20211122-20261130-992bf660fa`) reveals
classic institutional Value-factor behaviour:

| Sector | Picks (`trades`, `net PnL`) | Total Sector PnL | Win% | Diagnosis |
| --- | --- | --- | --- | --- |
| **Industrials** | `DE` (13x, +\$2,386), `UNP` (8x, +\$1,727), `CAT` (2x, -\$214) | **+\$3,898.50** | 47.8% | Cyclical industrial leaders bought at 11x–15x P/E worked well |
| **Consumer Staples** | `MO` (21x, +\$3,400), `PG` (1x, +\$423) | **+\$3,823.66** | 50.0% | Deep-value cash cow (`MO` at 8x–10x P/E) compounded steadily |
| **Energy** | `MPC` (12x, +\$4,551), `EOG` (11x, -\$791) | **+\$3,759.60** | 39.1% | `MPC` rode the 2022 energy boom (+37.9%, +\$3,313, +5.10R) |
| **Technology** | `CSCO` (13x, +\$1,753), `MSFT` (5x, -\$508) | **+\$1,245.91** | 38.9% | Profitable, but skipped `NVDA` (`35x–70x` P/E) throughout the AI boom |
| **Healthcare** | `PFE` (18x, -\$896), `UNH` (6x, +\$1,883), `AMGN` (1x, -\$535) | **+\$452.68** | 36.0% | **Peak-earnings trap:** `PFE` looked `7x` P/E on trailing COVID vaccine EPS before earnings collapsed |
| **Communication** | `VZ` (29x, -\$587) | **-\$586.80** | 31.0% | **Classic value trap:** `VZ` at `7x–9x` blocked `META` and `NFLX` |
| **Consumer Disc.** | `GM` (26x, -\$1,206), `HD` (1x, +\$1,608), `AMZN` (1x, -\$1,095), `MCD` (1x, -\$622) | **-\$1,315.62** | 31.0% | **Cyclical auto trap:** `GM` stayed perpetually at `4x–6x` P/E |
| **Financials** | `JPM` (9x, +\$2,504), `BAC` (14x, -\$2,297), `GS` (7x, -\$3,169) | **-\$2,961.97** | 30.0% | `BAC` & `GS` chopped on rate volatility while `JPM` made +\$2.5k |

- **Risk protection verified:** Across all 199 parent trades over 5 years, the **single largest loss
  was `-\$1,095.26` (`-1.09%` of initial equity, `-1.30R`)**, proving the `risk` and `portfolio`
  layers protect even naive fundamental strategies from catastrophic single-stock blowups.
- **5-Year Validation (`val-value8-pe-20211122-20261130-992bf660fa`):**
  - **Out-of-Sample (30%: `2025-05-30 → 2026-11-30`):** **+20.41% CAGR**, **4.52% Max DD**, Sharpe
    `2.12` / Sortino `3.33` (`PASS` on OOS return & drawdown).
  - **Parameter Sensitivity (±20%):** **10/10 perturbations profitable** (`+4.79%` to `+8.82%` CAGR,
    worst Max DD `7.73%` — `PASS`).
  - **Monte Carlo (`5,000` paths, `n=199`):** 95th-percentile path drawdown `16.28%` (`FAIL` against
    `<= 8.00%` promotion gate because 37.2% win rate + `+0.11R` expectancy produces extended losing
    streaks in 2023–2024 Fold 2 `-2.57%` CAGR). Verdict correctly issued: **`HOLD (Research Only)`**.

## 5. Reproduction Commands

```bash
# Compare Trend-Momentum vs. Pure Lowest-P/E vs. Trend-Filtered Lowest-P/E:
uv run toldyou compare profiles/core70-wise.toml profiles/value8-pe.toml profiles/value8-pe-trend.toml \
  --snapshot us-value8-pe-2020-2026 --sessions 1260

# 2022 Bear Market Stress Window:
uv run toldyou compare profiles/core70-wise.toml profiles/value8-pe.toml profiles/value8-pe-trend.toml \
  --snapshot us-value8-pe-2020-2026 --start 2022-01-03 --end 2022-12-30

# 2023-2024 Bull Market Window:
uv run toldyou compare profiles/core70-wise.toml profiles/value8-pe.toml profiles/value8-pe-trend.toml \
  --snapshot us-value8-pe-2020-2026 --start 2023-01-03 --end 2024-12-31

# Full 5-Year Statistical Validation:
uv run toldyou validate --profile profiles/value8-pe.toml \
  --snapshot us-value8-pe-2020-2026 --sessions 1260 --mc-paths 5000
```
