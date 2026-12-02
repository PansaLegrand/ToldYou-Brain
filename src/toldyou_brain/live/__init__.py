"""Layer 7: live/paper decision runner, target-stop derivation, and snapshot ingestion."""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from math import ceil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config import Profile, fingerprint
from toldyou_brain.contracts import (
    AccountSnapshot,
    DecisionResponse,
    OrderIntent,
    PositionRecord,
    PositionStage,
    StopSyncInstruction,
)
from toldyou_brain.core import (
    ReconciliationError,
    Side,
    Symbol,
    ToldYouError,
)
from toldyou_brain.data import (
    BarProvider,
    CsvDirBarProvider,
    CsvFundamentalsProvider,
    CsvRateProvider,
    FredCsvRateProvider,
    FundamentalsProvider,
    LoadedSnapshot,
    MarketHistory,
    MarketView,
    QualitySummary,
    RateProvider,
    SecEdgarFundamentalsProvider,
    SnapshotManifest,
    SyntheticBarProvider,
    SyntheticFundamentalsProvider,
    SyntheticRateProvider,
    YFinanceBarProvider,
    decision_timestamps_utc,
    nyse_sessions,
    set_snapshot_alias,
    validate_dataset,
    write_snapshot,
)
from toldyou_brain.engine import Decision, decide


class StaleSnapshotError(ToldYouError):
    """Market snapshot does not yet cover the latest completed NYSE session."""


class TurnoverLimitError(ToldYouError):
    """Single-session gross order notional exceeds the sanity ceiling."""


class IdempotencyConflictError(ToldYouError):
    """A decision for this run_id already exists with a different AccountSnapshot."""


class DecisionNotFoundError(ToldYouError):
    """Requested run_id does not exist in the local runs store."""


class StartupAuthError(ToldYouError):
    """Decision API refused to start due to missing or weak Bearer API key."""


class LiveRunOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_dir: Path
    intents_path: Path
    response_path: Path
    audit_path: Path
    decision: Decision
    response: DecisionResponse


def select_providers(
    provider_name: str, data_dir: Path, csv_dir: Path | None = None
) -> tuple[BarProvider, RateProvider, FundamentalsProvider]:
    """Instantiate bar, rate, and fundamentals providers for ``provider_name``."""
    if provider_name == "synthetic":
        return SyntheticBarProvider(), SyntheticRateProvider(), SyntheticFundamentalsProvider()
    if provider_name == "yfinance":
        return (
            YFinanceBarProvider(cache_dir=data_dir / "raw" / "yfinance"),
            FredCsvRateProvider(),
            SecEdgarFundamentalsProvider(cache_dir=data_dir / "raw" / "sec_edgar"),
        )
    if provider_name == "csv":
        if csv_dir is None:
            raise ToldYouError("--csv-dir is required when --provider=csv")
        return (
            CsvDirBarProvider(csv_dir),
            CsvRateProvider(csv_dir),
            CsvFundamentalsProvider(csv_dir),
        )
    raise ToldYouError(f"unsupported provider: {provider_name}")


def latest_completed_nyse_session(anchor: date) -> date:
    recent = nyse_sessions(anchor - timedelta(days=14), anchor)
    return recent[-1] if recent else anchor


