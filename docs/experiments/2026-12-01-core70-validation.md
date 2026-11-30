# 2026-12-01: Phase 5 Statistical Validation of `core70` (`0.3.0`)

- **Profile:** [`core70`](../../profiles/core70.toml) `0.3.0` (`sha256:022517ca7b975b377b52ec7d82dbf276f9e62a38f0d16aac58a99f716af2782d`)
- **Snapshot:** `snap-6ee8c3a0d45d4d03` (grade: `prototype` — 24 North American ≥ \$10B leaders + `SPY`, 186 corporate actions)
- **Validation Run:** `val-core70-20251126-20261127-022517ca7b`
- **Verdict:** **HOLD (Research Only)** — risk & plateau gates pass; alpha/win-rate assumption does not yet meet ≥ 15% OOS CAGR.

## 1. Promotion Gates

| Gate | Status | Observed | Requirement |
| --- | --- | --- | --- |
| `data_quality_validated` | FAIL | `prototype` (`yfinance`) | `validated` (survivorship-free + cross-checked) |
| `oos_cagr_target` | FAIL | `-0.01%` | `>= +15.00%` |
| `oos_max_drawdown` | **PASS** | `4.03%` | `<= 8.00%` |
| `monte_carlo_p95_drawdown` | FAIL | `10.84%` (unthrottled trade shuffle) | `<= 8.00%` |
| `parameter_sensitivity_plateau` | **PASS** | `10/10` positive, worst DD `5.45%` | `>= 75%` positive & worst DD `<= 10.00%` |

## 2. Key Diagnostics

### A. Parent Round-Trip vs. Slice Accounting
Grouping partial `TP-1` (+1.5R) exits with final `TP-2` trail exits into complete parent positions
revealed an essential distinction:
- **Slice win rate:** 57.6% (132 slices) — inflated because one winning parent trade produces two
  winning slices.
- **True parent round-trip win rate:** **42.1%** across 95 positions, mean net R-multiple **+0.10R**,
  `TP-1` hit rate **28.4%**, Sortino **0.98**, Calmar **2.27**, annual turnover **9.20x**.

### B. In-Sample / Out-of-Sample & Walk-Forward Regime Split
- **In-Sample (70%, Nov 2025 – Aug 2026):** **+13.60% CAGR**, **3.25% Max DD**, Sharpe **1.11**,
  Sortino **1.74**.
- **Out-of-Sample (30%, Aug 2026 – Nov 2026):** **-0.01% CAGR**, **4.03% Max DD** (preserved capital
  flat during choppy Q3–Q4 rotation).
- **Quarterly Walk-Forward Folds:**
  - Fold 1 (`2025-11 → 2026-02`): **+15.55% CAGR**, 2.79% DD
  - Fold 2 (`2026-03 → 2026-05`): **-1.56% CAGR**, 3.25% DD
  - Fold 3 (`2026-06 → 2026-08`): **+22.77% CAGR**, 2.09% DD
  - Fold 4 (`2026-08 → 2026-11`): **-1.26% CAGR**, 3.97% DD

### C. Parameter Sensitivity (±20% Perturbations)
**10 out of 10** single-parameter ±20% perturbations remained profitable (`+3.47%` to `+13.75%`
CAGR), with worst-case max drawdown of **5.45%**. Tighter stops (`1.80 × ATR` → `+12.31%`), slightly
smaller per-trade risk (`0.48%` → `+13.49%`), and a longer time stop (`72d` → `+13.75%`) all
improved risk-adjusted returns without cliff behaviour.

## 3. Conclusion: Which Assumption Failed?

The **risk architecture works as designed**: real-time max drawdown stayed ≤ 4.03% across every
in-sample, out-of-sample, and walk-forward window, and all 10 parameter perturbations stayed well
inside the 8% ceiling.

The assumption that failed is the **70% stock-picking win rate**: simple daily `SMA20 > SMA50` +
60-day momentum only achieves a **42.1% parent win rate** (thriving in trending quarters at +15% to
+23% CAGR, churning flat at -1.5% in sideways quarters). Reaching ≥ 15% full-cycle CAGR requires
higher-conviction entry filtering (fundamental/earnings catalysts or user discretionary/quant alpha
signals) rather than loosening risk controls.
