# ADR-0005: Decimal for money, prices, and risk ratios

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Binary floats cannot represent most decimal prices exactly (`0.1 + 0.2 != 0.3`). In order
sizing and risk limits, small errors compound into wrong share counts, prices off the tick
grid, or a limit check that passes when it should fail.

## Decision

- Prices, cash, quantities-in-money, and risk ratios are `decimal.Decimal` in all domain types,
  configs, and contracts. Share quantities are `int`.
- Helpers in `core.money` refuse `float` input at runtime.
- Profiles are parsed with `tomllib.load(..., parse_float=Decimal)` so `0.70` in TOML stays exact.
- Contracts serialise Decimals as strings.
- Indicator internals may use float arrays (numpy/polars) for speed; values crossing into
  sizing, stops, or orders are converted to Decimal and rounded to the tick grid explicitly.

## Consequences

- Slightly more verbose code; explicit rounding decisions everywhere they matter.
- No silent float drift in anything that touches money or limits.

## Alternatives considered

- **Floats everywhere:** standard in many backtesters; unacceptable for live order construction.
- **Integer cents:** exact, but awkward for sub-penny ticks and ratios.
