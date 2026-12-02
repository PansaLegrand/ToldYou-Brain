"""Deterministic JSON Schema exporter for cross-repo executor contract verification."""

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel

from toldyou_brain.contracts.models import (
    CONTRACT_SCHEMA_VERSION,
    AccountSnapshot,
    DecisionResponse,
    HealthResponse,
    OrderIntent,
    PositionRecord,
    StopSyncInstruction,
)

_EXPORTED_MODELS: tuple[tuple[str, type[BaseModel]], ...] = (
    ("OrderIntent", OrderIntent),
    ("StopSyncInstruction", StopSyncInstruction),
    ("PositionRecord", PositionRecord),
    ("AccountSnapshot", AccountSnapshot),
    ("DecisionResponse", DecisionResponse),
    ("HealthResponse", HealthResponse),
)


def export_json_schemas(output_dir: Path) -> list[Path]:
    """Write canonical JSON Schema files + ``manifest.json`` into ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    hashes: dict[str, str] = {}

    for name, model_cls in _EXPORTED_MODELS:
        filename = f"{name}.schema.json"
        schema_doc = model_cls.model_json_schema(mode="serialization")
        rendered = json.dumps(schema_doc, indent=2, sort_keys=True) + "\n"
        path = output_dir / filename
        path.write_text(rendered, encoding="utf-8")
        hashes[filename] = "sha256:" + hashlib.sha256(rendered.encode("utf-8")).hexdigest()
        written.append(path)

    manifest_doc = {
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "schemas": hashes,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    written.append(manifest_path)
    return written


__all__ = ["export_json_schemas"]
