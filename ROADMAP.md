# Roadmap

ToldYou-Brain is built bottom-up: risk primitives and an honest backtester come
**before** any strategy is allowed near a live account. Each phase has explicit exit
criteria; a phase is not done until they all pass.

```mermaid
flowchart LR
    P0["P0<br/>Foundation"] --> P1["P1<br/>Data & Calendar"]
    P1 --> P2["P2<br/>Risk Primitives"]
    P2 --> P3["P3<br/>Portfolio & Risk Engine"]
    P3 --> P4["P4<br/>Backtester"]
    P4 --> P5["P5<br/>Multi-Strategy & Validation"]
    P5 --> P6["P6<br/>HTTP Decision API"]
    P6 --> P7["P7<br/>Open-Source Release"]
```

Status legend: ⬜ not started · 🟨 in progress · ✅ done

---

## Phase 0 — Foundation ✅

Make the repo something you can trust to grow.

- ✅ README and roadmap
- ✅ Foundation design docs: [architecture](docs/architecture.md), [data](docs/data.md),
  [backtesting](docs/backtesting.md), [reproducibility](docs/reproducibility.md)
- ✅ ADRs 0001–0008 (brain/executor split, file storage, data providers, own backtester,
  Decimal, versioned profiles, time and calendar, HTTP decision API)
- ✅ Strategy documentation workflow: spec + changelog per profile, enforced by tests
- ✅ `pyproject.toml` with `uv`, Python 3.12, `src/` layout, `uv.lock`
- ✅ Tooling: ruff (lint + format), mypy `--strict`, pytest, hypothesis, pre-commit
- ✅ CI (GitHub Actions): lint → format → type-check → test with coverage → profile validation
- ✅ Core domain types: `Symbol`, `Side`, `Bar`, `CorporateAction`, `RatePoint`, Decimal helpers
- ✅ Profile schema (pydantic, strict), loader, fingerprint, `profiles/core70.toml`, `toldyou` CLI
- ✅ Architecture tests: layer imports, no wall clock in decision code, docs links resolve
- ✅ `CONTRIBUTING.md`, `SECURITY.md`, `AGENTS.md`, `CHANGELOG.md`, PR template, Apache-2.0 `LICENSE`
- ⬜ First CI run green on GitHub (deferred while repo stays local)

---

## Phase 1 — Data Layer & Market Realism ✅

Clean, point-in-time data with official NYSE calendar awareness and raw + corporate-action support.
Design: [docs/data.md](docs/data.md).

- ✅ Provider interfaces (`BarProvider`, `CorporateActionProvider`, `RateProvider`) with quality grades
- ✅ Adapters: `yfinance` (raw unadjusted OHLCV + splits/dividends), keyless `FRED` CSV (`DTB3` with
  `^IRX` fallback), `sec-edgar` (point-in-time XBRL `10-Q`/`10-K` diluted EPS keyed by filing date),
  local CSV, and deterministic NYSE-session `synthetic`
- ✅ Parquet snapshot store (`bars.parquet`, `corporate_actions.parquet`, `fundamentals.parquet`,
  `rates.parquet`, `manifest.json` with SHA-256 verification)
- ✅ NYSE trading calendar (`exchange_calendars` `XNYS`): holiday/weekend awareness, missing-session
  quality checks, and next-NYSE-session `OrderIntent.valid_until` expiry
- ✅ Point-in-time backward split & dividend adjustment inside `MarketView` (only actions with
  `ex_date <= as_of` are applied; simulated fills and per-share fees run on raw traded prices)
- ✅ User-curated North American ≥ \$10B industry-leader universe grouped by macro sector

**Exit criteria:** 2-year history for the curated universe ingests and loads in seconds; known stock
splits adjust historical indicators without look-ahead while simulated shares/stops split cleanly on
`ex_date`; Friday decisions expire after Monday's NYSE session. *(Met.)*

---

## Phase 2 — Features & Risk Primitives ✅

Small, pure, heavily tested functions. Most of the safety of the system lives here.

