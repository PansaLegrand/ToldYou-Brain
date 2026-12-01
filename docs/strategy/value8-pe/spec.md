# value8-pe: strategy specification

- Profile: [`profiles/value8-pe.toml`](../../../profiles/value8-pe.toml)
- Profile version: `0.1.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

Cross-sectional fundamental value strategy that selects the **single lowest positive trailing P/E
company in each of 8 GICS sectors** (`max_positions = 8`, `max_names_per_sector = 1`) from a
32-company North American ≥ \$10B blue-chip candidate pool, evaluated strictly using point-in-time
SEC EDGAR XBRL `10-Q`/`10-K` filing dates (`available_at <= as_of`).

## Candidate Pool (8 Sectors × 4 Peers = 32 Stocks)

| Sector | Candidates |
| --- | --- |
| Technology | `AAPL`, `CSCO`, `MSFT`, `NVDA` |
| Communication | `GOOGL`, `META`, `NFLX`, `VZ` |
| Consumer Discretionary | `AMZN`, `GM`, `HD`, `MCD` |
| Consumer Staples | `COST`, `KO`, `MO`, `PG` |
| Financials | `AXP`, `BAC`, `GS`, `JPM` |
| Healthcare | `AMGN`, `LLY`, `PFE`, `UNH` |
| Industrials | `CAT`, `DE`, `GE`, `UNP` |
| Energy | `COP`, `CVX`, `EOG`, `MPC` |

## Entry, Rotation, and Risk Rules

1. **Point-in-time trailing P/E (`MarketView.pe_ratio`):** Computed from unadjusted close at `as_of`
   divided by trailing-12-month diluted EPS assembled solely from SEC `10-Q`/`10-K` filings with
   `available_at <= as_of` (adjusted only for stock splits with `available_at < ex_date <= as_of`).
   Negative or zero TTM EPS is strictly ineligible (`None`).
2. **Cross-sectional 1-per-sector selection (`strategy = "lowest-pe-sector"`):** Within each sector,
   candidates with `0 < P/E <= 60.0` are ranked ascending by P/E; only the #1 cheapest stock in each
   sector is `entry_eligible`.
3. **Monthly peer rotation (`rebalance_every_sessions = 21`, `rotation_pe_discount = 0.05`):** Every
   21 NYSE sessions, if a sector peer now trades at a P/E at least 5% lower than the held stock (or
   if TTM EPS turns non-positive / P/E exceeds `60.0` on any session), `STOP-2` invalidates the
   thesis and rotates into the new sector value leader at next open.
4. **Portfolio & sell constitution:** Retains the non-negotiable 30% T-bill floor, 5% drawdown
   circuit breaker, 20% bear-regime new-entry cap, and `cushion-runner` 3-tranche profit protection
   shared with [core70-wise](../core70-wise/spec.md), with a longer `126`-session (6-month) time
   stop suited to fundamental multiple expansion.
