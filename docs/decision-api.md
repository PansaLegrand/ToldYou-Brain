# Phase 6 Upgrade Blueprint: HTTP Decision API & `ToldYou-Broker` Integration

This document specifies how `ToldYou-Brain` upgrades from single-shot CLI output (`toldyou decide`)
to a versioned, fail-closed **HTTP/JSON Decision Service (`toldyou serve`)** consumed by the
companion Interactive Brokers execution repository, **`ToldYou-Broker`**.

See [ADR-0001](adr/0001-brain-executor-split.md) and [ADR-0008](adr/0008-brain-executor-http-api.md)
for architectural context.

---

## 1. Why this upgrade matters (and what changes in `contracts/`)

During Phases 0–5, `toldyou decide` wrote `OrderIntent[]` to a local file. Building the companion
`ToldYou-Broker` execution architecture exposed **three real-money requirements** that Contract
Schema **`v0.2`** solves cleanly:

1. **Ratcheting resting GTC stops on zero-trade days (`target_stops`):**
   - On many sessions, `engine.decide()` emits **zero** `BUY` or `SELL` intents, yet an open
     `RUNNER` or `SCALED_OUT` position's trailing catastrophe stop (`PositionRecord.current_stop`)
     moves upward and `sessions_held` increments.
   - `DecisionResponse` (`v0.2`) exports explicit `target_stops: tuple[StopSyncInstruction, ...]`
     derived from `Decision.surviving_positions` + new `BUY` entries so `ToldYou-Broker` can ratchet
     native server-side GTC `STP` orders upward at Interactive Brokers every evening.
2. **Opening gap-collar reference price (`OrderIntent.reference_price`):**
   - `ToldYou-Broker` routes `BUY` entries as collared opening-auction limit orders (`OPG` `LMT` at
     `reference_price * (1 + max_entry_gap_bps)`) so overnight buyout/earnings gaps cannot blow past
     the `0.6%` risk budget. Including `reference_price` (`session_as_of` unadjusted close) directly
     on `OrderIntent` avoids forcing `ToldYou-Broker` to fetch market data independently.
3. **Stateful account-envelope continuity (`next_equity_high_water_mark`, `breaker_active`, `rerisk_step`):**
   - Returning the updated circuit-breaker state and equity high-water mark explicitly in
     `DecisionResponse` lets `ToldYou-Broker` persist and echo them in tomorrow's `AccountSnapshot`
     without duplicating circuit-breaker math.

---

## 2. Layer boundary & module placement

`engine.decide()` (`Layer 6`) **must remain 100% pure**—no FastAPI, HTTP, socket, or wall-clock
imports may enter `Layer 6` or lower.

| Layer | Module | New / Updated Responsibility |
| --- | --- | --- |
| 1 | `src/toldyou_brain/contracts/models.py` | Bump `CONTRACT_SCHEMA_VERSION = "0.2"`; add `reference_price` to `OrderIntent`, plus `StopSyncInstruction`, `DecisionResponse`, and `HealthResponse` |
| 1 | `src/toldyou_brain/contracts/schema_export.py` | Deterministic JSON Schema + OpenAPI export (`export_json_schemas(out_dir)`) |
| 7 | `src/toldyou_brain/live/server.py` | FastAPI app wrapping `run_live_session()` / `engine.decide()`, Bearer auth (`secrets.compare_digest`), NYSE freshness gate, and idempotent `run_id` lookup |
| 8 | `src/toldyou_brain/validation/parity.py` | Replay helper comparing `ToldYou-Broker` paper execution logs against `run_backtest()` on the same snapshot |
| 9 | `src/toldyou_brain/cli.py` | Add `toldyou schema export` and `toldyou serve` subcommands |

### 2.1 Exact `target_stops` derivation rules (`live/server.py`)

`engine.decide()` already returns `(decision.intents, decision.surviving_positions)`. Assemble
`DecisionResponse.target_stops` (`tuple[StopSyncInstruction, ...]`) deterministically in symbol
order using these exact rules:

