# Roadmap

ToldYou-Brain is built bottom-up: risk primitives and an honest backtester come
**before** any strategy is allowed near a live account. Each phase has explicit exit
criteria; a phase is not done until they all pass.

```mermaid
flowchart LR
    P0["P0<br/>Foundation"] --> P1["P1<br/>Data"]
    P1 --> P2["P2<br/>Risk primitives"]
    P2 --> P3["P3<br/>Portfolio & risk engine"]
    P3 --> P4["P4<br/>Backtester"]
    P4 --> P5["P5<br/>Strategies & validation"]
    P5 --> P6["P6<br/>Live brain (paper)"]
    P6 --> P7["P7<br/>Open-source release"]
```

Status legend: ⬜ not started · 🟨 in progress · ✅ done

---

## Phase 0 — Foundation ✅

Make the repo something you can trust to grow.

- ✅ README and roadmap
- ✅ Foundation design docs: [architecture](docs/architecture.md), [data](docs/data.md),
  [backtesting](docs/backtesting.md), [reproducibility](docs/reproducibility.md)
- ✅ ADRs 0001–0007 (brain/executor split, file storage, data providers, own backtester,
  Decimal, versioned profiles, time and calendar)
- ✅ Strategy documentation workflow: spec + changelog per profile, enforced by tests
- ✅ `pyproject.toml` with `uv`, Python 3.12, `src/` layout, `uv.lock`
- ✅ Tooling: ruff (lint + format), mypy `--strict`, pytest, hypothesis, pre-commit
- ✅ CI (GitHub Actions): lint → format → type-check → test with coverage → profile validation
- ✅ Core domain types: `Symbol`, `Side`, `Bar`, Decimal money and tick helpers
- ✅ Profile schema (pydantic, strict), loader, fingerprint, `profiles/core70.toml`, `toldyou` CLI
- ✅ Architecture tests: layer imports, no wall clock in decision code, docs links resolve
- ✅ `CONTRIBUTING.md`, `SECURITY.md`, `AGENTS.md`, `CHANGELOG.md`, PR template
- ✅ License chosen (`Apache-2.0`)
- ⬜ First CI run green on GitHub (deferred while repo stays local)

**Exit criteria:** `uv run pytest`, `ruff check`, and `mypy` pass in CI on an empty skeleton;
loading `core70.toml` with an invalid value (e.g. cash floor 20%) fails with a clear error.
*(Met locally.)*

---

## Phase 1 — Data layer ⬜

Clean, point-in-time data with a local cache, so research never hammers a provider.

Design: [docs/data.md](docs/data.md).

- Provider interface (`BarProvider`, etc.) with quality grades; adapters: local CSV/Parquet,
  FRED (rates), one low-cost `research`-grade EOD vendor (Tiingo or EODHD); optional `prototype` yfinance
- Parquet store (`raw/` immutable → `curated/`), immutable hashed snapshots, DuckDB queries
- Quality gate that fails closed (gaps, duplicates, OHLC consistency, unexplained jumps)
- `available_at` on every record and an as-of `MarketView`
- Split and dividend adjustment, with raw prices retained
- Rules-based point-in-time universe (price, dollar volume), requiring delisted-symbol coverage
- Sector / factor classification for concentration caps
- Trading calendar (NYSE holidays, half days)
- Cash-yield series (e.g. T-bill rate) so the 30% cash sleeve earns a realistic return in backtests

**Exit criteria:** a 10-year daily history for a test universe loads from cache in seconds;
a known split (e.g. AAPL 2020 4:1) is adjusted correctly in a golden test.

---

## Phase 2 — Features & risk primitives ⬜

Small, pure, heavily tested functions. Most of the safety of the system lives here.

- Indicators: ATR(n), SMA/EMA, realised volatility, rolling drawdown
- Market regime filter (e.g. index vs. its 200-day MA)
- Position sizing: `size = risk_budget × equity / stop_distance`, rounded down to whole shares
- Stop calculators: ATR stop, breakeven stop, trailing stop (ATR- or MA-based)
- Concentration checks: per-name weight, per-sector weight, names-per-sector

**Exit criteria:** property-based tests prove that, for any valid input, a sized position never
risks more than the configured cap at its stop and never breaches the per-name weight cap.

