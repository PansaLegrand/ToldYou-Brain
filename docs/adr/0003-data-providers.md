# ADR-0003: Tiered data providers behind one interface

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Backtest validity depends on data quality, especially survivorship bias. Free sources are
convenient but usually exclude delisted stocks; survivorship-free sources cost money. We want
to start cheaply without baking a vendor into the code.

## Decision

- All providers implement a common interface (`BarProvider`, `CorporateActionProvider`,
  `RateProvider`, ...) in the `data` package.
- Each adapter declares a **quality grade** (`prototype`, `research`, `validated`). Snapshots
  and reports inherit the lowest grade of their inputs.
- Start with a local file adapter, FRED for rates, and one low-cost `research`-grade EOD vendor.
  Move to a survivorship-free vendor (e.g. Norgate, Sharadar) before the validation report.
- Live decisions use the same vendor and bar type as the backtest. IBKR data is the executor's concern.

## Consequences

- Swapping vendors is configuration, not refactoring.
- Reports cannot silently claim more confidence than their data supports.
- We must maintain symbol mapping between vendors and the canonical form (`BRK.B`).

## Alternatives considered

- **IBKR as the data source:** pacing limits, no delisted history, and couples research to a
  logged-in gateway.
- **yfinance only:** free but unofficial, unstable, and survivorship-biased.
