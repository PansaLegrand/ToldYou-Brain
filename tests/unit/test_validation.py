import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from toldyou_brain.cli import main
from toldyou_brain.config import load_profile
from toldyou_brain.contracts import IntentReason, ParentTrade
from toldyou_brain.core import DataQualityError, QualityGrade, parse_symbol
from toldyou_brain.data import (
    SyntheticBarProvider,
    SyntheticRateProvider,
    load_snapshot,
    validate_dataset,
    write_snapshot,
)
from toldyou_brain.validation import (
    render_validation_markdown,
    run_monte_carlo,
    run_validation,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE70 = REPO_ROOT / "profiles" / "core70.toml"
PULLBACK = REPO_ROOT / "profiles" / "core70-pullback.toml"
REL_STRENGTH = REPO_ROOT / "profiles" / "core70-rs.toml"


def _build_synthetic_snapshot(tmp_path: Path) -> Path:
    prof = load_profile(CORE70)
    end = date(2026, 11, 27)
    start = end - timedelta(days=760)
    bars, actions = SyntheticBarProvider().fetch_bars_and_actions(prof.required_symbols, start, end)
    rates = SyntheticRateProvider().fetch_rates("FRED:DTB3", start, end)
    summary = validate_dataset(
        bars, rates, prof.required_symbols, min_sessions=460, corporate_actions=actions
    )
    store_dir = tmp_path / "store"
    write_snapshot(
        store_dir,
        bars,
        rates,
        summary,
        providers=["synthetic"],
        grades=[QualityGrade.PROTOTYPE],
        corporate_actions=actions,
    )
    return store_dir


def test_monte_carlo_parent_trades_and_daily_fallback() -> None:
    aapl = parse_symbol("AAPL")
    t1 = ParentTrade(
        trade_id="AAPL-1",
        symbol=aapl,
        sector="technology",
        entry_session=date(2026, 1, 5),
        exit_session=date(2026, 2, 5),
        initial_quantity=50,
        entry_price=Decimal("200"),
        initial_stop=Decimal("185"),
        gross_invested=Decimal("10001"),
        initial_risk_dollars=Decimal("750"),
        total_proceeds=Decimal("11500"),
        net_pnl=Decimal("1499"),
        return_pct=Decimal("0.1499"),
        r_multiple=Decimal("2.00"),
        scaled_out=True,
        final_reason=IntentReason.TRAIL_STOP,
        sessions_held=22,
        regime_bullish_at_entry=True,
        regime_bullish_at_exit=True,
    )
    t2 = t1.model_copy(
        update={
            "trade_id": "AAPL-2",
            "total_proceeds": Decimal("9250"),
            "net_pnl": Decimal("-751"),
            "return_pct": Decimal("-0.0751"),
            "r_multiple": Decimal("-1.00"),
            "scaled_out": False,
            "final_reason": IntentReason.INITIAL_STOP,
        }
    )

    mc1 = run_monte_carlo([t1, t2], Decimal("100000"), [], paths=200, seed=7)
    mc2 = run_monte_carlo([t1, t2], Decimal("100000"), [], paths=200, seed=7)
    assert mc1 == mc2  # deterministic under identical seed
    assert mc1.sample_unit == "parent_trades"
    assert mc1.p95_max_drawdown >= mc1.p50_max_drawdown

    # Fallback when fewer than 2 parent trades exist.
    mc_daily = run_monte_carlo(
        [],
        Decimal("100000"),
        [Decimal("100500"), Decimal("99800"), Decimal("101200")],
        paths=100,
        seed=7,
    )
    assert mc_daily.sample_unit == "daily_returns"

    with pytest.raises(ValueError, match="paths"):
        run_monte_carlo([t1, t2], Decimal("100000"), [], paths=5)


def test_run_validation_across_all_polymorphic_profiles(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store_dir = _build_synthetic_snapshot(tmp_path)
    snap = load_snapshot(store_dir)

    for path in (CORE70, PULLBACK, REL_STRENGTH):
        prof = load_profile(path)
        rep = run_validation(
            snapshot=snap,
            profile=prof,
            data_dir=store_dir,
            evaluation_sessions=80,
            folds=4,
            mc_paths=200,
            seed=42,
        )
        assert len(rep.walk_forward_folds) == 4
        assert len(rep.perturbations) == 10
        assert (rep.output_dir / "validation.json").exists()
        assert (rep.output_dir / "validation_report.md").exists()
        md = render_validation_markdown(rep)
        assert "## 1. Promotion Gates" in md
        parsed = json.loads((rep.output_dir / "validation.json").read_text())
        assert parsed["profile_name"] == prof.profile.name

    with pytest.raises(DataQualityError):
        run_validation(snap, load_profile(CORE70), store_dir, evaluation_sessions=10)
    with pytest.raises(ValueError, match="folds"):
        run_validation(snap, load_profile(CORE70), store_dir, evaluation_sessions=40, folds=1)

    # CLI test for `toldyou validate` + error path.
    rc = main(
        [
            "validate",
            "--profile",
            str(CORE70),
            "--sessions",
            "60",
            "--folds",
            "3",
            "--mc-paths",
            "100",
            "--data-dir",
            str(store_dir),
        ]
    )
    assert rc == 0
    assert "Validation Report: `core70`" in capsys.readouterr().out

    rc_err = main(["validate", "--profile", str(CORE70), "--data-dir", str(tmp_path / "missing")])
    assert rc_err == 1
    assert "FAIL" in capsys.readouterr().err
