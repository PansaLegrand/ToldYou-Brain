# ADR-0002: File-based storage, no database server

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

The brain stores daily bars, corporate actions, reference data, and run outputs. Data has a
single writer, is append-mostly, is read by analytical scans, and must be reproducible
(re-run a backtest on the exact same inputs months later).

## Decision

- Store data as **Parquet** files under `$TOLDYOU_DATA_DIR`, outside the repository.
- Query with **DuckDB** (embedded SQL) and **polars**.
- Freeze inputs as **snapshots**: a manifest of file paths and SHA-256 hashes, identified by
  the manifest's own hash.
- Write run outputs as files (Parquet, JSON, Markdown) per run directory.

## Consequences

- Zero infrastructure to run locally or in CI; trivial backups (copy a directory).
- Reproducibility is structural: a run names its snapshot, and the snapshot cannot change.
- No concurrent writers. Ingest must be a single job; this is acceptable for daily data.
- If we later need multi-writer access, dashboards, or transactional state, add a database
  via a new ADR. Live order state belongs to the executor, which may use Postgres/SQLite.

## Alternatives considered

- **PostgreSQL/TimescaleDB:** strong, but adds a service to operate and makes "exact same
  inputs" a discipline rather than a guarantee.
- **SQLite:** fine for small relational data, weak for columnar analytical scans across years.
- **ArcticDB:** purpose-built for versioned dataframes; a credible future option, but heavier
  than needed now.
