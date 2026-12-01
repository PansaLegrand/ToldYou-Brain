# 2026-12-01: PnL-Cushion-Scaled 3-Tranche Sell Strategy (`core70-wise` `0.2.0`) Across 5-Year Bull & Bear Cycles

- **Profiles:**
  - [`core70`](../../profiles/core70.toml) `0.3.0` (`two-stage`: 50% @ +1.5R, then `2.0×ATR` / `SMA20`)
  - [`core70-wise`](../../profiles/core70-wise.toml) `0.2.0` (`sha256:ce0bd34ad39959adc1ae591666f02ace78b02eb7f3acaf337a7afdd61d55cb0a`)
- **Snapshot:** `us-leaders-2020-2026` (`snap-e9eb57a0abc48a07`, grade: `prototype` — 25 symbols, 40,675 unadjusted bars, 557 corporate actions, `2020-06-10..2026-11-30`)
- **Persisted Validation Run:** `val-core70-wise-20211122-20261130-ce0bd34ad3`
- **Author:** ToldYou research

## Hypothesis

1. Baseline `core70` (`50%` out at `+1.5R`, remainder exited on the first `SMA20` close) cuts
   multi-month bull-market leaders short at ~+20–25%.
2. **`core70-wise` (`0.2.0`)** combines:
   - **Tight principal defense (`0%` to `+12%` gain):** `2.25 × ATR(20)` stop, `SMA50` thesis floor,
     `75`-session time stop.
   - **3-tranche profit harvesting:** `20%` at `+1.5R` (stop → breakeven), `25%` of remaining at
     `+3.0R`, leaving **60% core shares** in `RUNNER`.
   - **PnL-cushion giveback curve:** once peak profit ≥ `+40%`, daily-close room expands to
     `5.0 × ATR(20)` and structural `SMA(120)` while locking ≥ `45%` of peak open dollar gain.
   - **Overnight & bear-market protection:** always-live `6%`-buffered broker catastrophe stop,
     `15%` single-stock runaway cap, `laggards-first` portfolio trim, and **`bear_regime_exposure_cap = 0.20`**
     when `SPY <= SMA(200)` (holding ≥ 80% in T-bills during bear markets).

## 1. Multi-Regime Comparison (`core70` `0.3.0` vs. `core70-wise` `0.2.0`)

| Window / Regime | Profile | CAGR | SPY Total Return | Max DD | Sharpe / Sortino | Alpha / Beta | Avg Exposure | Parent Trades (Win%, Avg R) | Turnover |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Full 5-Year Cycle**<br/>(`2021-11-22 → 2026-11-30`, 1,260d) | `core70`<br/>**`core70-wise`** | `+4.63%`<br/>**`+10.05%`** | `+67.59%` cum. | `6.66%`<br/>**`7.10%`** | `0.18 / 0.25`<br/>**`0.81 / 1.20`** | `+2.86% / 0.16`<br/>**`+7.67% / 0.19`** | `37.4%`<br/>`42.8%` | `293` (`38.2%`, `+0.07R`)<br/>**`213` (`41.8%`, `+0.33R`)** | `5.78x`<br/>**`4.30x`** |
| **2023–2024 Bull Market**<br/>(`2023-01-03 → 2024-12-31`, 502d) | `core70`<br/>**`core70-wise`** | `+11.73%`<br/>**`+19.93%`** | `+58.24%` cum. | `6.87%`<br/>**`6.19%`** | `0.90 / 1.33`<br/>**`1.51 / 2.32`** | `-1.02% / 0.52`<br/>**`+4.66% / 0.59`** | `51.3%`<br/>`56.7%` | `147` (`41.5%`, `+0.21R`)<br/>**`86` (`45.4%`, `+0.66R`)** | `6.98x`<br/>**`4.34x`** |
| **2022 Bear Market**<br/>(`2022-01-03 → 2022-12-30`, 251d) | `core70`<br/>**`core70-wise`** | `+1.84%`<br/>`-6.48%` | **`-18.65%`** *(DD -24.5%)* | `6.44%`<br/>**`6.74%`** | `-0.17 / -0.22`<br/>`-1.86 / -2.23` | `+5.14% / 0.17`<br/>`-5.48% / 0.06` | `30.9%`<br/>**`18.5%`** | `52` (`32.7%`, `-0.13R`)<br/>`33` (`15.2%`, `-0.56R`) | `5.01x`<br/>**`3.17x`** |
| **Recent 1-Year**<br/>(`2025-11 → 2026-11`, 252d) | `core70`<br/>**`core70-wise`** | `+0.30%`<br/>**`+7.07%`** | `+8.40%` | `5.15%`<br/>**`4.10%`** | `-0.34 / -0.48`<br/>**`0.44 / 0.61`** | — | — | `101`<br/>**`60`** | `9.63x`<br/>**`6.0x`** |

## 2. Five-Year Statistical Validation of `core70-wise` (`0.2.0`)

- **Out-of-Sample (30%: `2025-05-30 → 2026-11-30`, 378d):** **PASS** — **+21.34% CAGR**, **5.32% Max DD**, Sharpe **1.86**, Sortino **2.90**, 51.6% parent win rate, **+0.80R** mean R-multiple.
- **Sequential Walk-Forward Folds (`3/4` profitable across 5 years):**
  - Fold 1 (`2021-11 → 2023-02`, 2022 bear crash): `-2.71%` CAGR, **7.10% Max DD**
  - Fold 2 (`2023-02 → 2024-05`, bull expansion): **+24.11% CAGR**, **6.32% Max DD**, Sharpe **1.85**
  - Fold 3 (`2024-05 → 2025-08`): **+8.02% CAGR**, **6.45% Max DD**
  - Fold 4 (`2025-08 → 2026-11`): **+14.48% CAGR**, **4.86% Max DD**, Sharpe **1.17**
- **±20% Parameter Sensitivity Plateau:** **PASS (`10/10` positive)** — every perturbation across 5
  years stayed profitable (`+1.52%` to `+8.77%` CAGR) and **worst 5-year max drawdown was 7.92%**
  (all 10 perturbations stayed ≤ 8.00%).
- **5,000-Path Seeded Monte Carlo (`n=213` parent trades):** 5th / 50th / 95th percentile terminal
  returns **+17.05% / +51.54% / +104.23%**; median max drawdown **6.73%**.

## Reproduction Commands

```bash
uv run toldyou data list
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml --snapshot us-leaders-2020-2026 --start 2022-01-03 --end 2022-12-30
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml --snapshot us-leaders-2020-2026 --start 2023-01-03 --end 2024-12-31
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml --snapshot us-leaders-2020-2026 --sessions 1260
uv run toldyou validate --profile profiles/core70-wise.toml --snapshot us-leaders-2020-2026 --sessions 1260 --mc-paths 5000
```
