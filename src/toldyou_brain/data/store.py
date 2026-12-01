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
    CorporateAction,
    DataQualityError,
    FundamentalPoint,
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
    corporate_actions_sha256: str = ""
    fundamentals_sha256: str = ""
    rates_sha256: str
    summary: QualitySummary


class LoadedSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest: SnapshotManifest
    bars: tuple[Bar, ...]
    corporate_actions: tuple[CorporateAction, ...]
    fundamentals: tuple[FundamentalPoint, ...] = ()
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
    corporate_actions: Sequence[CorporateAction] = (),
    fundamentals: Sequence[FundamentalPoint] = (),
) -> SnapshotManifest:
    """Write immutable Parquet files and return the content-addressed ``SnapshotManifest``."""
    sorted_bars = sorted(bars, key=lambda b: (b.symbol, b.session))
    sorted_actions = sorted(corporate_actions, key=lambda a: (a.symbol, a.ex_date))
    sorted_fund = sorted(
        fundamentals, key=lambda f: (f.symbol, f.available_at, f.period_start, f.period_end)
    )
    sorted_rates = sorted(rates, key=lambda r: r.session)

    snapshots_root = data_dir / "snapshots"
    snapshots_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=snapshots_root) as tmp_str:
        tmp_dir = Path(tmp_str)
        bars_path = tmp_dir / "bars.parquet"
        actions_path = tmp_dir / "corporate_actions.parquet"
        fund_path = tmp_dir / "fundamentals.parquet"
        rates_path = tmp_dir / "rates.parquet"

        pl.DataFrame(
            {
                "symbol": [str(b.symbol) for b in sorted_bars],
                "session": [b.session.isoformat() for b in sorted_bars],
                "open": [format(b.open, "f") for b in sorted_bars],
                "high": [format(b.high, "f") for b in sorted_bars],
                "low": [format(b.low, "f") for b in sorted_bars],
                "close": [format(b.close, "f") for b in sorted_bars],
                "volume": [b.volume for b in sorted_bars],
            }
        ).write_parquet(bars_path)

        if sorted_actions:
            pl.DataFrame(
                {
                    "symbol": [str(a.symbol) for a in sorted_actions],
                    "ex_date": [a.ex_date.isoformat() for a in sorted_actions],
                    "split_ratio": [format(a.split_ratio, "f") for a in sorted_actions],
                    "cash_dividend": [format(a.cash_dividend, "f") for a in sorted_actions],
                }
            ).write_parquet(actions_path)
        else:
            pl.DataFrame(
                schema={
                    "symbol": pl.String,
                    "ex_date": pl.String,
                    "split_ratio": pl.String,
                    "cash_dividend": pl.String,
                }
            ).write_parquet(actions_path)

        if sorted_fund:
            pl.DataFrame(
                {
                    "symbol": [str(f.symbol) for f in sorted_fund],
                    "period_start": [f.period_start.isoformat() for f in sorted_fund],
                    "period_end": [f.period_end.isoformat() for f in sorted_fund],
                    "available_at": [f.available_at.isoformat() for f in sorted_fund],
                    "diluted_eps": [format(f.diluted_eps, "f") for f in sorted_fund],
                    "form": [f.form for f in sorted_fund],
                }
            ).write_parquet(fund_path)
        else:
            pl.DataFrame(
                schema={
                    "symbol": pl.String,
                    "period_start": pl.String,
                    "period_end": pl.String,
                    "available_at": pl.String,
                    "diluted_eps": pl.String,
                    "form": pl.String,
                }
            ).write_parquet(fund_path)

        pl.DataFrame(
            {
                "session": [r.session.isoformat() for r in sorted_rates],
                "annual_rate": [format(r.annual_rate, "f") for r in sorted_rates],
            }
        ).write_parquet(rates_path)

        bars_hash = _sha256_file(bars_path)
        actions_hash = _sha256_file(actions_path)
        fund_hash = _sha256_file(fund_path)
        rates_hash = _sha256_file(rates_path)
        grade = min_quality(grades)
        provider_tuple = tuple(sorted(set(providers)))

        seed_payload = json.dumps(
            {
                "bars_sha256": bars_hash,
                "corporate_actions_sha256": actions_hash,
                "fundamentals_sha256": fund_hash,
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
            corporate_actions_sha256=actions_hash,
            fundamentals_sha256=fund_hash,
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


def _aliases_path(data_dir: Path) -> Path:
    return data_dir / "snapshots" / "aliases.json"


def load_snapshot_aliases(data_dir: Path) -> dict[str, str]:
    """Return ``alias -> snapshot_id`` mapping stored in ``snapshots/aliases.json``."""
    path = _aliases_path(data_dir)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in sorted(raw.items())}


def set_snapshot_alias(data_dir: Path, alias: str, snapshot_ref: str) -> str:
    """Bind ``alias`` to an existing snapshot (by ID or existing alias); returns resolved ID."""
    cleaned = alias.strip()
    if not cleaned or cleaned == "latest" or cleaned.startswith("snap-"):
        raise DataQualityError(f"invalid alias name: {alias!r}")
    resolved = resolve_snapshot_id(data_dir, snapshot_ref)
    snap_dir = data_dir / "snapshots" / resolved
    if not (snap_dir / "manifest.json").exists():
        raise DataQualityError(f"snapshot does not exist: {resolved}")
    aliases = load_snapshot_aliases(data_dir)
    aliases[cleaned] = resolved
    _aliases_path(data_dir).write_text(
        json.dumps(dict(sorted(aliases.items())), indent=2) + "\n", encoding="utf-8"
    )
    return resolved


def resolve_snapshot_id(data_dir: Path, snapshot_ref: str | None = None) -> str:
    """Resolve ``None``/``'latest'``, a named alias, or a literal ``snap-...`` ID."""
    snapshots_root = data_dir / "snapshots"
    if snapshot_ref is None or snapshot_ref == "latest":
        latest_file = snapshots_root / "latest"
        if not latest_file.exists():
            raise DataQualityError(
                f"no snapshots found in {snapshots_root}; run `toldyou data ingest` first"
            )
        return latest_file.read_text(encoding="utf-8").strip()

    aliases = load_snapshot_aliases(data_dir)
    return aliases.get(snapshot_ref, snapshot_ref)


def list_snapshots(data_dir: Path) -> list[tuple[SnapshotManifest, tuple[str, ...], bool]]:
    """Return ``(manifest, aliases, is_latest)`` for every valid snapshot in ``data_dir``."""
    snapshots_root = data_dir / "snapshots"
    if not snapshots_root.exists():
        return []
    latest_file = snapshots_root / "latest"
    latest_id = latest_file.read_text(encoding="utf-8").strip() if latest_file.exists() else None
    aliases = load_snapshot_aliases(data_dir)
    reverse_aliases: dict[str, list[str]] = {}
    for alias, sid in aliases.items():
        reverse_aliases.setdefault(sid, []).append(alias)

    entries: list[tuple[SnapshotManifest, tuple[str, ...], bool]] = []
    for child in sorted(snapshots_root.iterdir()):
        m_path = child / "manifest.json"
        if child.is_dir() and m_path.exists():
            manifest = SnapshotManifest.model_validate_json(m_path.read_text(encoding="utf-8"))
            tags = tuple(sorted(reverse_aliases.get(manifest.snapshot_id, [])))
            entries.append((manifest, tags, manifest.snapshot_id == latest_id))
    return entries


def load_snapshot(data_dir: Path, snapshot_id: str | None = None) -> LoadedSnapshot:
    """Load and hash-verify a snapshot (by ID, named alias, or ``snapshots/latest``)."""
    snapshots_root = data_dir / "snapshots"
    resolved_id = resolve_snapshot_id(data_dir, snapshot_id)
    snap_dir = snapshots_root / resolved_id
    manifest_path = snap_dir / "manifest.json"
    bars_path = snap_dir / "bars.parquet"
    actions_path = snap_dir / "corporate_actions.parquet"
    fund_path = snap_dir / "fundamentals.parquet"
    rates_path = snap_dir / "rates.parquet"
    if not manifest_path.exists() or not bars_path.exists() or not rates_path.exists():
        raise DataQualityError(f"incomplete snapshot directory: {snap_dir}")

    manifest = SnapshotManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if _sha256_file(bars_path) != manifest.bars_sha256:
        raise DataQualityError(f"{bars_path}: SHA-256 mismatch against manifest")
    if manifest.corporate_actions_sha256 and (
        not actions_path.exists() or _sha256_file(actions_path) != manifest.corporate_actions_sha256
    ):
        raise DataQualityError(f"{actions_path}: SHA-256 mismatch against manifest")
    if manifest.fundamentals_sha256 and (
        not fund_path.exists() or _sha256_file(fund_path) != manifest.fundamentals_sha256
    ):
        raise DataQualityError(f"{fund_path}: SHA-256 mismatch against manifest")
    if _sha256_file(rates_path) != manifest.rates_sha256:
        raise DataQualityError(f"{rates_path}: SHA-256 mismatch against manifest")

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
        for row in pl.read_parquet(bars_path).iter_rows(named=True)
    )
    actions = (
        tuple(
            CorporateAction(
                symbol=parse_symbol(row["symbol"]),
                ex_date=date.fromisoformat(row["ex_date"]),
                split_ratio=to_decimal(row["split_ratio"]),
                cash_dividend=to_decimal(row["cash_dividend"]),
            )
            for row in pl.read_parquet(actions_path).iter_rows(named=True)
        )
        if actions_path.exists()
        else ()
    )
    fundamentals = (
        tuple(
            FundamentalPoint(
                symbol=parse_symbol(row["symbol"]),
                period_start=date.fromisoformat(row["period_start"]),
                period_end=date.fromisoformat(row["period_end"]),
                available_at=date.fromisoformat(row["available_at"]),
                diluted_eps=to_decimal(row["diluted_eps"]),
                form=str(row["form"]),
            )
            for row in pl.read_parquet(fund_path).iter_rows(named=True)
        )
        if fund_path.exists()
        else ()
    )
    rates = tuple(
        RatePoint(
            session=date.fromisoformat(row["session"]),
            annual_rate=to_decimal(row["annual_rate"]),
        )
        for row in pl.read_parquet(rates_path).iter_rows(named=True)
    )

    return LoadedSnapshot(
        manifest=manifest,
        bars=bars,
        corporate_actions=actions,
        fundamentals=fundamentals,
        rates=rates,
    )