- ✅ Indicators: ATR(n), SMA, Wilder RSI(n), realised volatility, momentum, SPY 200-day regime filter
- ✅ Position sizing: `size = risk_budget × equity / stop_distance`, rounded down to whole shares
- ✅ Stop & concentration checks: ATR stop, breakeven stop, trailing stop, per-name & sector caps

**Exit criteria:** property-based tests prove that, for any valid input, a sized position never
risks more than the configured cap at its stop and never breaches the per-name weight cap. *(Met.)*

---

## Phase 3 — Portfolio & Risk Engine ✅

Turn signals plus current holdings into a target portfolio that obeys every rule.

- ✅ Portfolio constructor: rank candidates, apply equal-risk sizing, enforce 8–10 holdings,
  25% macro-sector caps, and the 70% exposure ceiling (≥ 30% cash floor)
- ✅ Cash floor and rebalance band (trim above 75%; refill below 65% only on new signals)
- ✅ Per-position lifecycle state machine: `entered → scaled_out (stop at breakeven) → exited`
- ✅ First-class exit reasons (`initial_stop`, `breakeven_stop`, `trail_stop`, `time_stop`,
  `thesis_stop`, `take_profit_1`, `circuit_breaker`, `rebalance_trim`)
- ✅ Account circuit breaker: exposure cap drops to 35% at a 5% drawdown; staged reset rules
- ✅ Shared pure `engine.decide()` producing deterministic `OrderIntent`s

**Exit criteria:** scenario tests for each rule produce the exact expected intents; the engine is
fully deterministic for a given input. *(Met.)*

---

## Phase 4 — Backtester ✅

An event-driven daily simulator that reuses the **same** portfolio and risk engine as live.
Design: [docs/backtesting.md](docs/backtesting.md).

- ✅ Post-close decision via `engine.decide()`; next-session open fills (sells before buys)
- ✅ Ex-date split adjustments on held shares/stops and cash dividend accrual on unadjusted prices
- ✅ Gap handling: stops gapped through fill at the open, not the stop price
- ✅ IBKR per-share commission + minimum, slippage bps, and 30% cash-floor guard on gap-ups
- ✅ Cash sleeve accrues T-bill yield daily
- ✅ Reports & side-by-side comparison (`toldyou backtest`, `toldyou compare`): CAGR, max drawdown,
  Sharpe, SPY alpha/beta, exposure, win rate by regime, payoff ratio, exits by reason

**Exit criteria:** deterministic replay verified; look-ahead queries rejected by `MarketView`;
gap-through-stop fills verified at the open; split handling verified. *(Met.)*

---

## Phase 5 — Multi-Strategy R&D & Statistical Validation 🟨

Make adding strategies effortless, compare candidate methodologies head-to-head, and try to break
every winning strategy before trusting it.

- ✅ Polymorphic `[signal]` discriminated union in `Profile` (each strategy brings its own strict
  typed config schema)
- ✅ Reference strategies implemented and comparable via `toldyou compare`:
  - `trend-momentum` (moving-average alignment + medium-term momentum)
  - `pullback-uptrend` (controlled RSI dip & bounce inside structural uptrends)
  - `relative-strength` (volatility-adjusted excess return over `SPY` in uptrends)
  - `lowest-pe-sector` (cross-sectional 1-per-sector lowest trailing P/E using point-in-time SEC EDGAR `10-Q`/`10-K` filing dates, with optional falling-knife trend filter)
- ✅ Parent round-trip trade accounting (net R-multiples across `TP-1` + `TP-2`), Sortino, Calmar,
  and annualised turnover
- ✅ `toldyou validate`: strict 70/30 in-sample / out-of-sample split + rolling walk-forward harness
- ✅ Parameter-sensitivity sweeps (±20% perturbation across stops, targets, sizing, and trend MAs)
- ✅ Seeded Monte Carlo trade resampling (5th/50th/95th percentile returns & max drawdown, plus
  probability of breaching the 8% ceiling)
- ✅ Multi-year stress windows (2022 bear market + 2023–2026 bull/rotational regimes) tested via
  `--sessions` and `--start`/`--end`
