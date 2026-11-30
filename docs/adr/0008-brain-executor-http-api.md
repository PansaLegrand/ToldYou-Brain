# ADR-0008: Expose an HTTP JSON API between ToldYou-Brain and ToldYou-Executor

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

`ToldYou-Brain` and the future Interactive Brokers execution daemon (`ToldYou-Executor`) live in
separate repositories and may run as separate processes or containers, potentially written in
different languages (e.g. Python brain + Python or Go executor). File drops work on one host,
while message brokers add operational infrastructure before we need streaming ticks.

## Decision

In addition to CLI output (`toldyou decide`), Phase 6 will expose a lightweight, stateless-compute
HTTP JSON API (`toldyou serve`, backed by FastAPI + Uvicorn) plus exported JSON Schemas
(`toldyou schema export`):

- `GET /v1/health`: loaded profile name/version/fingerprint, latest snapshot ID, and whether the
  snapshot covers the most recent completed NYSE session.
- `POST /v1/decisions`: accepts an `AccountSnapshot` payload from the executor, verifies data
  freshness and position reconciliation (failing closed with HTTP 409/422 on mismatch or stale
  data), runs `engine.decide()`, writes an immutable audit log, and returns deterministic
  `OrderIntent[]`.
- `GET /v1/decisions/{run_id}`: returns a previously computed decision so executor network retries
  are idempotent.

## Consequences

- Zero message-broker infrastructure required; standard HTTP + Bearer token works locally or across
  containers/hosts.
- Exported JSON Schemas/OpenAPI let a Go, Java, or Python executor validate or generate strict
  client types from `contracts/`.
- `engine.decide()` stays 100% pure: HTTP handlers live in `live/` (Layer 7) and delegate all
  trading logic to Layer 6.

## Alternatives considered

- **Shared database table:** couples two repositories to one schema and bypasses explicit contract
  versioning.
- **Redis Streams / NATS first:** useful for intraday streaming, unnecessary overhead for once-daily
  post-close decision handoffs.