---

## Phase 3 — Portfolio & risk engine ⬜

Turn signals plus current holdings into a target portfolio that obeys every rule.

- Portfolio constructor: rank candidates, apply equal-risk sizing, enforce 8–10 holdings,
  sector caps, and the 70% exposure ceiling
- Cash floor and rebalance band (trim above 75%; refill below 65% only on new signals)
- Per-position lifecycle state machine: `entered → scaled_out (stop at breakeven) → trailing → exited`
- Exit reasons as first-class data: `stop`, `thesis_invalidated`, `time_stop`, `take_profit_1`, `trail`, `breaker`
- Account circuit breaker: exposure cap drops to 35% at a 5% drawdown; staged reset rules
- Deterministic diff from current positions to target → order intents

**Exit criteria:** scenario tests for each rule (e.g. "breaker trips, then market recovers")
produce the exact expected intents; the engine is fully deterministic for a given input.

---

## Phase 4 — Backtester ⬜

An event-driven daily simulator that reuses the **same** portfolio and risk engine as live.
Design: [docs/backtesting.md](docs/backtesting.md).

- Decision at close or open; fills at the next bar per configurable policy
- Gap handling: stops gapped through fill at the open, not the stop price
- Commissions (IBKR tiered/fixed models), slippage, and borrow-free long-only constraints
- Cash sleeve accrues yield daily
- Reports: CAGR, max drawdown, Sharpe/Sortino, Calmar, turnover, exposure over time,
  win rate, average win/loss, payoff ratio, expectancy, exits by reason
- Reproducible runs: every report records data snapshot hash, profile, and code version

**Exit criteria:** golden backtests match hand-calculated results on small synthetic datasets;
a deliberately look-ahead strategy is detected and rejected.

---

## Phase 5 — Strategies & validation ⬜

Now, and only now, work on signals — and on proving whether the 70% win rate is real.

- `Strategy` interface: candidates + entry rationale + thesis-invalidation condition
- Reference strategies (deliberately simple, for testing the framework): trend/momentum,
  quality + momentum, mean reversion in uptrends
- Walk-forward and out-of-sample evaluation; parameter-sensitivity heatmaps
- Alpha/beta attribution against SPY and sector ETFs
- Win rate and payoff ratio split by regime (bull / sideways / bear)
- Monte Carlo trade resampling to estimate drawdown distributions and risk of ruin
- Stress windows: 2008, 2018 Q4, 2020 Feb–Mar, 2022

**Exit criteria:** a written validation report for `core70` stating, with evidence, whether
it meets ≥ 15% CAGR with ≤ 8% max drawdown out-of-sample — and if not, which assumption failed.

---

## Phase 6 — Live brain (paper trading) ⬜

Run the brain on a schedule and hand intents to a separate executor.

- `toldyou run --profile core70` produces a target portfolio and intents for the session
- Versioned intent contract (JSON Schema published from pydantic models)
- Transport adapters: file drop and Redis Streams first; others later
- Consumes executor snapshots (positions, open orders, fills, cash) as the source of truth
- Reconciliation: refuse to emit intents if the snapshot disagrees with expected state
- Structured logs and a per-run audit record explaining every decision
- Minimum 3 months of paper trading with daily comparison to the backtest

**Exit criteria:** paper results stay within the backtest's expected tracking band; zero
duplicated or stale intents executed; every trade traceable to a run and a reason.

---

## Phase 7 — Open-source release ⬜

- Documentation site or `docs/` guide: concepts, writing a strategy, writing a provider
- Example notebooks and a quick-start using bundled sample data
- Semantic versioning; first tagged release `v0.1.0`
- Issue/PR templates, code of conduct

---

## Non-goals (for now)

- **Broker connectivity.** Lives in a separate executor repo (e.g. ToldYou-Executor).
- High-frequency or intraday tick strategies.
- Shorting, leverage, options, and futures. The `core70` mandate is long-only, unlevered.
- A web UI. The CLI and reports come first.

## Future ideas

- Options overlays on the cash sleeve (covered calls, protective puts)
- Multi-profile allocation (run several profiles with a shared risk budget)
- Fundamental data providers for thesis-invalidation rules (earnings, revenue growth)
