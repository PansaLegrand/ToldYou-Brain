# ADR-0007: Exchange calendar, injected time, and as-of data access

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Time bugs are the most common source of silent look-ahead bias and of live jobs running on
holidays or the wrong day. The brain runs in Asia-Pacific time while trading US markets.

## Decision

- Store timestamps in UTC; identify sessions by their America/New_York date.
- The NYSE trading calendar (via `exchange_calendars`, added in Phase 1) decides sessions,
  half days, and holidays. No hard-coded dates.
- Decision logic never reads the wall clock. Time is passed in; only `cli` and `live` may call
  `datetime.now()`. Enforced by `tests/architecture/`.
- Data is read through an as-of `MarketView` that rejects records whose `available_at` is after
  the decision time.

## Consequences

- Backtests cannot accidentally use future data through the data access path.
- The live runner is safe to schedule in any local timezone.
- Every dataset needs an `available_at` column, which adds ingest work.

## Alternatives considered

- **Naive local datetimes:** simpler, and the classic cause of off-by-one-day bugs across timezones.
