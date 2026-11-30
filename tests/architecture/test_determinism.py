"""Decision code must not read the wall clock (docs/architecture.md section 4)."""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "src" / "toldyou_brain"
ALLOWED = {PACKAGE_ROOT / "cli.py", PACKAGE_ROOT / "live"}
CLOCK_METHODS = {"now", "utcnow", "today"}
TIME_FUNCTIONS = {"time", "time_ns"}


def _allowed(path: Path) -> bool:
    return any(path == allowed or allowed in path.parents for allowed in ALLOWED)


def _clock_calls(source: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source.read_text(), filename=str(source))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        attr = node.func.attr
        owner = node.func.value
        is_time = isinstance(owner, ast.Name) and owner.id == "time" and attr in TIME_FUNCTIONS
        if attr in CLOCK_METHODS or is_time:
            found.append(f"{source.relative_to(REPO_ROOT)}:{node.lineno} calls .{attr}()")
    return found


def test_no_wall_clock_in_decision_code() -> None:
    violations = [
        call
        for source in sorted(PACKAGE_ROOT.rglob("*.py"))
        if not _allowed(source)
        for call in _clock_calls(source)
    ]
    assert not violations, "pass time in explicitly instead:\n" + "\n".join(violations)
