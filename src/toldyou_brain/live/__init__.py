"""Layer 7: single-session live/paper runner producing auditable order intents."""

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from toldyou_brain.config import Profile, fingerprint
from toldyou_brain.contracts import AccountSnapshot
from toldyou_brain.core import ReconciliationError
from toldyou_brain.data import LoadedSnapshot, MarketHistory
from toldyou_brain.engine import Decision, decide


class LiveRunOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_dir: Path
    intents_path: Path
    audit_path: Path
    decision: Decision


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
                "cash": profile.backtest.initial_cash,
                "equity_high_water_mark": profile.backtest.initial_cash,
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


def run_live_session(
    snapshot: LoadedSnapshot,
    profile: Profile,
    data_dir: Path,
    account_path: Path | None = None,
) -> LiveRunOutput:
    """Run one fail-closed post-close decision pass on ``snapshot`` and persist intents + audit."""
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
    account = load_or_init_account(account_path, profile, latest_session.isoformat())
    if account.as_of > latest_session:
        raise ReconciliationError(
            f"account snapshot as_of ({account.as_of}) is newer than market data ({latest_session})"
        )

    run_id = f"live-{profile.profile.name}-{latest_session.isoformat()}"
    view = history.view(as_of=latest_session)
    decision = decide(view=view, account=account, profile=profile, run_id=run_id)

    run_dir = data_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    intents_path = run_dir / "intents.json"
    audit_path = run_dir / "audit.json"

    intents_payload = [intent.model_dump(mode="json") for intent in decision.intents]
    intents_path.write_text(json.dumps(intents_payload, indent=2) + "\n", encoding="utf-8")

    audit_payload = {
        "generated_at_utc": datetime.now(tz=UTC).isoformat(),
        "profile": {
            "name": profile.profile.name,
            "version": profile.profile.version,
            "fingerprint": fingerprint(profile),
        },
        "snapshot": snapshot.manifest.model_dump(mode="json"),
        "account": account.model_dump(mode="json"),
        "decision": decision.model_dump(mode="json"),
    }
    audit_path.write_text(json.dumps(audit_payload, indent=2) + "\n", encoding="utf-8")

    return LiveRunOutput(
        run_dir=run_dir,
        intents_path=intents_path,
        audit_path=audit_path,
        decision=decision,
    )


__all__ = ["LiveRunOutput", "load_or_init_account", "run_live_session"]
