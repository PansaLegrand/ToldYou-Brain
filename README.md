# ToldYou-Brain

> **A calm, rule-based US stock investing brain for mid-to-long-term wealth building—designed for working people and smaller accounts who want bull-market growth without crash wipeouts or daily screen-watching.**

> [!WARNING]
> **Research / Pre-alpha software.** Nothing here is investment advice or ready for blind live money. Trading stocks involves real risk of loss; you are 100% responsible for anything you run.

---

## What is ToldYou-Brain?

Most individual investors have a full-time job and a modest portfolio (say **\$10,000 to \$500,000**). Yet almost every choice available to them has a catch:

- **Pure index buy-and-hold (`SPY` / `QQQ`)** works over decades, but forces you to stomach **-25% to -35% bear-market drops** right when layoffs and recessions hit.
- **Active stock picking by gut feel** usually ends in **human-emotion mistakes**: chasing hot stocks late (FOMO), selling great bull-market winners way too early at +10%, or freezing as one bad stock drops -40%.
- **Most open-source trading bots** chase 1-minute day trading, crypto, or curve-fitted "200% a year" backtests that blow up in real life.

**`ToldYou-Brain` takes the opposite approach: survive first, then compound.**

It is an open-source Python "decision brain" for **mid-to-long-term US stock strategies** (holding positions for **weeks to many months**). Once a day—after the US market closes—it looks at the market and your current holdings, applies strict written rules, and tells you **exactly which stocks to buy, how many shares, where to place your protective stop-loss, and when to lock in profits or step aside.**

### Why this fits working people & smaller funds

