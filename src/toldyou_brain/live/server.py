"""Layer 7: FastAPI HTTP Decision Service consumed by ToldYou-Broker (docs/decision-api.md)."""

import os
import secrets
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from toldyou_brain import __version__
from toldyou_brain.config import Profile, fingerprint
from toldyou_brain.contracts import AccountSnapshot, HealthResponse
from toldyou_brain.core import DataQualityError, ReconciliationError, ToldYouError
from toldyou_brain.data import expected_completed_nyse_session, load_snapshot
from toldyou_brain.live import (
    DecisionNotFoundError,
    IdempotencyConflictError,
    StaleSnapshotError,
    StartupAuthError,
    TurnoverLimitError,
    execute_live_decision,
    ingest_profiles_snapshot,
    load_persisted_decision,
)

_MIN_API_KEY_LEN = 16


class IngestRequest(BaseModel):
    """Optional overrides for ``POST /v1/ingest``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    end_session: date | None = None
    sessions: int | None = Field(default=None, ge=10, le=5000)
    alias: str | None = None


def _default_clock() -> datetime:
    return datetime.now(tz=UTC)


def _resolve_api_key(explicit_key: str | None, allow_insecure_local: bool) -> str | None:
    key = explicit_key if explicit_key is not None else os.environ.get("TOLDYOU_BRAIN_API_KEY")
    if allow_insecure_local and not key:
        return None
    if not key or len(key) < _MIN_API_KEY_LEN:
        raise StartupAuthError(
            f"TOLDYOU_BRAIN_API_KEY must be set to at least {_MIN_API_KEY_LEN} characters "
            "(or pass --allow-insecure-local for local development only)"
        )
    return key


def create_decision_app(
    profile: Profile,
    data_dir: Path,
    snapshot_id: str | None = None,
    api_key: str | None = None,
    allow_insecure_local: bool = False,
    provider_name: str = "yfinance",
    csv_dir: Path | None = None,
    max_turnover_pct: Decimal = Decimal("0.85"),
    clock: Callable[[], datetime] = _default_clock,
) -> FastAPI:
    """Build the fail-closed ToldYou-Brain HTTP Decision API."""
    expected_token = _resolve_api_key(api_key, allow_insecure_local)

    app = FastAPI(
        title="ToldYou-Brain Decision API",
        version=__version__,
        docs_url=None,
        redoc_url=None,
    )

    def _require_auth(
        authorization: Annotated[str | None, Header()] = None,
    ) -> None:
        if expected_token is None:
            return
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing Bearer token",
            )
        provided = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8")):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid Bearer token",
            )

    def _build_health(pinned_snapshot: str | None) -> HealthResponse:
        try:
            snap = load_snapshot(data_dir, snapshot_id=pinned_snapshot)
        except ToldYouError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"no valid market snapshot available: {exc}",
            ) from exc

        now_utc = clock()
        expected_sess = expected_completed_nyse_session(now_utc)
        last_sess = snap.manifest.summary.last_session
        fresh = last_sess >= expected_sess
        return HealthResponse(
            status="ok" if fresh else "degraded",
            service_version=__version__,
            profile_name=profile.profile.name,
            profile_version=profile.profile.version,
            profile_fingerprint=fingerprint(profile),
            snapshot_id=snap.manifest.snapshot_id,
            data_quality_grade=snap.manifest.quality_grade,
            snapshot_last_session=last_sess,
            expected_nyse_session=expected_sess,
            is_snapshot_fresh=fresh,
        )

    @app.get("/v1/health", dependencies=[Depends(_require_auth)])
    def get_health() -> JSONResponse:
        health = _build_health(snapshot_id)
        return JSONResponse(content=health.model_dump(mode="json"))

    @app.post("/v1/ingest", dependencies=[Depends(_require_auth)])
    async def post_ingest(request: Request) -> JSONResponse:
        raw_body = await request.body()
        try:
            req = IngestRequest.model_validate_json(raw_body) if raw_body else IngestRequest()
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        raw_end = req.end_session or expected_completed_nyse_session(clock())
        try:
            manifest, _ = ingest_profiles_snapshot(
                profiles=[profile],
                data_dir=data_dir,
                provider_name=provider_name,
                csv_dir=csv_dir,
                raw_end=raw_end,
                sessions=req.sessions,
                alias=req.alias,
            )
        except (DataQualityError, ToldYouError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        health = _build_health(manifest.snapshot_id)
        return JSONResponse(content=health.model_dump(mode="json"))

    @app.post("/v1/decisions", dependencies=[Depends(_require_auth)])
    async def post_decisions(
        request: Request,
        x_idempotency_epoch: Annotated[int, Header()] = 0,
    ) -> JSONResponse:
        if x_idempotency_epoch < 0:
            raise HTTPException(
                status_code=422,
                detail="X-Idempotency-Epoch must be >= 0",
            )

        raw_body = await request.body()
        try:
            # Parse JSON with parse_float=Decimal ONLY for strings? No: raw float literals on the
            # wire must be rejected per Contract v0.2! json.loads preserves float vs str types.
            parsed_json = _loads_preserving_types(raw_body)
            account = AccountSnapshot.model_validate(parsed_json)
        except (ValueError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        try:
            snap = load_snapshot(data_dir, snapshot_id=snapshot_id)
        except ToldYouError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"no valid market snapshot available: {exc}",
            ) from exc

        expected_sess = expected_completed_nyse_session(clock())
        try:
            out = execute_live_decision(
                snapshot=snap,
                profile=profile,
                account=account,
                data_dir=data_dir,
                expected_session=expected_sess,
                max_turnover_pct=max_turnover_pct,
                idempotency_epoch=x_idempotency_epoch,
                enforce_idempotency=True,
            )
        except (ReconciliationError, IdempotencyConflictError) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except (StaleSnapshotError, TurnoverLimitError, DataQualityError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return JSONResponse(content=out.response.model_dump(mode="json"))

    @app.get("/v1/decisions/{run_id}", dependencies=[Depends(_require_auth)])
    def get_decision(run_id: str) -> JSONResponse:
        try:
            resp = load_persisted_decision(data_dir, run_id)
        except DecisionNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        return JSONResponse(content=resp.model_dump(mode="json"))

    return app


def _loads_preserving_types(raw_body: bytes) -> object:
    import json

    if not raw_body:
        raise ValueError("request body must not be empty")
    return json.loads(raw_body.decode("utf-8"))


__all__ = ["IngestRequest", "create_decision_app"]
