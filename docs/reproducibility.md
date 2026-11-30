# Reproducibility and operations

"Runs consistently" means two different things, and we design for both:

1. **Reproducible:** the same inputs always produce the same outputs, on any machine, months later.
2. **Reliable:** the live job runs every session, and when anything is wrong it **fails closed**
   (emits no orders) and tells you.

## 1. Reproducible

### Pinned environment

| What | How |
| --- | --- |
| Python version | `.python-version` (3.12), honoured by `uv` |
| Dependencies | `uv.lock`, committed; CI runs `uv sync --locked` |
| Tooling versions | ruff, mypy, pytest pinned in the lock file; pre-commit uses the same via `uv run` |

### Deterministic engine

Enforced rules are listed in [architecture.md §4](architecture.md#4-determinism-rules):
no wall clock, no unseeded randomness, Decimal money, stable tie-breaking, no network in the engine.

### Every input is identified

A run is fully described by its **manifest**:

```json
{
  "run_id": "bt-20261130-core70-1a2b3c",
  "kind": "backtest",
  "code": {"git_sha": "abc1234", "dirty": false, "package_version": "0.1.0"},
  "profile": {"name": "core70", "version": "0.1.0", "fingerprint": "sha256:..."},
  "data": {"snapshot_id": "sha256:...", "quality_grade": "research"},
  "config": {"start": "2008-01-02", "end": "2025-12-31", "slippage_bps": 5, "seed": 42}
}
```

- **Profile fingerprint:** SHA-256 of the canonical, parsed profile. Comments and
  formatting don't change it; any rule change does. `toldyou profile fingerprint <path>`.
- **Snapshot id:** SHA-256 of the snapshot manifest (see [data.md](data.md#2-storage-layout)).
- Runs from a **dirty** git tree are allowed for research but marked as such and can never
  back a validation report.

### Proven by tests

- Golden backtests on small synthetic datasets are part of CI. A behaviour change shows up
  as a diff that must be reviewed and explained.
- Re-running a past live session from its manifest must reproduce identical intents.

## 2. Reliable (live, Phase 6)

### Daily pipeline

Runs once per NYSE session after the close (default 18:30 America/New_York). Each step must
succeed before the next starts; any failure stops the pipeline **without publishing intents**.

```mermaid
flowchart LR
    A["1. Calendar check<br/>(session today?)"] --> B["2. Ingest EOD data"]
    B --> C["3. Quality gate"]
    C --> D["4. Create snapshot"]
    D --> E["5. Load executor<br/>account snapshot"]
    E --> F["6. Reconcile<br/>expected vs actual"]
    F --> G["7. decide()"]
    G --> H["8. Pre-publish risk checks"]
    H --> I["9. Publish intents"]
    I --> J["10. Write audit record<br/>+ notify"]
```

### Principles

- **Idempotent:** `run_id` is derived from profile + session date. Re-running the same session
  produces the same intent IDs, and the executor ignores intent IDs it has already seen.
- **Intents expire** (`valid_until`), so a delayed message cannot execute on the wrong day.
- **Reconcile before deciding:** if the executor's positions disagree with what the brain
  expected (unknown fills, manual trades, missing orders), stop and alert. Never guess.
- **No news is bad news:** a notification is sent on success *and* failure; a missing message
  is itself an alert (a heartbeat check).
- **Holidays and half days** come from the exchange calendar, never hard-coded.

### Scheduling

Start simple and upgrade only when needed:

1. `launchd` (macOS) / `systemd` timer or `cron` on an always-on machine.
2. A small VPS or container with the same command, once paper trading starts.
3. A workflow orchestrator only if the pipeline grows beyond one machine.

The scheduler only calls `toldyou run --profile <name>`. All logic stays in the code, where it
is tested.

### Logging and secrets

- Structured JSON logs (one line per event, with `run_id`) to stdout and the run directory.
- API keys come from environment variables or `.env` (see `.env.example`). Profiles never
  contain secrets and are safe to publish.

## 3. Quality gates for code

| Gate | Runs |
| --- | --- |
| `pre-commit` | ruff lint + format, mypy, fast tests |
| CI on every PR | `uv sync --locked`, ruff, ruff format --check, mypy --strict, pytest with coverage, profile validation, docs consistency tests |
