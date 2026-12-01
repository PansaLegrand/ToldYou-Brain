# Architecture

This document describes how ToldYou-Brain is put together and the rules that keep it
that way. If you add a package, change a boundary, or change how data flows, update this
file in the same PR. `tests/architecture/` enforces the mechanically checkable parts.

## 1. Scope and boundaries

ToldYou-Brain answers one question per trading session:

> Given the market as known at decision time, my current holdings, and a strategy
> profile, what should the portfolio look like next, and which orders get it there?

It **does not** hold broker credentials, place orders, or own live account state.

```mermaid
flowchart LR
    subgraph Brain["ToldYou-Brain (this repo)"]
        ING["Ingest + quality gate"] --> SNAP["Data snapshot"]
        SNAP --> ENG["Decision engine"]
        PROF["Strategy profile (TOML)"] --> ENG
        ENG --> OUT["Order intents + audit record"]
    end
    VENDOR["Data vendor(s)"] --> ING
    OUT --> EXEC["Executor (separate repo, IBKR)"]
    EXEC -->|"account snapshot: positions, cash, open orders, fills"| ENG
```

| Responsibility | Owner |
| --- | --- |
| Historical + end-of-day market data | Brain |
| Signals, sizing, stops, take-profit, circuit breakers | Brain |
| Live positions, cash, fills (source of truth) | Executor (from the broker) |
| Hard pre-trade checks, kill switch | Executor (and re-checked by the brain) |
| Order routing, broker sessions, reconnects | Executor |

See [ADR-0001](adr/0001-brain-executor-split.md).

## 2. Functional core, imperative shell

All decision logic lives in a **pure function** that has no I/O, no clock, and no randomness
it did not receive as an argument:

```python
decide(view: MarketView, account: AccountState, profile: Profile) -> Decision
```

- `MarketView` is an **as-of** view of data: it can only return records whose
  `available_at <= view.as_of`. Asking for the future raises an error.
- `AccountState` is holdings, cash, per-position lifecycle state, and the equity high-water mark.
- `Decision` is the target portfolio, the order intents, and a reason for every change.

The **backtester** and the **live runner** are two thin shells around the same `decide()`.
That is the single most important architectural rule: a strategy that behaves differently in
live than in backtest is a bug, and sharing one code path is how we prevent it.

## 3. Layers

Packages live under `src/toldyou_brain/`. A package may import only from packages in a
**lower** layer. Same-layer imports between different packages are not allowed. Every package
must be listed here and in `tests/architecture/test_layers.py`; an unlisted package fails the build.

| Layer | Package | Holds | Status |
| --- | --- | --- | --- |
| 0 | `core` | Domain types, Decimal money helpers, symbols, errors | Exists |
| 1 | `config` | Strategy profile schema, loading, fingerprinting | Exists |
| 1 | `contracts` | Order intent, account snapshot, and backtest schemas | Exists |
| 1 | `data` | Providers (bars, rates, SEC EDGAR fundamentals), quality gate, Parquet snapshots, as-of `MarketView` | Exists |
| 2 | `features` | Indicators: ATR, moving averages, momentum, RSI, volatility, regime | Exists |
| 3 | `signals` | Polymorphic signal strategies (`trend-momentum`, `pullback-uptrend`, `relative-strength`, `lowest-pe-sector`) | Exists |
| 4 | `portfolio` | Equal-risk sizing, concentration limits, candidate selection | Exists |
| 5 | `risk` | Stops, staged take-profit lifecycle, circuit breakers | Exists |
| 6 | `engine` | `decide()`: pure decision path shared by backtest and live | Exists |
| 7 | `backtest` | Event-driven daily simulator around `engine` | Exists |
| 7 | `live` | Single-session runner around `engine`; reconciles and writes intents | Exists |
| 7 | `analytics` | Performance metrics, parent-trade accounting, SPY attribution, reports | Exists |
| 8 | `validation` | IS/OOS split, walk-forward folds, ±20% sensitivity, Monte Carlo | Exists |
| 9 | `cli` | `toldyou` command-line entry point | Exists |

```mermaid
flowchart TD
    cli --> validation & backtest & live & analytics
    validation --> backtest & analytics
    backtest & live --> engine
    engine --> risk --> portfolio --> signals --> features
    features --> data & config & contracts
    data & config & contracts --> core
```

## 4. Determinism rules

These make "same inputs ⇒ same outputs" true. Details in [reproducibility.md](reproducibility.md).

1. **No wall clock** outside `cli` and `live`. Time is passed in. (Enforced by test.)
2. **No unseeded randomness.** The stdlib `random` module is banned by lint; pass a seeded
   `numpy.random.Generator` where randomness is required (e.g. Monte Carlo).
3. **Money and ratios are `Decimal`**, never `float`. Indicators may use float arrays
   internally but are converted at the boundary. See [ADR-0005](adr/0005-decimal-for-money.md).
4. **Stable ordering.** Any ranking breaks ties by symbol, so dict/set ordering never leaks
   into decisions.
5. **No network calls inside the engine.** Data arrives through `MarketView` only.

## 5. Time model

- One decision per trading session, made **after the close** using that day's final bars;
  resulting orders target the **next session's open**.
- Timestamps are stored in UTC. Sessions are identified by their exchange-local date
  (America/New_York). The NYSE calendar decides which dates are sessions.
- Every dataset records `available_at`, the moment the information became knowable, not just
  the period it describes (e.g. an earnings filing date, not the fiscal quarter end).

See [ADR-0007](adr/0007-time-and-calendar.md).

## 6. Storage at a glance

No database server. Immutable Parquet files plus content-hashed snapshot manifests, queried
with DuckDB/polars. Run outputs are files. Details in [data.md](data.md) and
[ADR-0002](adr/0002-file-based-storage.md).