- ⬜ **5.6 Survivorship-Free Bar Provider Adapter (`src/toldyou_brain/data/providers.py`):**
  - Implement a paid EOD adapter (`TiingoBarProvider` or `NorgateBarProvider`) behind `BarProvider`
    including delisted symbols, emitting `QualityGrade.RESEARCH` / `VALIDATED` (cross-checked)
  - Required to pass `data_quality_validated` in `toldyou validate` and unlock `SAFE-05` (`mode = "live"`)
    in `ToldYou-Broker`

**Exit criteria:** a written validation report in `docs/experiments/` stating, with out-of-sample
evidence, whether a candidate profile meets ≥ 15% CAGR with ≤ 8% max drawdown — and if not, which
assumption failed.

---

## Phase 6 — HTTP Decision API for `ToldYou-Broker` 🟨

Expose `ToldYou-Brain` as a stateless, fail-closed HTTP/JSON service consumed by the companion
**`ToldYou-Broker`** Interactive Brokers execution repository. Full blueprint:
[docs/decision-api.md](docs/decision-api.md) and [ADR-0008](docs/adr/0008-brain-executor-http-api.md).

- ✅ **6.1 Contract Schema `v0.2` & Schema Export (`contracts/`):**
  - Added `reference_price` to `OrderIntent` (for opening gap-collar limits in `ToldYou-Broker`)
  - Added `StopSyncInstruction` (`target_stops`), `DecisionResponse` (carrying `next_equity_high_water_mark`,
    `breaker_active`, `rerisk_step`, `exposure_cap`, `data_quality_grade`), and `HealthResponse`
  - `toldyou schema export --out <dir>`: publishes deterministic JSON Schemas + `manifest.json` (`v0.2`)
- ✅ **6.2 FastAPI Service & Fail-Closed Guards (`live/server.py`, `toldyou serve`):**
  - Constant-time Bearer token auth (`TOLDYOU_BRAIN_API_KEY`, startup refusal if unset/weak)
  - `GET /v1/health`: active profile version/fingerprint, latest snapshot ID/grade, and `XNYS`
    session freshness status (including `13:00 ET` early-close sessions)
  - `POST /v1/ingest`: EOD data refresh, quality gate, and atomic snapshot creation
  - `POST /v1/decisions`: validates `AccountSnapshot`, rejects stale snapshots (`422`) or open-order /
    unknown-symbol / idempotency conflicts (`409`), enforces `85%` max single-session turnover guard,
    runs pure `engine.decide()`, persists audit bundle, and returns `DecisionResponse`
  - `GET /v1/decisions/{run_id}`: idempotent lookup for broker network retries
- ✅ **6.3 Cross-Repo Golden Contract Suite:**
  - Verified `v0.2` payloads and exported schemas validate identically across `ToldYou-Brain` and
    `ToldYou-Broker` (`tests/unit/test_decision_api.py`)
- ⬜ **6.4 Paper-vs-Backtest Parity Replay (`validation/parity.py`):**
  - Replay helper comparing 20-session `ToldYou-Broker` IB Paper execution logs against
    `run_backtest()` on the identical frozen snapshot (`<= 8 bps` median open slippage, `<= 0.50%`
    tracking error)

**Exit criteria:** 100% of API auth, stale-snapshot (`422`), open-order/unknown-ticker (`409`),
zero-trade stop-ratchet, turnover-guard, and idempotent-retry tests pass with `engine.decide()`
remaining 100% free of HTTP/clock imports; 20-session paper parity gate passes with `ToldYou-Broker`.

---

## Phase 7 — Open-Source Release ⬜

- ⬜ Guide: writing a new strategy config + implementation in 15 minutes
- ⬜ Bundled offline mini-snapshot + quickstart notebook
- ⬜ Issue templates, code of conduct, and first tagged release `v0.1.0`

---

## Non-goals (for this repository)

- **Broker socket / IBKR Gateway connectivity.** Lives in a separate executor repo consuming the
  Phase 6 HTTP Decision API.
- High-frequency or intraday tick strategies.
- Shorting, leverage, options, and futures under the `core70` mandate.
