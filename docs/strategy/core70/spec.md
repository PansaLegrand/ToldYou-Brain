# core70: strategy specification

- Profile: [`profiles/core70.toml`](../../../profiles/core70.toml)
- Profile version: `0.3.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

This is the human-readable source of the rules. The TOML is the executable source. Each rule
has a stable ID so experiments and changelog entries can refer to it. When a rule changes,
edit it here, bump the profile version, and add a changelog entry.

## Mandate

| Item | Value |
| --- | --- |
| Universe | 24 user-curated North American sub-industry leaders with market cap ≥ \$10B, long-only |
| Return target | ≥ 15% CAGR at the portfolio level |
| Risk target | Max drawdown ≤ 8% |
| Evaluation window | 252 trading sessions (1 year), plus automatic indicator warm-up history |
| Cadence | Decide after the NYSE close; orders for the next NYSE session's open |

**Arithmetic.** With 30% cash earning about 3.5%, the stock sleeve must earn about 20%:
0.70 × R + 0.30 × 3.5% ≥ 15% ⇒ R ≥ 19.93% (21.4% if cash earns nothing).

## Universe [UNIV]

- **UNIV-1 Precondition.** All candidate stocks are primary North American listings with market
  capitalisation above \$10B USD, provided explicitly in `profiles/core70.toml`.
- **UNIV-2 Sub-industry leaders grouped by macro sector.** Pick one flagship leader per distinct
  sub-industry (24 names across 10 macro sectors: `technology`, `communication`,
  `consumer-discretionary`, `consumer-staples`, `financials`, `healthcare`, `industrials`,
  `energy`, `utilities`, `materials`). Grouping by macro sector ensures `CONC-1` actively caps
  correlated macro exposure at 25% / 3 names.

## Entry & Thesis Signal [SIG]

- **SIG-1 Polymorphic `trend-momentum` signal.** A leader is eligible for entry when
  `close > SMA(20) > SMA(50)` and 60-session momentum return is positive. Candidates are ranked
  by 60-session momentum (ties broken alphabetically by ticker).

## Allocation [ALLOC]

- **ALLOC-1 Cash floor.** Target stock exposure is 70%; at least 30% sits in cash equivalents.
  **No buy order may take cash below 30%.**
- **ALLOC-2 Trim band.** Appreciation may let stock exposure drift up to 75% (cash 25%). Above
  `trim_above`, trim the largest gainers back to the 70% target.
- **ALLOC-3 Refill rule.** When losses push exposure below 65%, do **not** buy just to refill.
  Refill only with new names that pass entry signals, and only when no circuit breaker is active.
- **ALLOC-4 Cash yield.** Uninvested cash earns the 3-month T-bill rate (`FRED:DTB3`).

## Holdings [HOLD]

- **HOLD-1** Hold 8–10 positions.
- **HOLD-2** If fewer than 8 candidates qualify, hold fewer names and more cash.

## Sizing [SIZE]

- **SIZE-1 Equal risk.** Each position is sized so that hitting its initial stop loses 0.6% of
  equity (`weight = risk_per_position / stop_distance_pct`, rounded down to whole shares).
- **SIZE-2 Hard cap.** Risk at the stop may never exceed 0.8% of equity.
- **SIZE-3 Weight bounds.** Skip names whose computed weight is below 5%; cap above 10%.

## Concentration [CONC]

- **CONC-1** At most 25% of equity and at most 3 names per macro sector.

## Stops [STOP]

- **STOP-1 Initial stop.** Entry price − 2.25 × ATR(20).
- **STOP-2 Thesis stop.** Exit if close falls more than 3% below `SMA(50)`.
- **STOP-3 Time stop.** Exit a position that has not reached TP-1 within 60 NYSE sessions.
- **STOP-4 Gap risk.** Stops gapped through fill at the open, not the stop price.

## Take profit [TP]

- **TP-1 Stage 1.** At +1.5R, sell 50% and move the stop on the remainder to breakeven.
- **TP-2 Stage 2.** Trail the remaining 50% at highest close − 2 × ATR or 20-day SMA.

## Circuit breaker [CB] & Regime [REG]

- **CB-1 Trigger.** At 5% drawdown from the equity high-water mark, cut exposure cap to 35%.
- **CB-2 Reset.** Restore in 2 steps when drawdown < 3% or SPY closes above its 200-day SMA.
- **REG-1** Benchmark regime is positive when `SPY` closes above `SMA(200)`.
