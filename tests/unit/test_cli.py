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
    assert "core70 0.2.0" in out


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


def test_end_to_end_cli_ingest_backtest_decide(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = str(tmp_path / "store")
    rc_ing = main(
        [
            "data",
            "ingest",
            "--profile",
            CORE70,
            "--provider",
            "synthetic",
            "--end",
            "2026-11-27",
            "--sessions",
            "60",
            "--data-dir",
            data_dir,
        ]
    )
    assert rc_ing == 0
    assert "OK   snapshot=snap-" in capsys.readouterr().out

    rc_bt = main(["backtest", "--profile", CORE70, "--sessions", "60", "--data-dir", data_dir])
    assert rc_bt == 0
    bt_out = capsys.readouterr().out
    assert "# Backtest Report: `core70`" in bt_out

    rc_dec = main(["decide", "--profile", CORE70, "--data-dir", data_dir])
    assert rc_dec == 0
    dec_json = json.loads(capsys.readouterr().out)
    assert dec_json["session_as_of"] == "2026-11-27"
    assert Path(dec_json["intents_path"]).exists()
    assert Path(dec_json["audit_path"]).exists()


def test_cli_pipeline_error_paths(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty_dir = str(tmp_path / "empty")
    assert main(["data", "ingest", "--profile", CORE70, "--provider", "csv"]) == 1
    assert "--csv-dir" in capsys.readouterr().err

    assert main(["backtest", "--profile", CORE70, "--data-dir", empty_dir]) == 1
    assert "FAIL" in capsys.readouterr().err

    assert main(["decide", "--profile", CORE70, "--data-dir", empty_dir]) == 1
    assert "FAIL" in capsys.readouterr().err