1. **Surviving positions (`pos` in `decision.surviving_positions`):**
   - Look up `prev = prev_positions_by_symbol[pos.symbol]`.
   - Enforce monotonic long stop: `effective_stop = max(prev.current_stop, pos.current_stop)`.
   - Set `reason`:
     - `"breakeven_stop"` if `prev.stage == "entered"` and `pos.stage in ("scaled_out", "runner")`
       and `effective_stop >= pos.entry_price`,
     - `"ratchet_stop"` if `effective_stop > prev.current_stop`,
     - `"keep_stop"` if `effective_stop == prev.current_stop`.
   - Emit `StopSyncInstruction(symbol=pos.symbol, sector=pos.sector, target_quantity=pos.quantity, stop_price=effective_stop, stage=pos.stage, sessions_held=pos.sessions_held, highest_close=pos.highest_close, reason=reason)`.
2. **Newly entered positions (`intent` in `decision.intents` where `intent.side == Side.BUY`):**
   - Look up `ref_px = view.latest_bar(intent.symbol, adjusted=False).close` (also stored on
     `intent.reference_price`) and `sector = profile.universe.leaders[intent.symbol]`.
   - Emit `StopSyncInstruction(symbol=intent.symbol, sector=sector, target_quantity=intent.quantity, stop_price=intent.protective_stop, stage=PositionStage.ENTERED, sessions_held=0, highest_close=ref_px, reason="new_entry_stop")`.
3. **Fully exited positions (`prev.symbol` not in `surviving_positions`):**
   - Omit from `target_stops` (the full-exit `SELL` intent in `decision.intents` closes the position
     and cancels its paired GTC stop via `OCA` in `ToldYou-Broker`).

---

## 3. Cross-repo execution order (for incoming developers)

| Order | Repository | Milestone | What to build & verify |
| --- | --- | --- | --- |
| **1** | `ToldYou-Brain` | `6.1` | Upgrade `contracts/models.py` to `v0.2` + `toldyou schema export --out <dir>` |
| **2** | `ToldYou-Brain` | `6.2–6.3` | Build `live/server.py` (`toldyou serve`) + `tests/unit/test_decision_api.py` |
| **3** | `ToldYou-Broker` | `P1–P5` | Implement `storage` → `brain_client` + `safety` → `ibkr` + `reconcile` → `planner` + `execution` → `daemon` (per `ToldYou-Broker/docs/implementation-spec.md`) |
| **4** | Both repos | `6.4` / `P6` | Run 20-session macOS IB Paper soak + `parity` verification (`<= 8 bps` median open slippage) |
| **5** | `ToldYou-Brain` | `5.6` | Add paid survivorship-free `BarProvider` (`validated` grade) before any live `U*` account run |

---

## 4. HTTP endpoints & fail-closed status codes

Default bind address is loopback **`127.0.0.1:8787`**. Every endpoint requires
`Authorization: Bearer <TOLDYOU_BRAIN_API_KEY>` (rejecting startup if `TOLDYOU_BRAIN_API_KEY` is
unset or shorter than 16 characters, unless `--allow-insecure-local` is explicitly passed in dev).

### 3.1 `GET /v1/health`

Returns `200 OK` (`HealthResponse`) when the configured profile and latest snapshot load cleanly,
or `503 Service Unavailable` if no valid snapshot exists in `$TOLDYOU_DATA_DIR`:

- `status`: `"ok"` if `snapshot_last_session >= expected_nyse_session`, else `"degraded"`
- `profile_name`, `profile_version`, `profile_fingerprint`
- `snapshot_id`, `data_quality_grade`, `snapshot_last_session`, `expected_nyse_session`,
  `is_snapshot_fresh`

### 3.2 `POST /v1/ingest`

Triggers an EOD refresh for the server's active profile (equivalent to `toldyou data ingest`),
runs `validate_dataset()`, freezes a content-addressed snapshot, and returns the updated
`HealthResponse`.

- `200 OK`: Snapshot created or already current for `expected_nyse_session`.
- `422 Unprocessable Entity`: Data quality gate rejected vendor output (missing session, bad bar,
  unexplained jump). Existing `latest` pointer remains untouched.

### 3.3 `POST /v1/decisions`

