# ADR-0004: Build a small event-driven daily backtester that shares the live engine

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

The `core70` rules are path-dependent: partial take-profits, breakeven stops, trailing stops,
time stops, sector caps, and an account-level circuit breaker. The biggest backtesting risk is
not speed; it is the backtest behaving differently from live.

## Decision

Write our own daily event loop (`backtest` package) that calls the same `engine.decide()` the
live runner calls. Fill, cost, and gap assumptions are explicit, conservative, and recorded in
every run manifest. See [backtesting.md](../backtesting.md).

## Consequences

- One code path for decisions in research and live.
- We own the simulator's correctness, so it needs golden tests on synthetic data where the
  correct answer can be computed by hand.
- Daily resolution only. Intraday strategies would need a different engine (see alternatives).

## Alternatives considered

- **vectorbt:** fast for parameter sweeps, but awkward for stateful per-position lifecycles.
  May still be used in notebooks for quick signal exploration.
- **backtrader / zipline-reloaded:** float-based or heavy, and would replace rather than share our engine.
- **NautilusTrader:** strong event-driven platform; revisit if we move to intraday execution.
