# core70: changelog

Every change to [`profiles/core70.toml`](../../../profiles/core70.toml), newest first.
Format and versioning rules: [docs/strategy/README.md](../README.md).

## [0.3.0] - 2026-12-01

- Fingerprint: `sha256:022517ca7b975b377b52ec7d82dbf276f9e62a38f0d16aac58a99f716af2782d`
- Status: research
- Evidence: [2026-12-01 signal & universe comparison](../../experiments/2026-12-01-signal-comparison.md)

### Changed
- Expanded `[universe.leaders]` from 12 to 24 North American ≥ \$10B sub-industry #1 leaders,
  grouped into 10 macro sectors so `CONC-1` actively bounds macro-sector correlation at 25% / 3 names.
- Adopted polymorphic `[signal]` schema (`strategy = "trend-momentum"`).

### Why
With only 12 tickers, `core70` averaged just 44.5% stock exposure because fewer than 8 names were
in uptrends at once. Expanding to 24 distinct sub-industry leaders allows 8–10 holdings to stay
near the 70% target exposure while keeping macro-sector caps binding.

## [0.2.0] - 2026-11-30

- Fingerprint: `sha256:250c44eeae73a2bb58d92c90028e6809cfa70aecfde1af2ea4b2c623e84bc29e`
- Status: research
- Evidence: end-to-end vertical pipeline bootstrap; out-of-sample validation pending.

### Added
- `[universe]` (`UNIV-1..2`): initial 12 North American ≥ \$10B sector leaders.
- `[signal]` (`SIG-1`): reference `trend-momentum` entry/ranking rule.
- `[backtest]` (`BT-1`): 252-session (1-year) evaluation window.

## [0.1.0] - 2026-11-30

- Fingerprint: `sha256:f5c22bf4fbfe2d8b9ca3131aaac52a143dcaeeeb913c4a8417f7b73f5351e71e`
- Status: research
- Evidence: initial design from first-principles arithmetic.

### Added
- Initial `core70` allocation, holdings, sizing, concentration, stops, take-profit, and circuit
  breaker parameters.