Accepts `AccountSnapshot` (`application/json`) and executes a fail-closed post-close pass:

1. **Schema & non-float check (`422`):** Reject malformed JSON, unknown fields, naive datetimes, or
   binary floats.
2. **NYSE snapshot freshness check (`422`):** Compute `expected_nyse_session` from `XNYS` calendar;
   if `snapshot.last_session < expected_nyse_session`, refuse to emit stale orders (`fail-closed`).
3. **Account reconciliation checks (`409 Conflict`):**
   - `account.open_order_symbols` is non-empty (unexpected working entry/exit orders at IB).
   - Any held symbol in `account.positions` is outside `profile.universe.leaders`.
   - `account.as_of > snapshot.last_session`.
4. **Idempotency check:** Compute deterministic request digest over
   `(session_as_of, profile_fingerprint, snapshot_id, canonical_account_json)`:
   - If `runs/{run_id}/decision_response.json` already exists with the **same** request digest,
     return the stored `DecisionResponse` byte-for-byte (`200 OK`).
   - If `runs/{run_id}` exists for that session with a **different** `AccountSnapshot` (unless an
     explicit `X-Idempotency-Epoch` header increments after manual reconciliation), return
     `409 Conflict` to prevent accidental double-sizing.
5. **Single-session turnover sanity guard (`422`):** If gross `BUY + SELL` notional exceeds
   `max_single_session_turnover_pct` (default `0.85` of equity), refuse to emit intents and log an
   anomaly audit record.
6. **Persist & return (`200 OK`):** Write `account_input.json`, `decision_response.json`, and
   `audit.json` atomically to `$TOLDYOU_DATA_DIR/runs/{run_id}/` and return `DecisionResponse`.

### 3.4 `GET /v1/decisions/{run_id}`

Returns the persisted `DecisionResponse` (`200 OK`) or `404 Not Found`, allowing `ToldYou-Broker`
to recover cleanly from network timeouts without re-POSTing.

---

## 5. How we will test Phase 6 (and what to expect)

### 5.1 Automated CI tests (`tests/unit/test_decision_api.py` & `test_schema_export.py`)

Using FastAPI/Starlette `TestClient` against synthetic frozen snapshots (zero network or broker
needed):

| Test Case | Expected Result |
| --- | --- |
| Missing / wrong Bearer token, or startup with empty `TOLDYOU_BRAIN_API_KEY` | `401 Unauthorized` / `StartupError` |
| Snapshot 1 session behind latest completed `XNYS` close | `422` stale-snapshot error; zero audit intents emitted |
| `AccountSnapshot.open_order_symbols = ("AAPL",)` | `409 Conflict` (`ReconciliationError`) |
| `AccountSnapshot` holding `"TSLA"` outside `core70-wise` universe | `409 Conflict` (`ReconciliationError`) |
| Quiet session where `NVDA` stays open and trailing stop rises `$135 -> $138.40` | `200 OK`: `intents == []`, `target_stops` contains `NVDA @ "138.40"` |
| Two identical `POST /v1/decisions` calls (simulated network retry) | Identical `200 OK` `DecisionResponse` and `intent_id`s; single audit write |
| Same session `POST /v1/decisions` with mutated cash/positions | `409 Conflict` idempotency collision |
| `toldyou schema export` output loaded by `ToldYou-Broker` `contracts` | 100% bidirectional JSON validation agreement |

### 5.2 End-to-end macOS Paper Soak (with `ToldYou-Broker`)

Once Phase 6 here and Phases 1–5 in `ToldYou-Broker` are green:

1. Start `uv run toldyou serve --profile profiles/core70-wise.toml` on `127.0.0.1:8787`.
2. Start macOS **IB Gateway** on port `4002` (`DU*` paper account).
3. Run `uv run toldyou-broker doctor --config configs/paper-mac.toml` and
   `uv run toldyou-broker cycle --config configs/paper-mac.toml --dry-run`.
4. Run 20 consecutive NYSE paper sessions and verify **≤ 8 bps** median opening fill drift and
   **≤ 0.50%** cumulative equity tracking error against `toldyou backtest` replay before considering
   live capital.
