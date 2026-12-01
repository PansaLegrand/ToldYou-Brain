import json
from pathlib import Path

import pytest

from toldyou_brain import __version__
from toldyou_brain.cli import main

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE70 = str(REPO_ROOT / "profiles" / "core70.toml")
PULLBACK = str(REPO_ROOT / "profiles" / "core70-pullback.toml")
REL_STRENGTH = str(REPO_ROOT / "profiles" / "core70-rs.toml")
VALUE8_PE = str(REPO_ROOT / "profiles" / "value8-pe.toml")


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_validate_ok(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["profile", "validate", CORE70, PULLBACK, REL_STRENGTH]) == 0
    out = capsys.readouterr().out
    assert "core70 0.3.0" in out
    assert "core70-pullback 0.1.0" in out
    assert "core70-rs 0.1.0" in out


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


def test_end_to_end_cli_ingest_backtest_compare_decide(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = str(tmp_path / "store")
    # Pass Sunday 2026-11-29 to verify automatic snap-back to Friday 2026-11-27 NYSE session.
    rc_ing = main(
        [
            "data",
            "ingest",
            "--profile",
            CORE70,
            PULLBACK,
            REL_STRENGTH,
            VALUE8_PE,
            "--provider",
            "synthetic",
            "--end",
            "2026-11-29",
            "--sessions",
            "60",
            "--alias",
            "synth-bench",
            "--data-dir",
            data_dir,
        ]
    )
    assert rc_ing == 0
    ing_out = capsys.readouterr().out
    assert "alias=synth-bench" in ing_out
    assert "fundamentals=" in ing_out

    assert main(["data", "list", "--data-dir", data_dir]) == 0
    ls_out = capsys.readouterr().out
    assert "`synth-bench`" in ls_out

    assert main(["data", "alias", "synth-copy", "synth-bench", "--data-dir", data_dir]) == 0
    capsys.readouterr()

    rc_bt = main(
        [
            "backtest",
            "--profile",
            CORE70,
            "--snapshot",
            "synth-copy",
            "--start",
            "2026-09-01",
            "--end",
            "2026-11-27",
            "--data-dir",
            data_dir,
        ]
    )
    assert rc_bt == 0
    assert "# Backtest Report: `core70`" in capsys.readouterr().out

    rc_cmp = main(
        [
            "compare",
            CORE70,
            PULLBACK,
            REL_STRENGTH,
            VALUE8_PE,
            "--sessions",
            "60",
            "--data-dir",
            data_dir,
        ]
    )
    assert rc_cmp == 0
    cmp_out = capsys.readouterr().out
    assert "# Strategy Comparison" in cmp_out
    assert "`core70-pullback`" in cmp_out
    assert "`core70-rs`" in cmp_out
    assert "`value8-pe`" in cmp_out

    rc_dec = main(["decide", "--profile", CORE70, "--data-dir", data_dir])
    assert rc_dec == 0
    dec_json = json.loads(capsys.readouterr().out)
    assert dec_json["session_as_of"] == "2026-11-27"
    assert Path(dec_json["intents_path"]).exists()


def test_cli_pipeline_error_paths(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty_dir = str(tmp_path / "empty")
    assert main(["data", "ingest", "--profile", CORE70, "--provider", "csv"]) == 1
    assert "--csv-dir" in capsys.readouterr().err

    assert main(["backtest", "--profile", CORE70, "--data-dir", empty_dir]) == 1
    assert "FAIL" in capsys.readouterr().err

    assert main(["compare", CORE70, "--data-dir", empty_dir]) == 1
    assert "FAIL" in capsys.readouterr().err

    assert main(["decide", "--profile", CORE70, "--data-dir", empty_dir]) == 1
    assert "FAIL" in capsys.readouterr().err

    assert main(["data", "list", "--data-dir", empty_dir]) == 0
    assert "No snapshots" in capsys.readouterr().out

    assert main(["data", "alias", "latest", "snap-123", "--data-dir", empty_dir]) == 1
    assert "FAIL" in capsys.readouterr().err
