# ToldYou-Brain

> A risk-first, research-to-live quant trading brain for US equities, written in Python.

ToldYou-Brain decides **what to own, how much, and when to get out**. It does **not**
talk to a broker. It produces versioned, auditable **order intents** that a separate
execution service (for example, an Interactive Brokers gateway client) consumes,
validates, and routes.

> [!WARNING]
> **Pre-alpha.** Nothing here is ready for real money. This project is for education and
> research, is not investment advice, and comes with no warranty. Trading involves the
> risk of losing money. You are fully responsible for anything you run against a live account.

---

## Why another trading repo?

Most open-source trading projects optimise for *finding signals*. ToldYou-Brain starts
from the opposite end: **survive first, then compound.** The default profile is built
around a small number of non-negotiable constraints:

- A permanent **cash floor** (30% by default) held in yield-bearing cash equivalents.
- **Equal-risk position sizing**: every position risks the same slice of equity at its stop.
- **Account-level circuit breakers**, because single-stock stops fail exactly when every
  stock falls together.
- **Honest backtests**: no look-ahead, no survivorship bias, gaps fill at the open, not at your stop.

Signal generation is a pluggable component. Risk management is not.

---

## The default profile: `core70`

`core70` encodes a concrete set of goals so that every module has a target to be tested against:

| Goal | Value |
| --- | --- |
| Portfolio return target | ≥ 15% annualised |
| Cash floor | 30% at all times (stock exposure ≤ 70%) |
| Max drawdown target | 6–8% |
| Assumed stock-picking win rate | 70% (a hypothesis to *verify*, not a given) |

### The arithmetic it implies

With 30% in cash earning roughly 3.5%, the stock sleeve must carry the target:

$$0.70 \times R_{\text{stocks}} + 0.30 \times 3.5\% \ge 15\% \implies R_{\text{stocks}} \ge 19.93\%$$

If cash earns nothing, the stock sleeve needs 21.4%. That is a demanding number for a
long-only book with a low-drawdown mandate, which is why the system is designed around
**sizing and exits**, not prediction accuracy alone.

There is also a structural tension: **win rate and stop width are negatively correlated.**
Tight stops (e.g. −5%) get triggered by ordinary noise and erode a 70% win rate; no stops
at all preserve the win rate until one gap-down erases a year of gains. `core70` resolves
this with volatility-based stops and volatility-based sizing.

### Rules

| Module | Default | Purpose |
| --- | --- | --- |
| Asset split | ≤ 70% stocks, ≥ 30% cash equivalents | Permanent buffer; cash is never idle |
| Rebalance band | Trim back to 70% when stocks exceed 75%; refill below 65% **only** on fresh signals and only if no breaker is active | Bank gains without averaging down blindly |
| Number of holdings | 8–10 | Avoid single-name blow-ups without diluting alpha into an index |
| Per-position risk | 0.6% of equity (hard cap 0.8%) lost if the stop is hit | Every position threatens the account equally |
| Position size | `risk_budget / stop_distance`, typically 5–10% of equity | A −12% stop ⇒ 5%; a −6% stop ⇒ 10% |
| Sector / factor cap | ≤ 25% of equity, at most 3 names per cluster | Ten stocks shouldn't be one bet |
| Initial stop | 2.0–2.5 × ATR(20), typically −8% to −12% | Stops sit outside the noise |
| Thesis stop | Exit when the reason for entry is invalidated | Don't wait for price to confirm a broken thesis |
| Time stop | Exit flat positions after 2–3 months | Keep capital turning over (target ≥ 2.5 turns/year) |
| Take profit, stage 1 | Sell 50% at +1.5R (≈ +12–15%), move the stop to breakeven | Lock in gains, remove downside on the remainder |
| Take profit, stage 2 | Trail the rest: 2 × ATR from the high, or a close below the 20-day MA | Capture the right tail |
| Circuit breaker | At 5% drawdown from the equity high, cap stock exposure at 35% | Defend against correlation going to 1 |
| Breaker reset | Drawdown recovers to < 3%, or the market regime filter turns positive; re-risk in stages | Avoid whipsawing back in |

Expected value per trade at these settings, if the assumptions hold:

$$E = 0.70 \times 15\% - 0.30 \times 8\% = +8.1\% \text{ per position, per round trip}$$

