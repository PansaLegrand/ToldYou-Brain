# ADR-0006: Strategies are versioned profiles, documented as code

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Strategy rules will change often. Without discipline we lose track of which rules produced
which results, why a parameter changed, and what is actually running live.

## Decision

- A strategy is a **profile**: a TOML file in `profiles/`, validated by a strict pydantic schema
  (unknown keys rejected). The profile is the executable source of truth.
- Each profile has a semantic version and two companion documents in `docs/strategy/<name>/`:
  `spec.md` (what each rule is and why), `changelog.md` (what changed, why, evidence).
  Research lives in `docs/experiments/`.
- Every changelog entry records the profile **fingerprint** (hash of the parsed profile).
  CI fails if the profile's version or fingerprint does not match the spec and latest changelog
  entry. Editing a rule without documenting it is therefore impossible to merge.

## Consequences

- Every backtest and live run is traceable to an exact, documented rule set.
- Small parameter changes cost a few minutes of documentation. That is intended.

## Alternatives considered

- **Parameters in Python code:** flexible, but changes hide in diffs and can't be fingerprinted cleanly.
- **Docs without enforcement:** drifts from reality within weeks.
