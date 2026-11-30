# core70: changelog

Every change to [`profiles/core70.toml`](../../../profiles/core70.toml), newest first.
Format and versioning rules: [docs/strategy/README.md](../README.md).

## [0.2.0] - 2026-11-30

- Fingerprint: `sha256:250c44eeae73a2bb58d92c90028e6809cfa70aecfde1af2ea4b2c623e84bc29e`
- Status: research
- Evidence: end-to-end vertical pipeline bootstrap; out-of-sample validation pending.

### Added
- `[universe]` (`UNIV-1..2`): North American ≥ \$10B sector-leader universe (`AAPL`, `AMGN`,
  `AMZN`, `CAT`, `COST`, `GOOGL`, `JPM`, `LLY`, `MSFT`, `NEE`, `NVDA`, `XOM`) with explicit sector
  mapping.
- `[signal]` (`SIG-1`): reference `trend-momentum` entry/ranking rule (`SMA20`, `SMA50`, 60-session
  momentum) and concrete `STOP-2` thesis-invalidation floor (3% below `SMA50`).
- `[backtest]` (`BT-1`): 252-session (1-year) evaluation window with \$100,000 starting capital,
  5 bps slippage, and IBKR per-share commission defaults.

### Why
Constraining the initial universe to user-provided ≥ \$10B North American sector leaders over a
1-year evaluation window gets the full data → signal → sizing → risk → backtest → live-intent
pipeline running cleanly and quickly before iterating on alpha signals.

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
