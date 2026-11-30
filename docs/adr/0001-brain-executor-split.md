# ADR-0001: Separate the brain from the executor

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

The system must research strategies, decide trades daily, and place orders through
Interactive Brokers. Broker connectivity has its own failure modes (gateway restarts,
2FA re-authentication, reconnects, partial fills) that have nothing to do with strategy logic.

## Decision

ToldYou-Brain never connects to a broker. It emits versioned, idempotent, expiring
**order intents** and consumes **account snapshots** from a separate executor service
(future repo). Both sides enforce hard risk limits independently.

## Consequences

- Strategy code is testable without a broker, and the executor can be written in another language.
- The intent and snapshot schemas (`contracts` package) become a public, versioned interface.
  Breaking changes need a schema version bump.
- Live positions have a single source of truth: the executor, reporting the broker's state.

## Alternatives considered

- **One process that decides and trades:** simpler at first, but couples strategy changes
  to broker-session risk and makes the brain untestable offline.