Every number above is a **config default**, not a constant. They live in a validated
profile file and the backtester exists to falsify them.

---

## Architecture

The brain is a pipeline of pure, testable stages. Only the edges touch the outside world.

```mermaid
flowchart LR
    D["Data layer<br/>bars, corporate actions,<br/>point-in-time universe"] --> F["Features<br/>ATR, MAs, regime"]
    F --> S["Signals<br/>pluggable strategies"]
    S --> P["Portfolio construction<br/>equal-risk sizing,<br/>sector caps, cash floor"]
    P --> R["Risk engine<br/>stops, take-profit,<br/>circuit breakers"]
    R --> I["Order intents<br/>versioned contract"]
    I -.-> X["Executor<br/>(separate repo)"]
    X -.->|"positions + fills snapshot"| R
```

**The executor is out of scope for this repo.** It is expected to enforce its own hard
pre-trade checks (max order size, price bands, daily loss limit, kill switch) independently
of the brain. Defence in depth: neither side trusts the other blindly.

### Output contract

The brain emits a target portfolio plus the order intents needed to reach it. Intents are
idempotent and expire after the next NYSE (`XNYS`) trading session, so a stale or replayed
message can never be executed twice.

```json
{
  "schema_version": "0.1",
  "intent_id": "live-core70-wise-2026-11-27-AAPL-001",
  "run_id": "live-core70-wise-2026-11-27",
  "session": "2026-11-27",
  "created_at": "2026-11-27T21:30:00Z",
  "valid_until": "2026-11-30T21:05:00Z",
  "symbol": "AAPL",
  "side": "BUY",
  "quantity": 38,
  "order_type": "MARKET",
  "protective_stop": "212.80",
  "reason": "entry",
  "rationale": "uptrend close 229.87 > SMA20 225.10 > SMA50 221.40, mom=11.20%",
  "risk_at_stop_pct_equity": "0.0060",
  "strategy": "core70-wise/trend-momentum"
}
```

Prices and quantities are decimal strings, never floats.

---

## Tested strategies & empirical P&L (2021–2026)

Six versioned strategy profiles ship in [`profiles/`](profiles/), spanning **four pluggable signal
methodologies** and **two exit policies**, all sharing the non-negotiable 30% T-bill floor and 5%
drawdown circuit breaker:

