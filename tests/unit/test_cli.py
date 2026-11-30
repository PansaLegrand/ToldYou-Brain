import json
from pathlib import Path

import pytest

from toldyou_brain import __version__
from toldyou_brain.cli import main

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE70 = str(REPO_ROOT / "profiles" / "core70.toml")


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_validate_ok(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["profile", "validate", CORE70]) == 0
    out = capsys.readouterr().out
    assert "OK" in out
    assert "core70 0.1.0" in out


def test_validate_reports_failures(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = str(tmp_path / "missing.toml")
    assert main(["profile", "validate", CORE70, missing]) == 1
    captured = capsys.readouterr()
    assert "OK" in captured.out
    assert "FAIL" in captured.err


def test_show_and_fingerprint_agree(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["profile", "show", CORE70]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["profile"]["name"] == "core70"
    assert main(["profile", "fingerprint", CORE70]) == 0
    assert capsys.readouterr().out.strip() == document["fingerprint"]


@pytest.mark.parametrize("command", ["show", "fingerprint"])
def test_single_profile_commands_fail_cleanly(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["profile", command, str(tmp_path / "missing.toml")]) == 1
    assert "FAIL" in capsys.readouterr().err
