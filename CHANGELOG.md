# Changelog

All notable changes to the code are documented here. Strategy rule changes are tracked
per profile in `docs/strategy/<name>/changelog.md`.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Foundation docs: architecture, data, backtesting, reproducibility, ADRs 0001–0007.
- Strategy documentation workflow with version and fingerprint enforcement.
- Project scaffold: uv, ruff, mypy (strict), pytest + hypothesis, pre-commit, GitHub Actions CI.
- Core domain types (`Symbol`, `Side`, `Bar`) and Decimal money helpers.
- Strict strategy profile schema, loader, fingerprinting, and the `core70` profile.
- `toldyou` CLI: `version`, `profile validate`, `profile show`, `profile fingerprint`.
- Architecture tests for layering and wall-clock usage.
- Apache-2.0 `LICENSE`.
- End-to-end vertical pipeline across all layers (`contracts`, `data`, `features`, `signals`,
  `portfolio`, `risk`, `engine`, `backtest`, `analytics`, `live`, and `cli` commands
  `data ingest`, `backtest`, `compare`, and `decide`).
- Official NYSE (`XNYS`) calendar integration for missing-session checks and Friday/pre-holiday
  `OrderIntent.valid_until` timestamps.
- Raw unadjusted bars + `corporate_actions.parquet` storage, point-in-time backward split/dividend
  adjustment inside `MarketView`, and ex-date share/stop split + dividend handling in `backtest`.
- Polymorphic `[signal]` discriminated union and three comparable profiles (`core70` `0.3.0`,
  `core70-pullback` `0.1.0`, `core70-rs` `0.1.0`) across 24 North American ≥ \$10B sub-industry
  leaders, plus ADR-0008 for the Phase 6 HTTP Decision API.
- Parent round-trip trade accounting (`ParentTrade` net R-multiples, `TP-1` hit rate), Sortino,
  Calmar, annual portfolio turnover, and `toldyou validate` (70/30 IS/OOS split, sequential
  walk-forward folds, ±20% parameter-sensitivity sweep, and seeded Monte Carlo resampling).
- Polymorphic `[take_profit]` union adding `policy = "cushion-runner"` (`core70-wise` `0.2.0`):
  3-tranche PnL-cushion-scaled exits (`ENTERED → SCALED_OUT → RUNNER`), profit-retention floor,
  buffered intraday catastrophe stops, 15% single-stock runaway cap, laggard-first rebalancing,
  and 20% bear-regime new-entry exposure cap (`SPY <= SMA200`).
- Reusable snapshot aliases (`toldyou data list`, `toldyou data alias`, `--alias` on ingest) and
  explicit `--start` / `--end` regime window flags on `backtest`, `compare`, and `validate`.
- Point-in-time SEC EDGAR XBRL fundamentals (`FundamentalPoint`, `SecEdgarFundamentalsProvider`,
  `fundamentals.parquet`, `MarketView.ttm_eps()`, `MarketView.pe_ratio()` keyed strictly by
  `available_at <= as_of` with post-filing split invariance) and cross-sectional sector value
  strategy `lowest-pe-sector` (`value8-pe` `0.1.0`, `value8-pe-trend` `0.1.0`).
- Phase 6 HTTP Decision API & `ToldYou-Broker` integration (`contracts` `v0.2`,
  `StopSyncInstruction`, `DecisionResponse`, `HealthResponse`, `toldyou schema export`, and
  FastAPI `toldyou serve` with Bearer auth, `XNYS` freshness guard, idempotent `run_id` replay,
  and single-session turnover sanity cap).
