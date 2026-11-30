import copy
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from toldyou_brain.config import Profile, ProfileError, ProfileStatus, fingerprint, load_profile

REPO_ROOT = Path(__file__).resolve().parents[3]
CORE70 = REPO_ROOT / "profiles" / "core70.toml"
PULLBACK = REPO_ROOT / "profiles" / "core70-pullback.toml"
REL_STRENGTH = REPO_ROOT / "profiles" / "core70-rs.toml"


def _core70_data() -> dict[str, Any]:
    with CORE70.open("rb") as handle:
        return tomllib.load(handle, parse_float=Decimal)


def _with(section: str, key: str, value: object) -> dict[str, Any]:
    data = copy.deepcopy(_core70_data())
    data[section][key] = value
    return data


def test_profiles_load_with_polymorphic_signals() -> None:
    p_tm = load_profile(CORE70)
    p_pb = load_profile(PULLBACK)
    p_rs = load_profile(REL_STRENGTH)

    assert p_tm.profile.version == "0.3.0"
    assert p_tm.profile.status is ProfileStatus.RESEARCH
    assert p_tm.signal.strategy == "trend-momentum"
    assert p_pb.signal.strategy == "pullback-uptrend"
    assert p_rs.signal.strategy == "relative-strength"
    assert len(p_tm.universe.leaders) == 24
    assert "BRK.B" in p_tm.universe.leaders
    assert "SPY" in p_tm.required_symbols
    assert p_tm.warmup_sessions == 205


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("allocation", "cash_floor", Decimal("0.20")),
        ("allocation", "refill_below", Decimal("0.80")),
        ("allocation", "trim_above", Decimal("0.60")),
        ("holdings", "min_positions", 12),
        ("sizing", "risk_per_position", Decimal("0.01")),
        ("sizing", "min_position_weight", Decimal("0.20")),
        ("sizing", "max_position_weight", Decimal("0.80")),
        ("concentration", "max_sector_weight", Decimal("0.90")),
        ("circuit_breaker", "reset_drawdown", Decimal("0.06")),
        ("circuit_breaker", "reduced_stock_exposure", Decimal("0.70")),
        ("stops", "atr_multiple", Decimal("0")),
        ("stops", "atr_multpile", Decimal("2")),
        ("profile", "version", "1.0"),
        ("profile", "status", "yolo"),
        ("regime", "benchmark", "not a ticker"),
        ("regime", "benchmark", 123),
        ("signal", "fast_ma_period", 60),
        ("signal", "strategy", "unknown-strategy"),
        ("universe", "leaders", {}),
        ("universe", "leaders", {"AAPL": "Bad Sector"}),
        ("universe", "leaders", {"AAPL": 123}),
        ("universe", "leaders", {"BRK-B": "financials", "BRK/B": "financials"}),
    ],
)
def test_invalid_profiles_are_rejected(section: str, key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        Profile.model_validate(_with(section, key, value))


def test_polymorphic_signal_invariants() -> None:
    with PULLBACK.open("rb") as h:
        pb_data = tomllib.load(h, parse_float=Decimal)
    pb_bad_ma = copy.deepcopy(pb_data)
    pb_bad_ma["signal"]["anchor_ma_period"] = 150
    with pytest.raises(ValidationError, match="anchor_ma_period"):
        Profile.model_validate(pb_bad_ma)

    pb_bad_rsi = copy.deepcopy(pb_data)
    pb_bad_rsi["signal"]["rsi_min"] = Decimal("65")
    with pytest.raises(ValidationError, match="rsi_min"):
        Profile.model_validate(pb_bad_rsi)

    with REL_STRENGTH.open("rb") as h:
        rs_data = tomllib.load(h, parse_float=Decimal)
    rs_bad = copy.deepcopy(rs_data)
    rs_bad["signal"]["short_lookback"] = 80
    with pytest.raises(ValidationError, match="short_lookback"):
        Profile.model_validate(rs_bad)


def test_positions_must_fit_at_min_weight() -> None:
    data = _with("holdings", "max_positions", 20)
    with pytest.raises(ValidationError, match="must fit"):
        Profile.model_validate(data)


def test_universe_must_have_at_least_min_positions() -> None:
    data = _with("universe", "leaders", {"AAPL": "technology", "MSFT": "technology"})
    with pytest.raises(ValidationError, match="min_positions"):
        Profile.model_validate(data)


def test_loader_reports_readable_errors(tmp_path: Path) -> None:
    bad = tmp_path / "core70.toml"
    bad.write_text(CORE70.read_text().replace("cash_floor = 0.30", "cash_floor = 0.20"))
    with pytest.raises(ProfileError, match="cash_floor"):
        load_profile(bad)


def test_loader_rejects_name_mismatch(tmp_path: Path) -> None:
    renamed = tmp_path / "other.toml"
    renamed.write_text(CORE70.read_text())
    with pytest.raises(ProfileError, match="must match the file name"):
        load_profile(renamed)


def test_loader_rejects_missing_and_malformed(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="not found"):
        load_profile(tmp_path / "missing.toml")
    broken = tmp_path / "broken.toml"
    broken.write_text("[profile\n")
    with pytest.raises(ProfileError, match="invalid TOML"):
        load_profile(broken)


class TestFingerprint:
    def test_format_and_stability(self) -> None:
        first = fingerprint(load_profile(CORE70))
        assert first.startswith("sha256:")
        assert len(first) == len("sha256:") + 64
        assert fingerprint(load_profile(CORE70)) == first

    def test_ignores_comments_and_number_spelling(self, tmp_path: Path) -> None:
        variant = tmp_path / "core70.toml"
        text = CORE70.read_text().replace(
            "target_stock_exposure = 0.70", "target_stock_exposure = 0.7"
        )
        variant.write_text("# extra comment\n" + text)
        assert fingerprint(load_profile(variant)) == fingerprint(load_profile(CORE70))

    def test_changes_when_a_rule_changes(self) -> None:
        changed = Profile.model_validate(_with("stops", "atr_multiple", Decimal("2.5")))
        assert fingerprint(changed) != fingerprint(load_profile(CORE70))
