"""Phase 6 tests: Contract v0.2, schema export, target_stops, and FastAPI Decision API."""

import asyncio
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from toldyou_brain.cli import main
from toldyou_brain.config import load_profile
from toldyou_brain.contracts import (
    AccountSnapshot,
    DecisionResponse,
    HealthResponse,
    IntentReason,
    OrderIntent,
    OrderType,
    PositionRecord,
    PositionStage,
)
from toldyou_brain.core import Side, parse_symbol
from toldyou_brain.data import MarketHistory, expected_completed_nyse_session
from toldyou_brain.engine import Decision
from toldyou_brain.live import StartupAuthError, derive_target_stops
from toldyou_brain.live.server import create_decision_app
from toldyou_brain.risk import BreakerDecision

REPO_ROOT = Path(__file__).resolve().parents[2]
WISE_PATH = REPO_ROOT / "profiles" / "core70-wise.toml"
WISE_PROFILE = load_profile(WISE_PATH)
API_KEY = "test-secret-bearer-token-32-chars!"
AUTH_HEADERS = {"Authorization": f"Bearer {API_KEY}"}


class _AsgiClient:
    """Synchronous test wrapper around ``httpx.ASGITransport`` (zero deprecation warnings)."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def _req(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        async def _run() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(_run())

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self._req("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self._req("POST", path, **kwargs)


def test_expected_completed_nyse_session_intraday_postclose_and_early_close() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        expected_completed_nyse_session(datetime(2026, 11, 25, 18, 0))  # noqa: DTZ001

    # Wednesday 2026-11-25 at 18:00 UTC (13:00 ET, market still open) -> Tuesday 2026-11-24.
    assert expected_completed_nyse_session(datetime(2026, 11, 25, 18, 0, tzinfo=UTC)) == date(
        2026, 11, 24
    )
    # Wednesday 2026-11-25 at 21:30 UTC (16:30 ET, 30m after close) -> Wednesday 2026-11-25.
    assert expected_completed_nyse_session(datetime(2026, 11, 25, 21, 30, tzinfo=UTC)) == date(
        2026, 11, 25
    )
    # Thanksgiving Thursday 2026-11-26 (closed) -> still Wednesday 2026-11-25.
    assert expected_completed_nyse_session(datetime(2026, 11, 26, 22, 0, tzinfo=UTC)) == date(
        2026, 11, 25
    )
    # Black Friday 2026-11-27 (13:00 ET = 18:00 UTC early close) at 18:20 UTC -> Friday 2026-11-27!
    assert expected_completed_nyse_session(datetime(2026, 11, 27, 18, 20, tzinfo=UTC)) == date(
        2026, 11, 27
    )


def test_derive_target_stops_all_reasons() -> None:
    t0 = datetime(2026, 11, 27, 21, 30, tzinfo=UTC)
    t1 = datetime(2026, 11, 30, 21, 0, tzinfo=UTC)

    prev = [
        # 1. AAPL advances ENTERED -> SCALED_OUT with stop >= entry_price -> breakeven_stop
        PositionRecord(
            symbol=parse_symbol("AAPL"),
            sector="technology",
            quantity=50,
            entry_price=Decimal("200.00"),
            entry_session=date(2026, 11, 1),
            initial_stop=Decimal("185.00"),
            current_stop=Decimal("185.00"),
            stage=PositionStage.ENTERED,
            sessions_held=10,
            highest_close=Decimal("220.00"),
        ),
        # 2. MSFT stays SCALED_OUT and current_stop rises 390 -> 405 -> ratchet_stop
        PositionRecord(
            symbol=parse_symbol("MSFT"),
            sector="technology",
            quantity=25,
            entry_price=Decimal("380.00"),
            entry_session=date(2026, 10, 15),
            initial_stop=Decimal("355.00"),
            current_stop=Decimal("390.00"),
            stage=PositionStage.SCALED_OUT,
            sessions_held=20,
            highest_close=Decimal("430.00"),
        ),
        # 3. JPM stop unchanged (and lower proposal clamped up to 210) -> keep_stop
        PositionRecord(
            symbol=parse_symbol("JPM"),
            sector="financials",
            quantity=30,
            entry_price=Decimal("220.00"),
            entry_session=date(2026, 11, 10),
            initial_stop=Decimal("210.00"),
            current_stop=Decimal("210.00"),
            stage=PositionStage.ENTERED,
            sessions_held=5,
            highest_close=Decimal("225.00"),
        ),
    ]
    surviving = (
        prev[0].model_copy(
            update={
                "quantity": 40,
                "current_stop": Decimal("200.00"),
                "stage": PositionStage.SCALED_OUT,
            }
        ),
        prev[1].model_copy(update={"current_stop": Decimal("405.00")}),
        prev[2].model_copy(update={"current_stop": Decimal("208.00")}),
    )
    buy_nvda = OrderIntent(
        intent_id="run-NVDA-001",
        run_id="run",
        session=date(2026, 11, 27),
        created_at=t0,
        valid_until=t1,
        symbol=parse_symbol("NVDA"),
        side=Side.BUY,
        quantity=60,
        order_type=OrderType.MARKET,
        reference_price=Decimal("140.00"),
        protective_stop=Decimal("128.00"),
        reason=IntentReason.ENTRY,
        rationale="entry",
        strategy="core70-wise/trend-momentum",
    )
    decision = Decision(
        run_id="run",
        session_as_of="2026-11-27",
        equity=Decimal("100000"),
        cash=Decimal("40000"),
        regime_bullish=True,
        breaker=BreakerDecision(
            equity_high_water_mark=Decimal("100000"),
            drawdown=Decimal(0),
            breaker_active=False,
            rerisk_step=0,
            exposure_cap=Decimal("0.70"),
            note="ok",
        ),
        intents=(buy_nvda,),
        surviving_positions=surviving,
        notes=("ok",),
    )
    view = MarketHistory([], []).view(date(2026, 11, 27))
    stops = {s.symbol: s for s in derive_target_stops(prev, decision, view, WISE_PROFILE)}

    assert stops[parse_symbol("AAPL")].reason == "breakeven_stop"
    assert stops[parse_symbol("AAPL")].target_quantity == 40
    assert stops[parse_symbol("MSFT")].reason == "ratchet_stop"
    assert stops[parse_symbol("MSFT")].stop_price == Decimal("405.00")
    assert stops[parse_symbol("JPM")].reason == "keep_stop"
    assert stops[parse_symbol("JPM")].stop_price == Decimal("210.00")
    assert stops[parse_symbol("NVDA")].reason == "new_entry_stop"
    assert stops[parse_symbol("NVDA")].stop_price == Decimal("128.00")


def test_decision_api_auth_ingest_freshness_reconciliation_and_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TOLDYOU_BRAIN_API_KEY", raising=False)
    with pytest.raises(StartupAuthError, match="at least 16"):
        create_decision_app(WISE_PROFILE, tmp_path / "empty", api_key="too-short")

    # CLI `serve` also fails closed cleanly without TOLDYOU_BRAIN_API_KEY.
    assert main(["serve", "--profile", str(WISE_PATH), "--data-dir", str(tmp_path / "empty")]) == 1

    # Local dev insecure mode works without header when explicitly enabled.
    insecure_app = create_decision_app(WISE_PROFILE, tmp_path / "empty", allow_insecure_local=True)
    assert _AsgiClient(insecure_app).get("/v1/health").status_code == 503

    current_time = [datetime(2026, 11, 27, 21, 30, tzinfo=UTC)]
    data_dir = tmp_path / "api_store"
    app = create_decision_app(
        profile=WISE_PROFILE,
        data_dir=data_dir,
        api_key=API_KEY,
        provider_name="synthetic",
        clock=lambda: current_time[0],
    )
    client = _AsgiClient(app)

    # 1. Auth gates (missing / wrong token -> 401).
    assert client.get("/v1/health").status_code == 401
    assert (
        client.get("/v1/health", headers={"Authorization": "Bearer wrong-token-value"}).status_code
        == 401
    )

    # 2. Empty store -> 503 before ingest.
    assert client.get("/v1/health", headers=AUTH_HEADERS).status_code == 503
    clean_account = {
        "schema_version": "0.2",
        "as_of": "2026-11-27",
        "cash": "100000.00",
        "equity_high_water_mark": "100000.00",
    }
    assert client.post("/v1/decisions", json=clean_account, headers=AUTH_HEADERS).status_code == 503

    # 3. POST /v1/ingest populates synthetic snapshot ending Friday 2026-11-27.
    ing_bad = client.post("/v1/ingest", content=b"{bad", headers=AUTH_HEADERS)
    assert ing_bad.status_code == 422

    ing_res = client.post(
        "/v1/ingest",
        json={"end_session": "2026-11-27", "sessions": 60, "alias": "api-bench"},
        headers=AUTH_HEADERS,
    )
    assert ing_res.status_code == 200
    health = HealthResponse.model_validate(ing_res.json())
    assert health.status == "ok"
    assert health.is_snapshot_fresh is True
    assert health.snapshot_last_session == date(2026, 11, 27)

    # 4. Wire & reconciliation rejections (float -> 422, open orders -> 409, unknown sym -> 409).
    float_payload = {
        "as_of": "2026-11-27",
        "cash": 100000.5,
        "equity_high_water_mark": "100000.00",
    }
    assert client.post("/v1/decisions", json=float_payload, headers=AUTH_HEADERS).status_code == 422
    assert client.post("/v1/decisions", content=b"", headers=AUTH_HEADERS).status_code == 422
    assert (
        client.post(
            "/v1/decisions",
            json=clean_account,
            headers={**AUTH_HEADERS, "X-Idempotency-Epoch": "-1"},
        ).status_code
        == 422
    )

    open_ord_payload = {**clean_account, "open_order_symbols": ["AAPL"]}
    assert (
        client.post("/v1/decisions", json=open_ord_payload, headers=AUTH_HEADERS).status_code == 409
    )

    unknown_pos_payload = {
        **clean_account,
        "positions": [
            {
                "symbol": "TSLA",
                "sector": "auto",
                "quantity": 10,
                "entry_price": "250.00",
                "entry_session": "2026-11-01",
                "initial_stop": "220.00",
                "current_stop": "220.00",
                "sessions_held": 5,
                "highest_close": "260.00",
            }
        ],
    }
    assert (
        client.post("/v1/decisions", json=unknown_pos_payload, headers=AUTH_HEADERS).status_code
        == 409
    )

    future_acct = {**clean_account, "as_of": "2026-12-05"}
    assert client.post("/v1/decisions", json=future_acct, headers=AUTH_HEADERS).status_code == 409

    # 5. Happy-path POST /v1/decisions + idempotent retry + conflict + epoch bump + GET lookup.
    dec1 = client.post("/v1/decisions", json=clean_account, headers=AUTH_HEADERS)
    assert dec1.status_code == 200
    resp1 = DecisionResponse.model_validate(dec1.json())
    assert resp1.schema_version == "0.2"
    assert resp1.session_as_of == date(2026, 11, 27)
    assert all(i.reference_price is not None for i in resp1.intents)

    # Identical retry returns exact same payload without error.
    dec2 = client.post("/v1/decisions", json=clean_account, headers=AUTH_HEADERS)
    assert dec2.status_code == 200
    assert dec2.json() == dec1.json()

    # Mutated account on same session without epoch bump -> 409 Conflict!
    mutated = {**clean_account, "cash": "95000.00"}
    assert client.post("/v1/decisions", json=mutated, headers=AUTH_HEADERS).status_code == 409

    # Explicit epoch bump (X-Idempotency-Epoch: 1) after manual reconciliation -> 200 OK!
    dec_e1 = client.post(
        "/v1/decisions",
        json=mutated,
        headers={**AUTH_HEADERS, "X-Idempotency-Epoch": "1"},
    )
    assert dec_e1.status_code == 200
    assert dec_e1.json()["run_id"].endswith("-e1")

    # GET /v1/decisions/{run_id} lookup + 404 on unknown.
    lookup = client.get(f"/v1/decisions/{resp1.run_id}", headers=AUTH_HEADERS)
    assert lookup.status_code == 200
    assert lookup.json() == dec1.json()
    assert client.get("/v1/decisions/nonexistent-run", headers=AUTH_HEADERS).status_code == 404

    # 6. Stale snapshot check: advance clock past Monday 2026-11-30 NYSE close -> 422!
    current_time[0] = datetime(2026, 11, 30, 21, 30, tzinfo=UTC)
    degraded = HealthResponse.model_validate(client.get("/v1/health", headers=AUTH_HEADERS).json())
    assert degraded.status == "degraded"
    assert degraded.is_snapshot_fresh is False
    stale_res = client.post("/v1/decisions", json=clean_account, headers=AUTH_HEADERS)
    assert stale_res.status_code == 422
    assert "behind expected completed NYSE session" in stale_res.json()["detail"]

    # 7. Single-session turnover sanity guard -> 422 when gross notional exceeds tiny cap.
    current_time[0] = datetime(2026, 11, 27, 21, 30, tzinfo=UTC)
    strict_turn_app = create_decision_app(
        profile=WISE_PROFILE,
        data_dir=data_dir,
        api_key=API_KEY,
        max_turnover_pct=Decimal("0.01"),
        clock=lambda: current_time[0],
    )
    turn_res = _AsgiClient(strict_turn_app).post(
        "/v1/decisions",
        json=clean_account,
        headers={**AUTH_HEADERS, "X-Idempotency-Epoch": "9"},
    )
    if resp1.intents:
        assert turn_res.status_code == 422
        assert "turnover" in turn_res.json()["detail"]


def test_schema_export_cli_and_contract_roundtrip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "schemas"
    assert main(["schema", "export", "--out", str(out_dir)]) == 0
    assert "exported 7 contract schema files" in capsys.readouterr().out

    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "0.2"
    expected_files = {
        "OrderIntent.schema.json",
        "StopSyncInstruction.schema.json",
        "PositionRecord.schema.json",
        "AccountSnapshot.schema.json",
        "DecisionResponse.schema.json",
        "HealthResponse.schema.json",
    }
    assert set(manifest["schemas"].keys()) == expected_files
    for fname in expected_files:
        assert (out_dir / fname).exists()

    snap = AccountSnapshot(
        as_of=date(2026, 12, 1),
        cash=Decimal("50000.00"),
        equity_high_water_mark=Decimal("100000.00"),
    )
    assert AccountSnapshot.model_validate_json(snap.model_dump_json()) == snap
