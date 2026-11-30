# core70: changelog

Every change to [`profiles/core70.toml`](../../../profiles/core70.toml), newest first.
Format and versioning rules: [docs/strategy/README.md](../README.md).

## [0.1.0] - 2026-11-30

- Fingerprint: `sha256:f5c22bf4fbfe2d8b9ca3131aaac52a143dcaeeeb913c4a8417f7b73f5351e71e`
- Status: research
- Evidence: none yet. Initial design from first-principles arithmetic; to be validated in Phase 5.

### Added
- Initial rule set: 70% max stock exposure with a 30% cash floor and a 65–75% band (ALLOC),
  8–10 holdings (HOLD), 0.6% equal-risk sizing with 5–10% weight bounds (SIZE), 25% sector cap
  (CONC), 2.25 × ATR(20) initial stop with thesis and 60-session time stops (STOP), 50% scale-out
  at 1.5R with breakeven and a 2 × ATR / 20-day MA trail (TP), 5% drawdown circuit breaker
  halving exposure to 35% (CB), SPY 200-day regime filter (REG).

### Why
Targets ≥ 15% CAGR with ≤ 8% max drawdown, assuming a 70% win rate. See the mandate
arithmetic in [spec.md](spec.md#mandate).
