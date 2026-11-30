# Backtesting

How the simulator works, what it assumes, and the protocol a strategy change must pass.
Update this file when fill, cost, or validation rules change; those changes alter every
historical result and must be called out in `CHANGELOG.md`.

## 1. Approach

We build a **small event-driven daily simulator** that calls the same `engine.decide()` used
live. We do not adopt an existing framework. See [ADR-0004](adr/0004-own-event-driven-backtester.md).

| Option | Why not (for this project) |
| --- | --- |
| vectorbt | Vectorised and fast, but path-dependent rules (scale-outs, breakeven stops, circuit breakers, sector caps) fight the model |
| backtrader | Float-based; development has largely stalled |
| zipline-reloaded | Heavy data-bundle machinery; its engine would replace ours rather than share code with live |
| NautilusTrader | Excellent and production-grade, but built for event-level/intraday execution; more machinery than a daily brain needs. Worth revisiting if we go intraday |

The simulator is deliberately boring: one loop, one bar per symbol per session, explicit assumptions.

## 2. The session loop

```mermaid
sequenceDiagram
    participant Sim as Simulator
    participant Book as Simulated account
    participant Eng as engine.decide()
    loop each NYSE session
        Sim->>Book: 1. Open: fill queued orders at open (+ slippage, limit check)
        Sim->>Book: 2. Intraday: trigger stops vs low, profit targets vs high
        Sim->>Book: 3. Corporate actions: splits adjust shares/stops, dividends accrue
        Sim->>Book: 4. Close: mark to market, accrue cash yield, record equity
        Sim->>Eng: 5. After close: decide(MarketView as-of close, AccountState, Profile)
        Eng-->>Sim: target portfolio + intents (queued for next open)
    end
```

## 3. Fill and cost model

Defaults are conservative. They are configured per backtest run (not in the strategy
profile) and recorded in the run manifest.

| Situation | Assumption |
| --- | --- |
| Market order at open | Fills at the open ± slippage |
| Limit order at open | Fills at the better of limit and open only if the open is through the limit; otherwise checked against the day's range, else expires |
| Stop, normal | Fills at the stop price ± slippage when the day's low touches it |
| Stop, **gapped through** | Fills at the **open**, not the stop |
| Stop and target both touched in one bar | Assume the **stop hit first** (we cannot know intraday order) |
| Slippage | Basis points by liquidity bucket (default 5 bps large caps, more for smaller) |
| Commission | IBKR Pro model (fixed or tiered, configurable) + regulatory fees on sells |
| Participation | Reject orders above a % of 20-day average dollar volume (default 1%) |
| Delisting | Close at the last traded price minus a configurable haircut |
| Cash sleeve | Accrues the T-bill rate daily on uninvested cash |

## 4. Bias controls

| Bias | Control |
| --- | --- |
| Look-ahead | `MarketView` refuses records with `available_at > as_of`; a canary test strategy that peeks at tomorrow must fail |
| Survivorship | Bar data must include delisted names; reports inherit the data quality grade |
| Overfitting | Parameters chosen on in-sample data only; out-of-sample windows are never used for tuning; parameter sensitivity must show a plateau, not a spike |
| Beta mistaken for alpha | Every report regresses returns on SPY and reports alpha, beta, and residual Sharpe |
| Lucky ordering | Monte Carlo resampling of the trade list gives a drawdown distribution, not a single number |

## 5. Outputs

Every run writes a directory under `$TOLDYOU_DATA_DIR/runs/<run_id>/`:

| File | Content |
| --- | --- |
| `manifest.json` | Code version (git SHA + dirty flag), profile name/version/fingerprint, snapshot id, backtest config, seed, start/end |
| `equity.parquet` | Daily equity, cash, exposure, drawdown, breaker state |
| `trades.parquet` | Every fill with its intent id and exit reason |
| `decisions.jsonl` | Per-session decision records: candidates, sizes, rejections and why |
| `report.md` | Human-readable summary, regime tables, and data quality grade |

Two runs with the same manifest inputs must produce byte-identical `trades.parquet` and
`equity.parquet`. CI enforces this on a small golden dataset.

## 6. Metrics

CAGR, volatility, max drawdown and duration, Sharpe, Sortino, Calmar, exposure, turnover,
trades/year, win rate, average win/loss, payoff ratio, expectancy, exits by reason, alpha/beta
vs SPY, and win rate split by **regime** (bull / sideways / bear, defined by the regime filter).

## 7. Validation protocol

A strategy profile may move from `research` to `paper` status only after a validation report that covers:

1. **Data:** `validated` grade snapshot, at least 15 years, including 2008, 2018 Q4, 2020 Feb–Mar, and 2022.
2. **Split:** the most recent 30% of history held out; never used for tuning.
3. **Walk-forward:** rolling re-tune/test windows; report the distribution of out-of-sample results.
4. **Sensitivity:** ±20% on every key parameter (ATR multiple, risk per position, breaker trigger, take-profit R).
5. **Monte Carlo:** 10,000 trade-order resamples; report the 5th/50th/95th percentile max drawdown.
6. **Attribution:** alpha/beta and win rate by regime. A win rate that only exists in bull regimes fails.
7. **Mandate check against the profile's targets.** For `core70`: CAGR ≥ 15% and max drawdown ≤ 8%
   out-of-sample. If not met, the report says which assumption failed.

Reports live in `docs/experiments/` (summary + key tables) with full outputs kept in the run directory.
