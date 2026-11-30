"""Keep strategy docs in lockstep with profiles (docs/strategy/README.md), and links alive."""

import re
from pathlib import Path

import pytest

from toldyou_brain.config import fingerprint, load_profile

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILES = sorted((REPO_ROOT / "profiles").glob("*.toml"))
STRATEGY_DOCS = REPO_ROOT / "docs" / "strategy"

ENTRY_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\]", re.MULTILINE)
FENCED_BLOCK = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")
LINK = re.compile(r"\]\((?P<target>[^)\s#]+)(?:#[^)]*)?\)")
SKIP_DIRS = {".venv", ".git", "node_modules", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def test_profiles_exist() -> None:
    assert PROFILES, "expected at least one profile in profiles/"


@pytest.mark.parametrize("path", PROFILES, ids=lambda p: p.stem)
def test_spec_matches_profile_version(path: Path) -> None:
    profile = load_profile(path)
    spec = STRATEGY_DOCS / profile.profile.name / "spec.md"
    assert spec.exists(), f"missing {spec.relative_to(REPO_ROOT)}"
    expected = f"Profile version: `{profile.profile.version}`"
    assert expected in spec.read_text(), f"{spec.name} must contain '{expected}'"


@pytest.mark.parametrize("path", PROFILES, ids=lambda p: p.stem)
def test_changelog_top_entry_matches_profile(path: Path) -> None:
    profile = load_profile(path)
    changelog = STRATEGY_DOCS / profile.profile.name / "changelog.md"
    assert changelog.exists(), f"missing {changelog.relative_to(REPO_ROOT)}"

    text = FENCED_BLOCK.sub("", changelog.read_text())
    headings = list(ENTRY_HEADING.finditer(text))
    assert headings, "changelog has no '## [x.y.z] - YYYY-MM-DD' entries"
    top = headings[0]
    assert top.group("version") == profile.profile.version, (
        f"top changelog entry is {top.group('version')}, profile is {profile.profile.version}"
    )

    end = headings[1].start() if len(headings) > 1 else len(text)
    entry = text[top.start() : end]
    current = fingerprint(profile)
    assert f"`{current}`" in entry, (
        f"profile changed without a changelog entry. Bump the version and record "
        f"Fingerprint: `{current}`"
    )


def _markdown_files() -> list[Path]:
    return sorted(
        path
        for path in REPO_ROOT.rglob("*.md")
        if not SKIP_DIRS.intersection(path.relative_to(REPO_ROOT).parts)
    )


@pytest.mark.parametrize("path", _markdown_files(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_relative_links_resolve(path: Path) -> None:
    text = INLINE_CODE.sub("", FENCED_BLOCK.sub("", path.read_text()))
    broken = [
        match.group("target")
        for match in LINK.finditer(text)
        if not re.match(r"^[a-z]+:", match.group("target"))
        and not (path.parent / match.group("target")).exists()
    ]
    assert not broken, f"broken links in {path.relative_to(REPO_ROOT)}: {broken}"
