"""Enforce the layer map in docs/architecture.md section 3."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "src" / "toldyou_brain"
ARCHITECTURE_DOC = REPO_ROOT / "docs" / "architecture.md"
ROOT = "toldyou_brain"

# Keep in sync with the table in docs/architecture.md.
LAYERS: dict[str, int] = {
    "core": 0,
    "config": 1,
    "contracts": 1,
    "data": 1,
    "features": 2,
    "signals": 3,
    "portfolio": 4,
    "risk": 5,
    "engine": 6,
    "backtest": 7,
    "live": 7,
    "analytics": 7,
    "validation": 8,
    "cli": 9,
}


def existing_units() -> list[str]:
    units = []
    for child in sorted(PACKAGE_ROOT.iterdir()):
        if child.is_dir() and (child / "__init__.py").exists():
            units.append(child.name)
        elif child.suffix == ".py" and child.name != "__init__.py":
            units.append(child.stem)
    return units


def unit_files(unit: str) -> list[Path]:
    path = PACKAGE_ROOT / unit
    return sorted(path.rglob("*.py")) if path.is_dir() else [path.with_suffix(".py")]


def imported_units(source: Path) -> Iterator[tuple[int, str]]:
    """Yield (line, unit) for every import of a toldyou_brain unit."""
    tree = ast.parse(source.read_text(), filename=str(source))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == ROOT and len(parts) > 1:
                    yield node.lineno, parts[1]
        elif isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] != ROOT:
                continue
            if len(parts) > 1:
                yield node.lineno, parts[1]
            else:  # `from toldyou_brain import x`: x may itself be a unit
                for alias in node.names:
                    if alias.name in LAYERS:
                        yield node.lineno, alias.name


def test_every_unit_is_registered() -> None:
    unregistered = sorted(set(existing_units()) - set(LAYERS))
    assert not unregistered, f"add {unregistered} to LAYERS and docs/architecture.md"


def test_every_unit_is_documented() -> None:
    doc = ARCHITECTURE_DOC.read_text()
    missing = [unit for unit in existing_units() if f"`{unit}`" not in doc]
    assert not missing, f"document {missing} in docs/architecture.md"


@pytest.mark.parametrize("unit", existing_units())
def test_imports_only_from_lower_layers(unit: str) -> None:
    violations = []
    for source in unit_files(unit):
        for line, target in imported_units(source):
            if target == unit:
                continue
            if target not in LAYERS or LAYERS[target] >= LAYERS[unit]:
                rel = source.relative_to(REPO_ROOT)
                violations.append(f"{rel}:{line} imports {target!r}")
    assert not violations, "layer violations:\n" + "\n".join(violations)