def ingest_profiles_snapshot(
    profiles: Sequence[Profile],
    data_dir: Path,
    provider_name: str = "yfinance",
    csv_dir: Path | None = None,
    raw_end: date | None = None,
    sessions: int | None = None,
    alias: str | None = None,
    with_fundamentals: bool = False,
) -> tuple[SnapshotManifest, QualitySummary]:
    """Fetch bars, corporate actions, rates, and optional fundamentals and freeze a snapshot."""
    effective_raw_end = (
        raw_end if raw_end is not None else datetime.now(tz=UTC).date() - timedelta(days=1)
    )
    end_date = latest_completed_nyse_session(effective_raw_end)

    min_sessions = max(
        (sessions or prof.backtest.evaluation_sessions) + prof.warmup_sessions for prof in profiles
    )
    calendar_days = ceil(min_sessions * 1.60) + 20
    start_date = end_date - timedelta(days=calendar_days)

    bar_provider, rate_provider, fund_provider = select_providers(provider_name, data_dir, csv_dir)
    symbols: list[Symbol] = sorted({sym for prof in profiles for sym in prof.required_symbols})
    bars, actions = bar_provider.fetch_bars_and_actions(symbols, start=start_date, end=end_date)
    rates = rate_provider.fetch_rates(
        profiles[0].allocation.cash_yield_series, start=start_date, end=end_date
    )
    fund_symbols: list[Symbol] = sorted(
        {
            sym
            for prof in profiles
            if with_fundamentals or prof.signal.requires_fundamentals
            for sym in prof.required_symbols
        }
    )
    need_fundamentals = bool(fund_symbols)
    fundamentals = (
        fund_provider.fetch_fundamentals(fund_symbols, start=start_date, end=end_date)
        if need_fundamentals
        else []
    )
    providers = [bar_provider.name, rate_provider.name]
    grades = [bar_provider.quality_grade, rate_provider.quality_grade]
    if need_fundamentals:
        providers.append(fund_provider.name)
        grades.append(fund_provider.quality_grade)

    summary = validate_dataset(
        bars=bars,
        rates=rates,
        required_symbols=symbols,
        min_sessions=min_sessions,
        corporate_actions=actions,
        fundamentals=fundamentals,
    )
    manifest = write_snapshot(
        data_dir=data_dir,
        bars=bars,
        rates=rates,
        summary=summary,
        providers=providers,
        grades=grades,
        corporate_actions=actions,
        fundamentals=fundamentals,
    )
    if alias:
        set_snapshot_alias(data_dir, alias, manifest.snapshot_id)
    return manifest, summary


def verify_account_reconciliation(
    account: AccountSnapshot, profile: Profile, latest_session: date
) -> None:
    """Enforce fail-closed account reconciliation invariants against ``profile``."""
    if account.open_order_symbols:
        raise ReconciliationError(
            "cannot emit new intents while executor reports open orders: "
            f"{list(account.open_order_symbols)}"
        )
    unknown = [p.symbol for p in account.positions if p.symbol not in profile.universe.leaders]
    if unknown:
        raise ReconciliationError(
            f"account holds symbols outside profile universe {profile.profile.name!r}: {unknown}"
        )
    if account.as_of > latest_session:
        raise ReconciliationError(
            f"account snapshot as_of ({account.as_of}) is newer than market data ({latest_session})"
        )


def load_or_init_account(
    account_path: Path | None,
    profile: Profile,
    as_of_fallback: str,
) -> AccountSnapshot:
    """Load an executor ``AccountSnapshot`` JSON file, or create a clean paper-starting snapshot."""
    if account_path is None:
        return AccountSnapshot.model_validate(
            {
                "as_of": as_of_fallback,
                "cash": format(profile.backtest.initial_cash, "f"),
                "equity_high_water_mark": format(profile.backtest.initial_cash, "f"),
            }
        )
    raw = account_path.read_text(encoding="utf-8")
    snapshot = AccountSnapshot.model_validate_json(raw)
    if snapshot.open_order_symbols:
        raise ReconciliationError(
            "cannot emit new intents while executor reports open orders: "
            f"{list(snapshot.open_order_symbols)}"
        )
    unknown = [p.symbol for p in snapshot.positions if p.symbol not in profile.universe.leaders]
    if unknown:
        raise ReconciliationError(
            f"account holds symbols outside profile universe {profile.profile.name!r}: {unknown}"
        )
    return snapshot


def derive_target_stops(
    prev_positions: Sequence[PositionRecord],
    decision: Decision,
    view: MarketView,
    profile: Profile,
) -> tuple[StopSyncInstruction, ...]:
    """Derive canonical ``StopSyncInstruction`` targets from ``decision`` (decision-api.md §2.1)."""
    prev_by_sym = {p.symbol: p for p in prev_positions}
    stops_by_sym: dict[Symbol, StopSyncInstruction] = {}

    for pos in decision.surviving_positions:
        prev = prev_by_sym.get(pos.symbol)
        effective_stop = max(prev.current_stop, pos.current_stop) if prev else pos.current_stop
        reason: Literal["keep_stop", "ratchet_stop", "breakeven_stop", "new_entry_stop"]
        if (
            prev is not None
            and prev.stage is PositionStage.ENTERED
            and pos.stage in (PositionStage.SCALED_OUT, PositionStage.RUNNER)
            and effective_stop >= pos.entry_price
        ):
            reason = "breakeven_stop"
        elif prev is not None and effective_stop > prev.current_stop:
            reason = "ratchet_stop"
        else:
            reason = "keep_stop"

        stops_by_sym[pos.symbol] = StopSyncInstruction(
            symbol=pos.symbol,
            sector=pos.sector,
            target_quantity=pos.quantity,
            stop_price=effective_stop,
            stage=pos.stage,
            sessions_held=pos.sessions_held,
            highest_close=pos.highest_close,
            reason=reason,
        )

    for intent in decision.intents:
        if intent.side is Side.BUY and intent.protective_stop is not None:
            raw_bar = view.latest_bar(intent.symbol, adjusted=False)
            ref_px = intent.reference_price or (
                raw_bar.close if raw_bar is not None else intent.protective_stop
            )
            stops_by_sym[intent.symbol] = StopSyncInstruction(
                symbol=intent.symbol,
                sector=profile.universe.leaders[intent.symbol],
                target_quantity=intent.quantity,
                stop_price=intent.protective_stop,
                stage=PositionStage.ENTERED,
                sessions_held=0,
                highest_close=ref_px,
                reason="new_entry_stop",
            )

    return tuple(stops_by_sym[s] for s in sorted(stops_by_sym, key=str))