| Profile | Signal Strategy | Exit Policy | Universe | Spec |
| --- | --- | --- | --- | --- |
| [`core70`](profiles/core70.toml) (`0.3.0`) | `trend-momentum` (`SMA20 > SMA50` + 60d mom) | `staged` (2-tranche swing) | 24 leaders (10 sectors) | [spec](docs/strategy/core70/spec.md) |
| [`core70-wise`](profiles/core70-wise.toml) (`0.2.0`) | `trend-momentum` (`SMA20 > SMA50` + 60d mom) | `cushion-runner` (3-tranche + bear cap) | 24 leaders (10 sectors) | [spec](docs/strategy/core70-wise/spec.md) |
| [`core70-pullback`](profiles/core70-pullback.toml) (`0.1.0`) | `pullback-uptrend` (`RSI14` dip & bounce > `SMA100`) | `staged` (2-tranche swing) | 24 leaders (10 sectors) | [spec](docs/strategy/core70-pullback/spec.md) |
| [`core70-rs`](profiles/core70-rs.toml) (`0.1.0`) | `relative-strength` (vol-adjusted excess vs `SPY`) | `staged` (2-tranche swing) | 24 leaders (10 sectors) | [spec](docs/strategy/core70-rs/spec.md) |
| [`value8-pe`](profiles/value8-pe.toml) (`0.1.0`) | `lowest-pe-sector` (#1 lowest SEC filing-date P/E per sector) | `cushion-runner` (3-tranche + bear cap) | 32 peers (8 sectors × 4) | [spec](docs/strategy/value8-pe/spec.md) |
| [`value8-pe-trend`](profiles/value8-pe-trend.toml) (`0.1.0`) | `lowest-pe-sector` (#1 lowest P/E **above `SMA100`**) | `cushion-runner` (3-tranche + bear cap) | 32 peers (8 sectors × 4) | [spec](docs/strategy/value8-pe-trend/spec.md) |

### Multi-regime P&L summary (\$100,000 starting capital, net of IBKR fees & 5 bps slippage)

> [!NOTE]
> Results below come from frozen local snapshot `us-value8-pe-2020-2026` (`snap-30d5e1f9bd1b01bf`:
> Yahoo Finance unadjusted OHLCV + splits/dividends, FRED `DTB3` 3-month T-bill rates, and
> point-in-time SEC EDGAR `10-Q`/`10-K` diluted EPS keyed strictly by `filed` date). Because Yahoo
> Finance lacks delisted-company survivorship coverage, the snapshot is graded `prototype` and all
> profiles remain in `research` status pending a survivorship-free bar vendor.

| Window | `SPY` Return | `core70` (`0.3.0`) | `core70-wise` (`0.2.0`) | `value8-pe` (`0.1.0`) | `value8-pe-trend` (`0.1.0`) |
| --- | --- | --- | --- | --- | --- |
| **Full 5-Year** (`2021-11-22 → 2026-11-30`, 1,260d) | +67.59% | +4.63% CAGR / **6.66% DD** (\$125.4k) | **+10.05% CAGR** / 7.10% DD (\$161.4k) | +5.30% CAGR / 7.11% DD (\$129.5k) | +4.46% CAGR / 6.96% DD (\$124.4k) |
| **2022 Bear Market** (`2022-01-03 → 2022-12-30`, 251d) | -18.65% | **+1.84% CAGR / 6.44% DD** | -6.48% CAGR / 6.74% DD | -3.28% CAGR / 6.77% DD | -4.56% CAGR / 7.16% DD |
| **2023–2024 Bull Market** (`2023-01-03 → 2024-12-31`, 502d) | +58.24% | +11.73% CAGR / 6.87% DD | **+19.93% CAGR** / 6.19% DD | +6.06% CAGR / 8.04% DD | +10.31% CAGR / **5.87% DD** |
| **Recent 1-Year** (`2025-11-28 → 2026-11-30`, 252d) | +8.40% | +0.30% CAGR / 5.15% DD | +7.07% CAGR / **4.10% DD** | **+12.69% CAGR** / 4.54% DD | +4.52% CAGR / 6.20% DD |

Key empirical takeaways (full reports in [`docs/experiments/`](docs/experiments/README.md)):
- **Falsifying the 70% win-rate hypothesis:** Real parent round-trip win rates sit at **37%–45%**,
  not 70%. Profitability comes from **positive payoff asymmetry** (`+1.5R` / `+3.0R` partial banking
  plus long-term `SMA120` + PnL-cushion bull runners in `core70-wise`, which rode `NVDA +110%`,
  `META +91%`, and `CAT +86%`) combined with strict loss containment.
- **Bear-market survival:** During 2022 (`SPY -18.65%`, peak-to-trough `-24.5%`), every profile
  kept max drawdown between **6.44% and 7.16%**. The original `core70` (2-tranche `staged` exits)
  actually finished the year **positive (+1.84%)**, ahead of `core70-wise` (`-6.48%`) and
  `value8-pe` (`-3.28%`): its quicker profit-taking suits choppy bear markets, while
  `core70-wise`'s wide-room runners pay off in sustained bull trends.
- **Value vs. Momentum complementarity:** Pure lowest-P/E (`value8-pe`) beat `core70-wise` in both
  the 2022 rate-hike bear market (`-3.28%` vs `-6.48%`) and the 2025–2026 value-rotation year
  (`+12.69%` vs `+7.07%`), while lagging in the 2023–2024 AI bull market (`+6.06%` vs `+19.93%`) due
  to classic value traps (`VZ`, `PFE`, `GM`). Adding `SMA100` (`value8-pe-trend`) nearly doubled
  bull-market value CAGR to `+10.31%` (`5.87%` DD).

---

## Layout

```
toldyou-brain/
├── src/toldyou_brain/
│   ├── core/          # domain types (Bar, CorporateAction, FundamentalPoint), Decimal money
│   ├── config/        # strict polymorphic TOML profile schema, loader, SHA-256 fingerprint
│   ├── contracts/     # OrderIntent, AccountSnapshot, ParentTrade, and backtest schemas
│   ├── data/          # providers (yfinance, FRED, SEC EDGAR, CSV, synthetic), snapshots, MarketView
│   ├── features/      # ATR, SMA, Wilder RSI, realised volatility, momentum, regime filter
│   ├── signals/       # trend-momentum, pullback-uptrend, relative-strength, lowest-pe-sector
│   ├── portfolio/     # equal-risk sizing, sector caps, cash-floor selection
│   ├── risk/          # stops, staged & cushion-runner take-profit lifecycles, circuit breakers
│   ├── engine/        # decide(): the single pure decision path shared by backtest and live
│   ├── backtest/      # event-driven daily simulator (raw fills, ex-date splits & dividends)
│   ├── analytics/     # parent-trade R-multiples, Sortino/Calmar, SPY alpha/beta, reports
│   ├── validation/    # 70/30 IS/OOS split, walk-forward folds, ±20% sensitivity, Monte Carlo
│   ├── live/          # single-session runner, fail-closed reconciliation, intent output
│   └── cli.py         # `toldyou` command-line entry point
├── profiles/          # executable TOML strategy profiles (core70, core70-wise, value8-pe, ...)
├── tests/             # unit, property, architecture, and docs-fingerprint lockstep tests
└── docs/              # architecture, data, backtesting, experiments, strategy specs, ADRs
```

## Key decisions

| Question | Answer | Details |
| --- | --- | --- |
| How do Brain and Executor talk? | Separate repos (`ToldYou-Brain` + `ToldYou-Broker`); HTTP Decision API `v0.2` | [decision-api.md](docs/decision-api.md), [ADR-0001](docs/adr/0001-brain-executor-split.md), [ADR-0008](docs/adr/0008-brain-executor-http-api.md) |
| Do we need a database? | No server. Parquet + DuckDB/polars, immutable SHA-256 snapshots & aliases | [data.md](docs/data.md#1-do-we-need-a-database), [ADR-0002](docs/adr/0002-file-based-storage.md) |
| Where does data come from? | Tiered providers (`yfinance`, `FRED`, `SEC EDGAR` XBRL); survivorship-free vendor before live | [data.md](docs/data.md#4-where-to-fetch-data), [ADR-0003](docs/adr/0003-data-providers.md) |
| How do we backtest? | Own daily event loop sharing the live `decide()`; raw fills + point-in-time adjustments | [backtesting.md](docs/backtesting.md), [ADR-0004](docs/adr/0004-own-event-driven-backtester.md) |
| How does it run consistently? | Locked env, deterministic engine, run manifests, fail-closed daily pipeline | [reproducibility.md](docs/reproducibility.md) |
| How do strategy changes stay documented? | Versioned profiles; CI checks spec and changelog fingerprints | [strategy/README.md](docs/strategy/README.md), [ADR-0006](docs/adr/0006-versioned-strategy-profiles.md) |

All documentation is indexed in [docs/README.md](docs/README.md).

## Tech stack

- **Python 3.12+**, managed with [`uv`](https://github.com/astral-sh/uv)
- **pydantic** for strict profiles and contracts; **Decimal** for all money, prices, and ratios
- **polars**, **DuckDB**, **pyarrow/Parquet** for columnar storage; **exchange_calendars** (`XNYS`)
- **pytest** + **hypothesis** for tests; **ruff** for lint/format; **mypy** (`--strict`) for types

## Validation philosophy

A backtest is a hypothesis test, not a sales pitch. The framework refuses or flags:

- **Look-ahead bias**: `MarketView` enforces `session <= as_of` for prices/dividends/splits and
  `available_at <= as_of` for SEC `10-Q`/`10-K` filings; asking for the future raises `LookAheadError`.
- **Survivorship bias**: data snapshots carry a quality grade (`prototype` / `research` /
  `validated`), and `toldyou validate` blocks live promotion on `prototype` data.
- **Fantasy fills**: stops gapped through fill at the next session's raw open, with slippage and
  per-share commissions.
- **Overfitting**: `toldyou validate` runs a 70/30 in-sample/out-of-sample split, 4-fold
  walk-forward, 10-run ±20% single-parameter perturbation sweep, and 5,000-path seeded Monte Carlo.

## Getting started

```bash
uv sync

# 1. Ingest 5-year unadjusted bars, corporate actions, T-bill rates, and SEC EDGAR EPS filings:
uv run toldyou data ingest \
  --profile profiles/core70-wise.toml profiles/value8-pe.toml profiles/value8-pe-trend.toml \
  --provider yfinance --sessions 1260 --alias us-value8-pe-2020-2026
uv run toldyou data list

# 2. Run a single backtest or compare multiple strategies across any bull/bear window:
uv run toldyou backtest --profile profiles/core70-wise.toml --snapshot us-value8-pe-2020-2026
uv run toldyou compare profiles/core70-wise.toml profiles/value8-pe.toml profiles/value8-pe-trend.toml \
  --snapshot us-value8-pe-2020-2026 --sessions 1260
uv run toldyou compare profiles/core70-wise.toml profiles/value8-pe.toml \
  --snapshot us-value8-pe-2020-2026 --start 2022-01-03 --end 2022-12-30

# 3. Run full statistical validation (IS/OOS + walk-forward + ±20% sensitivity + Monte Carlo):
uv run toldyou validate --profile profiles/core70-wise.toml \
  --snapshot us-value8-pe-2020-2026 --sessions 1260 --mc-paths 5000

# 4. Emit next-NYSE-session OrderIntent JSON (consumed by an external executor):
uv run toldyou decide --profile profiles/core70-wise.toml --snapshot us-value8-pe-2020-2026

# 5. Run all quality gates (ruff, mypy --strict, architecture, docs lockstep, 90%+ coverage):
uv run pytest
```

## How to test your own candidates or strategy

### Option A — New candidate pool, sizing, or built-in signal (zero Python code)

1. Copy any profile in [`profiles/`](profiles/) (for example `cp profiles/core70-wise.toml profiles/my-idea.toml`).
2. Edit `[universe.leaders]` (`TICKER = "sector"`), `[holdings]`, `[sizing]`, `[stops]`,
   `[take_profit]` (`"staged"` or `"cushion-runner"`), and choose `[signal].strategy` from
   `"trend-momentum"`, `"pullback-uptrend"`, `"relative-strength"`, or `"lowest-pe-sector"`.
3. Validate the schema, ingest any missing tickers/fundamentals, and compare against baselines:
   ```bash
   uv run toldyou profile validate profiles/my-idea.toml
   uv run toldyou data ingest --profile profiles/core70-wise.toml profiles/my-idea.toml --sessions 1260 --alias my-bench
   uv run toldyou compare profiles/core70-wise.toml profiles/my-idea.toml --snapshot my-bench --sessions 1260
   uv run toldyou validate --profile profiles/my-idea.toml --snapshot my-bench --sessions 1260
   ```
   *(If you commit a profile under `profiles/`, add matching `docs/strategy/<name>/{spec.md,changelog.md}`
   using the hash printed by `uv run toldyou profile fingerprint profiles/my-idea.toml`; see
   [docs/strategy/README.md](docs/strategy/README.md).)*

### Option B — Brand-new signal methodology (~30 lines of Python)

Because risk, sizing, corporate-action accounting, and validation sit in separate downstream layers,
a new strategy only needs:

1. **Typed config schema (`src/toldyou_brain/config/profile.py`):** Subclass `_Section` with a
   unique `strategy: Literal["my-signal"] = "my-signal"`, `requires_fundamentals`, and
   `required_bars`, then add it to the `SignalConfig` discriminated union.
2. **Pure signal evaluator (`src/toldyou_brain/signals/__init__.py`):** Implement a pure function
   reading strictly from `view: MarketView` (`view.bars(...)`, `view.pe_ratio(...)`,
   `view.ttm_eps(...)`) and returning `dict[Symbol, SignalAssessment]` (`entry_eligible`, `score`,
   `thesis_invalidated`, `rationale`).
3. **Sensitivity hook (`src/toldyou_brain/validation/__init__.py`):** Add one `elif isinstance(...)`
   branch in `_perturbed_profiles` so `toldyou validate` automatically sweeps ±20% around your
   signal's key parameter.

Everything else—NYSE calendar checks, point-in-time split/dividend/SEC-filing guards, equal-risk
sizing, `cushion-runner` profit protection, circuit breakers, and Monte Carlo validation—works
automatically.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Non-negotiables for every PR: tests for new behaviour,
no floats for money, docs updated with the code, and no change to risk defaults without a
backtest report attached. AI coding agents should read [AGENTS.md](AGENTS.md).

## License

Apache-2.0. See [LICENSE](LICENSE).

## Disclaimer

This software is provided for educational and research purposes only. It does not
constitute financial, investment, or trading advice. Past or simulated performance
does not guarantee future results. Use at your own risk.
