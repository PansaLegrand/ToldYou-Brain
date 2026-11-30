# core70: strategy specification

- Profile: [`profiles/core70.toml`](../../../profiles/core70.toml)
- Profile version: `0.1.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

This is the human-readable source of the rules. The TOML is the executable source. Each rule
has a stable ID so experiments and changelog entries can refer to it. When a rule changes,
edit it here, bump the profile version, and add a changelog entry.

> [!IMPORTANT]
> Rules marked *(Phase N)* are specified but not yet implemented in code. The spec defines the
> target behaviour that implementation and tests must match.

## Mandate

| Item | Value |
| --- | --- |
| Universe | Liquid US common stocks, long-only, no leverage (see [data.md](../../data.md#point-in-time-universe)) |
| Return target | ≥ 15% CAGR at the portfolio level |
| Risk target | Max drawdown ≤ 8% |
| Cadence | Decide after the close; orders for the next session's open |

**Arithmetic.** With 30% cash earning about 3.5%, the stock sleeve must earn about 20%:
0.70 × R + 0.30 × 3.5% ≥ 15% ⇒ R ≥ 19.93% (21.4% if cash earns nothing).

**Key assumption to verify:** a 70% win rate with ~1.9 : 1 payoff ratio (average win +15%,
average loss −8%) gives an expectancy of +8.1% per position per round trip. At ≥ 2.5 round
trips per year this reaches the target. The validation report must test this assumption
separately in bull, sideways, and bear regimes.

## Allocation [ALLOC]

- **ALLOC-1 Cash floor.** Target stock exposure is 70%; at least 30% sits in cash equivalents.
  **No buy order may take cash below 30%.**
- **ALLOC-2 Trim band.** Appreciation may let stock exposure drift up to 75% (cash 25%). Above
  `trim_above`, trim the largest gainers back to the 70% target. *Why:* trimming on every small
  drift would churn costs; a band banks gains without micromanaging.
- **ALLOC-3 Refill rule.** When losses push exposure below 65%, do **not** buy just to refill.
  Refill only with new names that pass entry signals, and only when no circuit breaker is active.
- **ALLOC-4 Cash yield.** Uninvested cash earns the 3-month T-bill rate (`FRED:DTB3`) in backtests;
  live, it is held in T-bill ETFs, money market funds, or similar.

## Holdings [HOLD]

- **HOLD-1** Hold 8–10 positions. *Why:* fewer than ~5 lets one gap-down cost 4–5% of equity;
  more than ~15 dilutes stock-picking edge toward an index.
- **HOLD-2** If fewer than 8 candidates qualify, hold fewer names and more cash. Never lower
  entry standards to fill slots.

## Sizing [SIZE] *(Phase 2–3)*

- **SIZE-1 Equal risk.** Each position is sized so that hitting its initial stop loses
  `risk_per_position` (0.6%) of equity:
  `weight = risk_per_position / stop_distance_pct`, shares rounded down.
  Example: a −12% stop gives 5%; a −6% stop gives 10%.
- **SIZE-2 Hard cap.** Risk at the stop, after rounding, may never exceed 0.8% of equity.
- **SIZE-3 Weight bounds.** If the computed weight is below 5% (stop too wide, stock too
  volatile), **skip** the name. If above 10% (stop very tight), cap at 10% and accept less risk.

## Concentration [CONC] *(Phase 3)*

- **CONC-1** At most 25% of equity and at most 3 names per sector or highly correlated cluster.
  *Why:* ten names in one theme are one bet.

## Stops [STOP] *(Phase 2–3)*

- **STOP-1 Initial stop.** Entry price − 2.25 × ATR(20). This usually lands at −8% to −12%.
  *Why:* stops inside normal noise get hit randomly and destroy the win rate.
- **STOP-2 Thesis stop.** Exit if the entry thesis is invalidated (defined by each signal, e.g.
  revenue growth below a floor after earnings), even if price hasn't reached the stop.
- **STOP-3 Time stop.** Exit a position that has not reached TP-1 within 60 sessions. *Why:*
  dead capital lowers turnover, and the return target depends on ≥ 2.5 round trips per year.
- **STOP-4 Gap risk.** Stops are assumed to fill at the open when the price gaps through them.
  Position sizing does not assume stops fill at the stop price.

## Take profit [TP] *(Phase 3)*

- **TP-1 Stage 1.** At +1.5R (R = initial stop distance, so roughly +12% to +15%), sell 50% and
  move the stop on the remainder to the entry price. The trade can no longer lose money
  (excluding gaps).
- **TP-2 Stage 2.** Trail the remaining 50%: exit on a close below the highest close − 2 × ATR,
  or a close below the 20-day moving average, whichever comes first.

## Circuit breaker [CB] *(Phase 3)*

- **CB-1 Trigger.** When equity falls 5% below its high-water mark, the stock exposure cap drops
  from 70% to 35%. Positions are reduced, weakest first, until the cap is met.
- **CB-2 Reset.** The cap is restored in 2 equal steps once drawdown recovers to under 3% **or**
  the regime filter turns positive. *Why:* single-stock stops fail when correlations go to 1;
  this rule caps the damage of a market-wide fall.

## Regime filter [REG] *(Phase 2)*

- **REG-1** The market regime is positive when SPY closes above its 200-day moving average.
  Used by CB-2 and for regime-split reporting.

## Known tensions and open questions

- **Cash floor vs. trim band.** ALLOC-2 lets cash fall to 25% from price gains alone. If the
  30% floor must hold strictly at all times, set `trim_above = 0.70` (more frequent trimming).
- **Win rate vs. stop width.** Wider stops protect the win rate but increase per-trade loss;
  SIZE-1 compensates by shrinking size. The best ATR multiple is an empirical question for Phase 5.
- **Overnight gaps.** Earnings gaps can exceed the stop by multiples. Consider an earnings-date
  rule (reduce or avoid holding through earnings) once earnings data is available.
