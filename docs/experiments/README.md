# Experiments

Research notes. One file per experiment: `YYYY-MM-DD-<slug>.md`, using [template.md](template.md).

## Index of Completed Experiments

| Date | Experiment | Snapshot Alias (`snapshot_id`) | Key Finding |
| --- | --- | --- | --- |
| 2026-12-01 | [Three-Strategy Signal Comparison](2026-12-01-signal-comparison.md) | `us-leaders-2024-2026` (`snap-6ee8c3a0d45d4d03`) | Expanding to 24 sub-industry leaders lifted `core70` exposure to 61.0% and 1Y CAGR to +9.07% (3.99% DD). |
| 2026-12-01 | [Phase 5 Statistical Validation of `core70`](2026-12-01-core70-validation.md) | `us-leaders-2024-2026` (`snap-6ee8c3a0d45d4d03`) | 10/10 ±20% parameter perturbations stayed profitable (worst DD 5.45%); true parent win rate was 42.1%. |
| 2026-12-01 | [Wise 3-Tranche Sell Strategy & Bear/Bull Regimes](2026-12-01-wise-sell-strategy.md) | `us-leaders-2020-2026` (`snap-e9eb57a0abc48a07`) | `core70-wise` (`0.2.0`) hit **+19.93% CAGR** (6.19% DD) in the 2023–24 bull market, held `NVDA` +110% / `META` +91% / `CAT` +86%, and capped 2022 bear max DD at **6.74%**. |
| 2026-12-01 | [8-Sector Lowest Trailing P/E Audit & Multi-Cycle Test](2026-12-01-lowest-pe-8-sectors.md) | `us-value8-pe-2020-2026` (`snap-30d5e1f9bd1b01bf`) | `value8-pe` beat `core70-wise` in 2022 bear (`-3.28%` vs `-6.48%`) and 2025–26 rotation (`+12.69%` vs `+7.07%`), but lagged in 2023–24 bull (`+6.06%` vs `+19.93%`) due to `VZ`/`PFE`/`GM` value traps; `SMA(100)` filter lifted bull CAGR to `+10.31%` (5.87% DD). |

## Reproducible Regime Commands

All benchmark datasets are persisted under `$TOLDYOU_DATA_DIR` (`~/.toldyou/data`). Inspect them
anytime with `uv run toldyou data list`, and reproduce any regime window directly:

```bash
# 1. 2022 Bear Market Stress Test (SPY -18.65%, peak-to-trough -24.5%)
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml \
  --snapshot us-leaders-2020-2026 --start 2022-01-03 --end 2022-12-30

# 2. 2023-2024 Two-Year Bull Market Evaluation
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml \
  --snapshot us-leaders-2020-2026 --start 2023-01-03 --end 2024-12-31

# 3. Full 5-Year Multi-Cycle Run (1,260 NYSE sessions: Bear + Bull + Chop)
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml \
  --snapshot us-leaders-2020-2026 --sessions 1260

# 4. Full 5-Year Statistical Validation (IS/OOS + Walk-Forward + Sensitivity + 5,000 MC Paths)
uv run toldyou validate --profile profiles/core70-wise.toml \
  --snapshot us-leaders-2020-2026 --sessions 1260 --mc-paths 5000
```

## Rules

- Write the hypothesis **before** running anything, so results can't reshape the question.
- Record failed and inconclusive experiments too; they stop us repeating them.
- Commit the summary and key tables here. Full outputs stay in `$TOLDYOU_DATA_DIR/runs/`,
  referenced by `run_id` and snapshot alias.
- Results from a `prototype`-grade snapshot must say so at the top.