def _gross_intents_notional(intents: Sequence[OrderIntent], view: MarketView) -> Decimal:
    total = Decimal(0)
    for intent in intents:
        px = intent.reference_price
        if px is None:
            bar = view.latest_bar(intent.symbol, adjusted=False)
            px = bar.close if bar is not None else Decimal(0)
        total += Decimal(intent.quantity) * px
    return total


def _request_digest(
    session: date, profile_fp: str, snapshot_id: str, account: AccountSnapshot
) -> str:
    payload = {
        "session": session.isoformat(),
        "profile_fingerprint": profile_fp,
        "snapshot_id": snapshot_id,
        "account": account.model_dump(mode="json"),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_decision_response(
    snapshot: LoadedSnapshot,
    profile: Profile,
    account: AccountSnapshot,
    decision: Decision,
    view: MarketView,
) -> DecisionResponse:
    """Assemble a ``DecisionResponse`` envelope from a pure ``Decision``."""
    session = date.fromisoformat(decision.session_as_of)
    created_at, valid_until = decision_timestamps_utc(session)
    target_stops = derive_target_stops(account.positions, decision, view, profile)
    return DecisionResponse(
        run_id=decision.run_id,
        session_as_of=session,
        created_at=created_at,
        valid_until=valid_until,
        profile_name=profile.profile.name,
        profile_version=profile.profile.version,
        profile_fingerprint=fingerprint(profile),
        snapshot_id=snapshot.manifest.snapshot_id,
        data_quality_grade=snapshot.manifest.quality_grade,
        regime_bullish=decision.regime_bullish,
        equity=decision.equity.quantize(Decimal("0.01")),
        cash=decision.cash.quantize(Decimal("0.01")),
        next_equity_high_water_mark=decision.breaker.equity_high_water_mark.quantize(
            Decimal("0.01")
        ),
        breaker_active=decision.breaker.breaker_active,
        rerisk_step=decision.breaker.rerisk_step,
        exposure_cap=decision.breaker.exposure_cap,
        intents=decision.intents,
        target_stops=target_stops,
        notes=decision.notes,
    )


def execute_live_decision(
    snapshot: LoadedSnapshot,
    profile: Profile,
    account: AccountSnapshot,
    data_dir: Path,
    expected_session: date | None = None,
    max_turnover_pct: Decimal = Decimal("0.85"),
    idempotency_epoch: int = 0,
    enforce_idempotency: bool = True,
) -> LiveRunOutput:
    """Validate freshness & reconciliation, enforce idempotency & turnover cap, and persist run."""
    if profile.signal.requires_fundamentals and not snapshot.fundamentals:
        raise ReconciliationError(
            f"profile {profile.profile.name!r} requires point-in-time fundamentals, "
            f"but snapshot {snapshot.manifest.snapshot_id!r} contains none"
        )
    history = MarketHistory(
        snapshot.bars, snapshot.rates, snapshot.corporate_actions, snapshot.fundamentals
    )
    if not history.sessions:
        raise ReconciliationError("snapshot contains no trading sessions")

    latest_session = history.sessions[-1]
    if expected_session is not None and latest_session < expected_session:
        raise StaleSnapshotError(
            f"snapshot {snapshot.manifest.snapshot_id} ends at {latest_session}, "
            f"behind expected completed NYSE session {expected_session}"
        )

    verify_account_reconciliation(account, profile, latest_session)

    prof_fp = fingerprint(profile)
    req_digest = _request_digest(latest_session, prof_fp, snapshot.manifest.snapshot_id, account)
    suffix = f"-e{idempotency_epoch}" if idempotency_epoch > 0 else ""
    run_id = f"live-{profile.profile.name}-{latest_session.isoformat()}{suffix}"

    run_dir = data_dir / "runs" / run_id
    intents_path = run_dir / "intents.json"
    response_path = run_dir / "decision_response.json"
    audit_path = run_dir / "audit.json"

    if enforce_idempotency and response_path.exists() and audit_path.exists():
        stored_audit = json.loads(audit_path.read_text(encoding="utf-8"))
        if stored_audit.get("request_digest") == req_digest:
            stored_resp = DecisionResponse.model_validate_json(
                response_path.read_text(encoding="utf-8")
            )
            stored_dec = Decision.model_validate(stored_audit["decision"])
            return LiveRunOutput(
                run_dir=run_dir,
                intents_path=intents_path,
                response_path=response_path,
                audit_path=audit_path,
                decision=stored_dec,
                response=stored_resp,
            )
        raise IdempotencyConflictError(
            f"run_id {run_id!r} already exists with a different AccountSnapshot; "
            "increment X-Idempotency-Epoch only after intentional manual reconciliation"
        )

    view = history.view(as_of=latest_session)
    decision = decide(view=view, account=account, profile=profile, run_id=run_id)

    if decision.equity > 0:
        gross_notional = _gross_intents_notional(decision.intents, view)
        turnover_ratio = gross_notional / decision.equity
        if turnover_ratio > max_turnover_pct:
            raise TurnoverLimitError(
                f"single-session turnover {turnover_ratio:.2%} exceeds sanity cap "
                f"{max_turnover_pct:.2%}"
            )

    response = build_decision_response(snapshot, profile, account, decision, view)

    run_dir.mkdir(parents=True, exist_ok=True)
    intents_payload = [intent.model_dump(mode="json") for intent in decision.intents]
    intents_path.write_text(json.dumps(intents_payload, indent=2) + "\n", encoding="utf-8")
    response_path.write_text(response.model_dump_json(indent=2) + "\n", encoding="utf-8")

    audit_payload = {
        "generated_at_utc": datetime.now(tz=UTC).isoformat(),
        "request_digest": req_digest,
        "profile": {
            "name": profile.profile.name,
            "version": profile.profile.version,
            "fingerprint": prof_fp,
        },
        "snapshot": snapshot.manifest.model_dump(mode="json"),
        "account": account.model_dump(mode="json"),
        "decision": decision.model_dump(mode="json"),
    }
    audit_path.write_text(json.dumps(audit_payload, indent=2) + "\n", encoding="utf-8")

    return LiveRunOutput(
        run_dir=run_dir,
        intents_path=intents_path,
        response_path=response_path,
        audit_path=audit_path,
        decision=decision,
        response=response,
    )


def load_persisted_decision(data_dir: Path, run_id: str) -> DecisionResponse:
    """Load a previously persisted ``DecisionResponse`` by ``run_id``."""
    safe_name = Path(run_id).name
    if safe_name != run_id or ".." in run_id:
        raise DecisionNotFoundError(f"invalid run_id: {run_id!r}")
    response_path = data_dir / "runs" / safe_name / "decision_response.json"
    if not response_path.exists():
        raise DecisionNotFoundError(f"decision {run_id!r} not found")
    return DecisionResponse.model_validate_json(response_path.read_text(encoding="utf-8"))


def run_live_session(
    snapshot: LoadedSnapshot,
    profile: Profile,
    data_dir: Path,
    account_path: Path | None = None,
) -> LiveRunOutput:
    """CLI-oriented single-session runner wrapping ``execute_live_decision``."""
    history = MarketHistory(
        snapshot.bars, snapshot.rates, snapshot.corporate_actions, snapshot.fundamentals
    )
    fallback_as_of = history.sessions[-1].isoformat() if history.sessions else "1970-01-01"
    account = load_or_init_account(account_path, profile, fallback_as_of)
    return execute_live_decision(
        snapshot=snapshot,
        profile=profile,
        account=account,
        data_dir=data_dir,
        enforce_idempotency=False,
    )


__all__ = [
    "DecisionNotFoundError",
    "IdempotencyConflictError",
    "LiveRunOutput",
    "StaleSnapshotError",
    "StartupAuthError",
    "TurnoverLimitError",
    "build_decision_response",
    "derive_target_stops",
    "execute_live_decision",
    "ingest_profiles_snapshot",
    "latest_completed_nyse_session",
    "load_or_init_account",
    "load_persisted_decision",
    "run_live_session",
    "select_providers",
    "verify_account_reconciliation",
]