- **5 minutes a day, zero screen-watching at work:** Decisions happen **once per day after the 4:00 PM ET close** for the next morning's open. You never watch intraday charts during meetings or lose sleep over 2:00 AM headlines.
- **Built for small-to-mid capital (\$10k–\$500k):** Holds a focused **8–10 liquid blue-chip companies** in plain whole shares—concentrated enough to beat an index when right, diversified across sectors so one company can't sink you, with low trading frequency and pennies in broker commissions.
- **Replaces emotional guesswork with calm rules:** No panic selling at bottoms, no "should I take profits now?" anxiety, and no moving stop-losses lower out of hope. Every entry, partial profit lock, and exit is pre-defined and repeatable.
- **Permanent 30% T-bill cash cushion:** Never goes 100% all-in and **never borrows on margin**. At least **30%** of the account always sits in Treasury bills / money-market cash earning ~3.5%–5% interest while cushioning market drops.
- **Tiny, equal risk on every bet (~0.6% of account):** Position size automatically scales to each stock's volatility so that if a new trade hits its stop-loss, your whole account loses roughly **0.6%** (\$600 on a \$100k portfolio)—never a catastrophic -10% hit.
- **Automatic bear-market & crash brakes:** If the S&P 500 enters a downtrend (`SPY` below its 200-day average) or your account dips **5%** from its high-water mark, the system automatically cuts stock exposure down to **20%–35%** until conditions heal.
- **Lets bull-market winners run without giving everything back:** Our `core70-wise` sell strategy banks small early slices (moving your stop to breakeven so a winner can't turn into a loser), then gives +40%+ winners wide breathing room to compound for months while locking in at least **45% of peak profit**.
- **An honest lab for your own ideas:** Want to test your own list of 20 stocks, or a value strategy like *"buy the lowest P/E stock in 8 sectors"*? Change a simple text config file and test it across bull and bear markets with zero look-ahead cheating.

---

## What ToldYou-Brain is NOT

- **Not a day-trading or scalping bot:** No 1-minute candles, high-frequency ticks, options, futures, crypto, short-selling, or margin leverage.
- **Not a black-box AI crystal ball:** Real stock-picking only wins **~38%–45%** of the time. This project makes money through **payoff math and risk control** (cutting losers small, riding winners long), not magical predictions.
- **Not a brokerage app that holds your password:** By security design, `ToldYou-Brain` **never** connects to your broker or holds trading credentials. It outputs clean, human-readable order instructions that you can review manually or feed into its sister execution repo, **`ToldYou-Broker`** (for Interactive Brokers).

---

## What we tested & what actually worked (4 real experiments)

We don't hide failed ideas. Every test below starts with **\$100,000**, deducts realistic Interactive Brokers commissions and slippage, and uses frozen market data (`2021–2026`). Full reports live in [`docs/experiments/`](docs/experiments/README.md).

> [!NOTE]
> **Honesty disclaimer on data:** Price history in these experiments comes from Yahoo Finance (`yfinance`) paired with official Federal Reserve (`FRED`) T-bill yields and official SEC EDGAR `10-Q`/`10-K` earnings filing dates. Because free Yahoo data only covers surviving companies (not companies that went bankrupt years ago), our system automatically labels these runs **`prototype` grade** until a paid survivorship-free data feed is plugged in before real-money trading.

### Summary at a glance: Annual Return & Worst Drop

| Market Period | S&P 500 (`SPY`) | `core70-wise` *(Trend + Long-Term Runner)* | `core70` *(Trend + Quick Profit)* | `value8-pe` *(Cheapest P/E in 8 Sectors)* | `value8-pe-trend` *(Cheapest P/E + Uptrend)* |
| --- | --- | --- | --- | --- | --- |
| **Full 5 Years** (`Nov 2021 – Nov 2026`, Crash + Bull + Chop) | +67.6% total | **+10.05% / yr**<br/>Worst drop: **7.10%**<br/>*(\$100k → \$161.4k)* | +4.63% / yr<br/>Worst drop: **6.66%**<br/>*(\$100k → \$125.4k)* | +5.30% / yr<br/>Worst drop: **7.11%**<br/>*(\$100k → \$129.5k)* | +4.46% / yr<br/>Worst drop: **6.96%**<br/>*(\$100k → \$124.4k)* |
| **2022 Bear Crash** (`Jan – Dec 2022`) | **-18.65%**<br/>*(-24.5% peak-to-trough)* | -6.48% / yr<br/>Worst drop: **6.74%** | **+1.84% / yr**<br/>Worst drop: **6.44%** | -3.28% / yr<br/>Worst drop: **6.77%** | -4.56% / yr<br/>Worst drop: **7.16%** |
| **2023–2024 Bull Market** (`2 Full Years`) | +58.2% total | **+19.93% / yr**<br/>Worst drop: **6.19%** | +11.73% / yr<br/>Worst drop: **6.87%** | +6.06% / yr<br/>Worst drop: **8.04%** | +10.31% / yr<br/>Worst drop: **5.87%** |
| **Recent 1 Year** (`Nov 2025 – Nov 2026`, Sideways/Rotation) | +8.40% / yr | +7.07% / yr<br/>Worst drop: **4.10%** | +0.30% / yr<br/>Worst drop: **5.15%** | **+12.69% / yr**<br/>Worst drop: **4.54%** | +4.52% / yr<br/>Worst drop: **6.20%** |

### What each of our 4 experiments taught us

1. **[Test 1 — Comparing 3 Entry Ideas on 24 Industry Leaders](docs/experiments/2026-12-01-signal-comparison.md):**
   We tested **Trend-Following (`core70`)**, **Buying RSI Dips (`core70-pullback`)**, and **Relative Strength (`core70-rs`)** over a 1-year window (`2025–2026`). Simple Trend-Following won at **+9.07% annual return** with just a **3.99% worst drop** (beating `SPY`'s +8.31% with a fraction of the volatility). Buying dips (+3.55%) and Relative Strength (-0.66%) lagged—yet even when a signal lost money, the risk engine kept worst drop under **6.83%**.
2. **[Test 2 — Busting the "70% Win Rate" Myth](docs/experiments/2026-12-01-core70-validation.md):**
   We originally wondered if we needed a 70% stock-picking win rate. Running 4-quarter walk-forward tests, **5,000 Monte Carlo simulations**, and **10 parameter stress-tests (±20% tweaks)** proved our true win rate is **~42%**, *not* 70%—and **10 out of 10 parameter tweaks still made money** because tiny losses (~0.6% of equity) paired with larger winners don't require high prediction accuracy.
3. **[Test 3 — Letting Bull-Market Winners Run + Surviving 2022 (`core70-wise`)](docs/experiments/2026-12-01-wise-sell-strategy.md):**
   Selling half too early capped bull-market upside. Upgrading to our **3-tranche "Wise Runner" exit + 20% bear-market cap** (`core70-wise`) lifted **2023–2024 bull-market return to +19.93% per year** (6.19% worst drop)—holding `NVDA` (+110%), `META` (+91%), and `CAT` (+86%) for months—while capping the brutal **2022 bear crash** to a **6.74% worst drop** and compounding **\$100k → \$161.4k (+10.05%/yr)** across the full 5-year cycle.
4. **[Test 4 — Value Strategy: Lowest P/E Stock in 8 Sectors (`value8-pe`)](docs/experiments/2026-12-01-lowest-pe-8-sectors.md):**
   Using point-in-time SEC `10-Q`/`10-K` filing dates (zero hindsight bias), we picked the single cheapest positive-P/E blue-chip in each of 8 sectors. **Result:** Value **beat** trend-following in the **2022 crash (-3.28% vs. -6.48%)** and crushed the **2025–2026 rotation year (+12.69%/yr vs. `SPY` +8.40%)**, but lagged in the **2023–2024 AI boom (+6.06%/yr)** because "cheap" stocks included classic **value traps** (`VZ`, `PFE`, `GM`) while skipping `NVDA`. Adding a 100-day uptrend filter (`value8-pe-trend`) nearly **doubled** bull-market return to **+10.31%/yr** (5.87% worst drop).

---

## How to use it (in 5 minutes)

Requires **Python 3.12+** and [`uv`](https://github.com/astral-sh/uv):

```bash
# 1. Install everything in an isolated environment:
uv sync

# 2. Download 5 years of US stock prices, splits/dividends, T-bill rates, & SEC earnings filings:
uv run toldyou data ingest \
  --profile profiles/core70-wise.toml profiles/value8-pe.toml profiles/value8-pe-trend.toml \
  --provider yfinance --sessions 1260 --alias us-value8-pe-2020-2026

# 3. Backtest one strategy or compare several side-by-side on any bull or bear window:
uv run toldyou backtest --profile profiles/core70-wise.toml --snapshot us-value8-pe-2020-2026
uv run toldyou compare profiles/core70-wise.toml profiles/value8-pe.toml \
  --snapshot us-value8-pe-2020-2026 --sessions 1260

# 4. Run full anti-overfitting validation (walk-forward + ±20% parameter sweep + Monte Carlo):
uv run toldyou validate --profile profiles/core70-wise.toml \
  --snapshot us-value8-pe-2020-2026 --sessions 1260 --mc-paths 5000

# 5. Generate tomorrow morning's exact buy / sell / stop-loss order plan as JSON:
uv run toldyou decide --profile profiles/core70-wise.toml --snapshot us-value8-pe-2020-2026
```

Want to test **your own favorite stocks or rules** without touching Python? Copy `profiles/core70-wise.toml` to `profiles/my-plan.toml`, edit the stock list or stop/profit numbers, and run `toldyou compare`! (See [Testing your own strategy](#how-to-test-your-own-candidates-or-strategy) below.)

---

## Where this project is going next

`ToldYou-Brain` (Phases 0–5) is complete as a standalone research and daily decision engine. Here is the roadmap to safe, hands-free execution (see [ROADMAP.md](ROADMAP.md) and [docs/decision-api.md](docs/decision-api.md)):

1. **HTTP Decision Service (`Phase 6` — next up):** Add `toldyou serve` so `ToldYou-Brain` runs locally on your Mac (`127.0.0.1:8787`) and answers post-close decision requests over a clean JSON API.
2. **Automated Interactive Brokers Execution via `ToldYou-Broker` (companion repo):** Our sister open-source repo connects to **IB Gateway** on your Mac, pulls `ToldYou-Brain`'s daily plan, runs **12 independent safety checks** (cash floor, daily loss kill-switch, paper/live triple lock), routes morning opening orders, and keeps **live Good-Til-Cancelled (`GTC`) stop-loss orders resting on IB's servers**—so your portfolio stays protected overnight even if your laptop is turned off.
3. **1-Month Unattended Paper-Trading Proof (`20 NYSE sessions`):** Run `ToldYou-Brain` + `ToldYou-Broker` on an IB Paper account for 20 straight trading days and prove real paper fills match backtest assumptions within basis points.
4. **Survivorship-Free Data & Small-Fund Live Pilot (`Phase 7`):** Plug in an institutional historical data vendor (including delisted stocks) before risking real dollars.

---

# Technical Reference

Everything below covers the quantitative rules, software architecture, JSON wire contracts, and extension points for contributors and engineers.

## Shipped strategy profiles

Six versioned profiles live in [`profiles/`](profiles/), combining **four pluggable signal engines** and **two exit policies** on top of the shared 30% cash floor and 5% drawdown circuit breaker:

| Profile | Signal Strategy | Exit Policy | Universe | Spec |
| --- | --- | --- | --- | --- |
| [`core70`](profiles/core70.toml) (`0.3.0`) | `trend-momentum` (`SMA20 > SMA50` + 60d mom) | `staged` (2-tranche swing) | 24 leaders (10 sectors) | [spec](docs/strategy/core70/spec.md) |
| [`core70-wise`](profiles/core70-wise.toml) (`0.2.0`) | `trend-momentum` (`SMA20 > SMA50` + 60d mom) | `cushion-runner` (3-tranche + bear cap) | 24 leaders (10 sectors) | [spec](docs/strategy/core70-wise/spec.md) |
| [`core70-pullback`](profiles/core70-pullback.toml) (`0.1.0`) | `pullback-uptrend` (`RSI14` dip & bounce > `SMA100`) | `staged` (2-tranche swing) | 24 leaders (10 sectors) | [spec](docs/strategy/core70-pullback/spec.md) |
| [`core70-rs`](profiles/core70-rs.toml) (`0.1.0`) | `relative-strength` (vol-adjusted excess vs `SPY`) | `staged` (2-tranche swing) | 24 leaders (10 sectors) | [spec](docs/strategy/core70-rs/spec.md) |
| [`value8-pe`](profiles/value8-pe.toml) (`0.1.0`) | `lowest-pe-sector` (#1 lowest SEC filing-date P/E per sector) | `cushion-runner` (3-tranche + bear cap) | 32 peers (8 sectors × 4) | [spec](docs/strategy/value8-pe/spec.md) |
| [`value8-pe-trend`](profiles/value8-pe-trend.toml) (`0.1.0`) | `lowest-pe-sector` (#1 lowest P/E **above `SMA100`**) | `cushion-runner` (3-tranche + bear cap) | 32 peers (8 sectors × 4) | [spec](docs/strategy/value8-pe-trend/spec.md) |

---

## Risk constitution & portfolio math (`core70` / `core70-wise`)

| Mandate Parameter | Target / Limit | Purpose |
| --- | --- | --- |
| Portfolio return target | ≥ 15% annualised (bull/full-cycle goal) | Concrete bar to falsify strategies against |
| Permanent cash floor | ≥ 30% in T-bills (`FRED:DTB3`), stocks ≤ 70% | Earns risk-free yield while dampening drawdowns |
| Max account drawdown ceiling | ≤ 6%–8% | Prevent deep holes that take years to recover |
| Holdings & sector caps | 8–10 stocks; ≤ 25% & ≤ 3 names per sector (`1` per sector in `value8-pe`) | Diversify without diluting into an index |
| Equal-risk position sizing | `0.6%` of equity risked at stop (`hard cap 0.8%`), `5%–10%` weight | Every stock threatens the account equally |
| Initial stop | `2.25–2.5 × ATR(20)` below entry | Sits outside normal daily noise |
| `cushion-runner` exits (`core70-wise`) | Sell 20% @ `+1.5R` (stop → breakeven), 20% @ `+3.0R`, trail 60% runner via `SMA(120)` + `3.5x–5.0x ATR` + `45%` peak-profit floor + `6%`-buffered intraday catastrophe stop | Bank early wins, protect against overnight gaps, and let +40%+ winners compound |
| Bear-regime & drawdown brakes | `SPY <= SMA(200)` caps new entries at `20%` exposure; `-5%` account DD cuts total cap to `35%` | Survive 2008 / 2022 correlations going to 1 |

With 30% in cash earning ~3.5%, hitting a 15% total portfolio return requires the 70% stock sleeve to earn:

$$0.70 \times R_{\text{stocks}} + 0.30 \times 3.5\% \ge 15\% \implies R_{\text{stocks}} \ge 19.93\%$$

Because real trend/value win rates sit near ~40%–45% (not 70%), achieving that return without breaching an 8% max drawdown depends on **asymmetric right-tail winners (`+3R` to `+10R`) vs. capped `-1R` (`-0.6%` equity) losses**.

---

## Architecture & output contract

The brain is a strictly layered pipeline of pure, deterministic stages (`tests/architecture/` enforces import order and bans wall-clock access inside decision logic):

```mermaid
flowchart LR
    D["Data layer<br/>unadjusted bars, splits/dividends,<br/>point-in-time SEC EDGAR EPS"] --> F["Features<br/>ATR, MAs, RSI, regime"]
    F --> S["Signals<br/>pluggable strategies"]
    S --> P["Portfolio construction<br/>equal-risk sizing,<br/>sector caps, 30% cash floor"]
    P --> R["Risk engine<br/>stops, cushion-runner,<br/>circuit breakers"]
    R --> I["Order intents + target stops<br/>versioned JSON contract"]
    I -.-> X["ToldYou-Broker<br/>(separate IBKR repo)"]
    X -.->|"reconciled AccountSnapshot"| R
```

Example `OrderIntent` emitted after close (all prices and ratios are exact `Decimal` strings, never floats, expiring after the next `XNYS` session):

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

---

## Repository layout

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
└── docs/              # architecture, data, backtesting, decision-api, experiments, specs, ADRs
```

## Key engineering decisions

| Question | Answer | Details |
| --- | --- | --- |
| How do Brain and Executor talk? | Separate repos (`ToldYou-Brain` + `ToldYou-Broker`); HTTP Decision API `v0.2` | [decision-api.md](docs/decision-api.md), [ADR-0001](docs/adr/0001-brain-executor-split.md), [ADR-0008](docs/adr/0008-brain-executor-http-api.md) |
| Do we need a database? | No server. Parquet + DuckDB/polars, immutable SHA-256 snapshots & aliases | [data.md](docs/data.md#1-do-we-need-a-database), [ADR-0002](docs/adr/0002-file-based-storage.md) |
| Where does data come from? | Tiered providers (`yfinance`, `FRED`, `SEC EDGAR` XBRL); survivorship-free vendor before live | [data.md](docs/data.md#4-where-to-fetch-data), [ADR-0003](docs/adr/0003-data-providers.md) |
| How do we prevent look-ahead bias? | `MarketView` enforces `session <= as_of` for prices/splits and `available_at <= as_of` for SEC filings; future access raises `LookAheadError` | [backtesting.md](docs/backtesting.md), [ADR-0004](docs/adr/0004-own-event-driven-backtester.md) |
| How does it stay reproducible? | Locked `uv` env, pure `Decimal` engine, content-hashed snapshots & profiles | [reproducibility.md](docs/reproducibility.md), [ADR-0006](docs/adr/0006-versioned-strategy-profiles.md) |

All documentation is indexed in [docs/README.md](docs/README.md).

---

## How to test your own candidates or strategy

### Option A — New stock list, sizing, or built-in signal (zero Python code)

1. Copy any profile in [`profiles/`](profiles/) (e.g. `cp profiles/core70-wise.toml profiles/my-idea.toml`).
2. Edit `[universe.leaders]` (`TICKER = "sector"`), `[holdings]`, `[sizing]`, `[stops]`,
   `[take_profit]` (`"staged"` or `"cushion-runner"`), and choose `[signal].strategy` from
   `"trend-momentum"`, `"pullback-uptrend"`, `"relative-strength"`, or `"lowest-pe-sector"`.
3. Validate, ingest data, compare, and run statistical validation:
   ```bash
   uv run toldyou profile validate profiles/my-idea.toml
   uv run toldyou data ingest --profile profiles/core70-wise.toml profiles/my-idea.toml --sessions 1260 --alias my-bench
   uv run toldyou compare profiles/core70-wise.toml profiles/my-idea.toml --snapshot my-bench --sessions 1260
   uv run toldyou validate --profile profiles/my-idea.toml --snapshot my-bench --sessions 1260
   ```
   *(If you commit a new profile under `profiles/`, add matching `docs/strategy/<name>/{spec.md,changelog.md}`
   with the hash from `uv run toldyou profile fingerprint profiles/my-idea.toml`; see
   [docs/strategy/README.md](docs/strategy/README.md).)*

### Option B — Brand-new signal methodology (~30 lines of Python)

1. **Typed config schema (`src/toldyou_brain/config/profile.py`):** Subclass `_Section` with a
   unique `strategy: Literal["my-signal"] = "my-signal"`, `requires_fundamentals`, and
   `required_bars`, then add it to the `SignalConfig` discriminated union.
2. **Pure signal evaluator (`src/toldyou_brain/signals/__init__.py`):** Read strictly from
   `view: MarketView` (`view.bars(...)`, `view.pe_ratio(...)`, `view.ttm_eps(...)`) and return
   `dict[Symbol, SignalAssessment]`.
3. **Sensitivity hook (`src/toldyou_brain/validation/__init__.py`):** Add one `elif isinstance(...)`
   branch in `_perturbed_profiles` so `toldyou validate` sweeps ±20% around your signal parameter.

---

## Tech stack & contributing

- **Stack:** Python 3.12+ (`uv`), `pydantic` v2, `Decimal`, `polars` + `pyarrow` Parquet, `exchange_calendars` (`XNYS`), `pytest` + `hypothesis`, `ruff`, `mypy --strict`.
- **Quality gate:** `uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest --cov`
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md).
- **License:** Apache-2.0 — see [LICENSE](LICENSE).

## Disclaimer

This software is provided for educational and research purposes only. It does not constitute
financial, investment, or trading advice. Past or simulated performance does not guarantee future
results. Use strictly at your own risk.
