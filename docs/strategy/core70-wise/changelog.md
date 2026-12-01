# core70-wise: changelog

Every change to [`profiles/core70-wise.toml`](../../../profiles/core70-wise.toml), newest first.

## [0.2.0] - 2026-12-01

- Fingerprint: `sha256:ce0bd34ad39959adc1ae591666f02ace78b02eb7f3acaf337a7afdd61d55cb0a`
- Status: research
- Evidence: [2026-12-01 wise sell strategy bull & bear evaluation](../../experiments/2026-12-01-wise-sell-strategy.md)

### Added
- `bear_regime_exposure_cap = 0.20`: caps new-entry stock exposure at 20% whenever `SPY <= SMA(200)`
  (keeping ≥ 80% in T-bills during bear markets while permitting up to 2–3 counter-trend or early
  recovery leaders), lifting 2023–2024 bull CAGR from +15.17% to **+19.93%** (6.19% max DD) and 1Y
  CAGR from +5.54% to **+7.07%** (4.10% max DD).

## [0.1.0] - 2026-12-01

- Fingerprint: `sha256:e8f0e43aa5d855b8937aa4f69d21f67a7fb921cd511f14d77c2b734dd90dff84`
- Status: research
- Evidence: [2026-12-01 wise sell strategy bull & bear evaluation](../../experiments/2026-12-01-wise-sell-strategy.md)

### Added
- Initial `cushion-runner` 3-tranche sell profile (`20%` at `+1.5R` -> breakeven, `25%` of remaining
  at `+3.0R` -> `60%` `RUNNER` with `SMA120` + PnL-cushion-scaled `3.5x → 5.0x ATR` close trail,
  `45%` peak-profit retention floor, `6%` buffered intraday catastrophe stop, `15%` single-stock
  runaway cap, and `laggards-first` portfolio trim).
