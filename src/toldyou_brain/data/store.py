"""Parquet snapshot store with SHA-256 integrity verification."""

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import polars as pl
from pydantic import BaseModel, ConfigDict

from toldyou_brain.core import (
    Bar,
    DataQualityError,
    QualityGrade,
    RatePoint,
    min_quality,
    parse_symbol,
    to_decimal,
)
from toldyou_brain.data.quality import QualitySummary


def resolve_data_dir(explicit: Path | None = None) -> Path:
    """Resolve data root from argument, ``$TOLDYOU_DATA_DIR``, or ``~/.toldyou/data``."""
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_dir = os.environ.get("TOLDYOU_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.home() / ".toldyou" / "data").resolve()


class SnapshotManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: str
    quality_grade: QualityGrade
    providers: tuple[str, ...]
    bars_sha256: str
    rates_sha256: str
    summary: QualitySummary


class LoadedSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest: SnapshotManifest
    bars: tuple[Bar, ...]
    rates: tuple[RatePoint, ...]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_snapshot(
    data_dir: Path,
    bars: Sequence[Bar],
    rates: Sequence[RatePoint],
    summary: QualitySummary,
    providers: Sequence[str],
    grades: Sequence[QualityGrade],
) -> SnapshotManifest:
    """Write immutable Parquet files and return the content-addressed ``SnapshotManifest``."""
    sorted_bars = sorted(bars, key=lambda b: (b.symbol, b.session))
    sorted_rates = sorted(rates, key=lambda r: r.session)

    snapshots_root = data_dir / "snapshots"
    snapshots_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=snapshots_root) as tmp_str:
        tmp_dir = Path(tmp_str)
        bars_path = tmp_dir / "bars.parquet"
        rates_path = tmp_dir / "rates.parquet"

        bars_df = pl.DataFrame(
            {
                "symbol": [str(b.symbol) for b in sorted_bars],
                "session": [b.session.isoformat() for b in sorted_bars],
                "open": [format(b.open, "f") for b in sorted_bars],
                "high": [format(b.high, "f") for b in sorted_bars],
                "low": [format(b.low, "f") for b in sorted_bars],
                "close": [format(b.close, "f") for b in sorted_bars],
                "volume": [b.volume for b in sorted_bars],
            }
        )
        rates_df = pl.DataFrame(
            {
                "session": [r.session.isoformat() for r in sorted_rates],
                "annual_rate": [format(r.annual_rate, "f") for r in sorted_rates],
            }
        )
        bars_df.write_parquet(bars_path)
        rates_df.write_parquet(rates_path)

        bars_hash = _sha256_file(bars_path)
        rates_hash = _sha256_file(rates_path)
        grade = min_quality(grades)
        provider_tuple = tuple(sorted(set(providers)))

        seed_payload = json.dumps(
            {
                "bars_sha256": bars_hash,
                "rates_sha256": rates_hash,
                "quality_grade": grade.value,
                "providers": provider_tuple,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(seed_payload.encode("utf-8")).hexdigest()[:16]
        snapshot_id = f"snap-{digest}"

        manifest = SnapshotManifest(
            snapshot_id=snapshot_id,
            quality_grade=grade,
            providers=provider_tuple,
            bars_sha256=bars_hash,
            rates_sha256=rates_hash,
            summary=summary,
        )
        (tmp_dir / "manifest.json").write_text(
            json.dumps(manifest.model_dump(mode="json"), indent=2) + "\n",
            encoding="utf-8",
        )

        final_dir = snapshots_root / snapshot_id
        if final_dir.exists():
            shutil.rmtree(final_dir)
        shutil.move(str(tmp_dir), str(final_dir))

    (snapshots_root / "latest").write_text(snapshot_id + "\n", encoding="utf-8")
    return manifest


def load_snapshot(data_dir: Path, snapshot_id: str | None = None) -> LoadedSnapshot:
    """Load and hash-verify a snapshot (defaults to ``snapshots/latest``)."""
    snapshots_root = data_dir / "snapshots"
    if snapshot_id is None:
        latest_file = snapshots_root / "latest"
        if not latest_file.exists():
            raise DataQualityError(
                f"no snapshots found in {snapshots_root}; run `toldyou data ingest` first"
            )
        snapshot_id = latest_file.read_text(encoding="utf-8").strip()

    snap_dir = snapshots_root / snapshot_id
    manifest_path = snap_dir / "manifest.json"
    bars_path = snap_dir / "bars.parquet"
    rates_path = snap_dir / "rates.parquet"
    if not manifest_path.exists() or not bars_path.exists() or not rates_path.exists():
        raise DataQualityError(f"incomplete snapshot directory: {snap_dir}")

    manifest = SnapshotManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if _sha256_file(bars_path) != manifest.bars_sha256:
        raise DataQualityError(f"{bars_path}: SHA-256 mismatch against manifest")
    if _sha256_file(rates_path) != manifest.rates_sha256:
        raise DataQualityError(f"{rates_path}: SHA-256 mismatch against manifest")

    bars_df = pl.read_parquet(bars_path)
    bars = tuple(
        Bar(
            symbol=parse_symbol(row["symbol"]),
            session=date.fromisoformat(row["session"]),
            open=to_decimal(row["open"]),
            high=to_decimal(row["high"]),
            low=to_decimal(row["low"]),
            close=to_decimal(row["close"]),
            volume=int(row["volume"]),
        )
        for row in bars_df.iter_rows(named=True)
    )

    rates_df = pl.read_parquet(rates_path)
    rates = tuple(
        RatePoint(
            session=date.fromisoformat(row["session"]),
            annual_rate=to_decimal(row["annual_rate"]),
        )
        for row in rates_df.iter_rows(named=True)
    )

    return LoadedSnapshot(manifest=manifest, bars=bars, rates=rates)
