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

### Output contract (draft)

The brain emits a target portfolio plus the order intents needed to reach it. Intents are
idempotent and expire, so a stale or replayed message can never be executed twice.

```json
{
  "schema_version": "0.1",
  "intent_id": "2026-12-01T13:35:00Z-core70-AAPL-001",
  "run_id": "2026-12-01-core70-open",
  "created_at": "2026-12-01T13:35:00Z",
  "valid_until": "2026-12-01T20:00:00Z",
  "symbol": "AAPL",
  "side": "BUY",
  "quantity": 120,
  "order_type": "LIMIT",
  "limit_price": "231.50",
  "protective_stop": "212.80",
  "reason": "entry",
  "risk_at_stop_pct_equity": "0.60",
  "strategy": "core70/momentum-quality"
}
```

Prices and quantities are decimal strings, never floats.

---

## Layout

```
toldyou-brain/
├── src/toldyou_brain/
│   ├── core/          # domain types, Decimal money helpers
│   ├── config/        # profile schema, loader, fingerprint
│   ├── contracts/     # order intent, account snapshot, and backtest schemas
│   ├── data/          # providers (yfinance/FRED/CSV/synthetic), snapshots, MarketView
│   ├── features/      # ATR, SMA, momentum, regime filter
│   ├── signals/       # strategy interface + reference trend-momentum strategy
│   ├── portfolio/     # equal-risk sizing, sector caps, cash-floor selection
│   ├── risk/          # stops, staged take-profit lifecycle, circuit breakers
│   ├── engine/        # decide(): the one pure decision path
│   ├── backtest/      # event-driven daily simulator
│   ├── analytics/     # metrics, SPY alpha/beta, regime splits, Markdown reports
│   ├── live/          # single-session runner, reconciliation, intent output
│   └── cli.py         # `toldyou` entry point
├── profiles/          # strategy profiles (TOML), e.g. core70.toml
├── tests/             # unit, property, architecture, e2e, and docs-consistency tests
└── docs/              # architecture, data, backtesting, ops, strategy specs, ADRs
```

## Key decisions

| Question | Answer | Details |
| --- | --- | --- |
| Do we need a database? | No server. Parquet + DuckDB/polars, immutable hashed snapshots | [data.md](docs/data.md#1-do-we-need-a-database), [ADR-0002](docs/adr/0002-file-based-storage.md) |
| Where does data come from? | Tiered providers behind one interface; survivorship-free data before validation | [data.md](docs/data.md#4-where-to-fetch-data), [ADR-0003](docs/adr/0003-data-providers.md) |
| How do we backtest? | Own daily event loop sharing the live `decide()`; conservative fills | [backtesting.md](docs/backtesting.md), [ADR-0004](docs/adr/0004-own-event-driven-backtester.md) |
| How does it run consistently? | Locked env, deterministic engine, run manifests, fail-closed daily pipeline | [reproducibility.md](docs/reproducibility.md) |
| How do strategy changes stay documented? | Versioned profiles; CI checks spec and changelog fingerprints | [strategy/README.md](docs/strategy/README.md), [ADR-0006](docs/adr/0006-versioned-strategy-profiles.md) |

All documentation is indexed in [docs/README.md](docs/README.md).

## Tech stack

- **Python 3.12+**, managed with [`uv`](https://github.com/astral-sh/uv)
- **pydantic** for profiles and contracts; **Decimal** for all money
- **polars**, **DuckDB**, **pyarrow/Parquet** for data (from Phase 1)
- **pytest** + **hypothesis** for tests; **ruff** for lint/format; **mypy** (strict) for types

## Validation philosophy

A backtest is a hypothesis test, not a sales pitch. The framework will refuse or loudly flag:

- **Look-ahead bias**: signals may only use data available at decision time.
- **Survivorship bias**: the universe must be point-in-time, including delisted names.
- **Fantasy fills**: a stop gapped through fills at the next open, with slippage and commissions.
- **Beta disguised as alpha**: every report splits returns into market beta and residual alpha,
  and reports win rate separately for bull, sideways, and bear regimes.

The single most fragile assumption in `core70` is the 70% win rate. The analytics module
exists primarily to tell you whether you actually have it.

## Getting started

The full vertical pipeline runs end-to-end out of the box on a user-curated universe of North
American ≥ \$10B sector leaders (`profiles/core70.toml`), over a 1-year (252-session) evaluation
window:

```bash
uv sync

# 1. Ingest unadjusted bars + corporate actions + cash yields and tag with a reusable alias:
uv run toldyou data ingest --profile profiles/*.toml --provider yfinance --sessions 1260 --alias us-leaders-2020-2026
uv run toldyou data list

# 2. Run a single profile, compare across bull/bear windows, or run 5-year statistical validation:
uv run toldyou backtest --profile profiles/core70-wise.toml --snapshot us-leaders-2020-2026
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml --snapshot us-leaders-2020-2026 --start 2023-01-03 --end 2024-12-31
uv run toldyou validate --profile profiles/core70-wise.toml --snapshot us-leaders-2020-2026 --sessions 1260

# 3. Emit next-NYSE-session OrderIntent JSON (ready for a separate executor):
uv run toldyou decide --profile profiles/core70.toml

# 4. Run quality gates (lint, types, unit/property/architecture/docs tests):
uv run pytest
```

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
