"""Load strategy profiles from TOML with exact Decimal parsing."""

import tomllib
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from toldyou_brain.config.profile import Profile
from toldyou_brain.core import ToldYouError


class ProfileError(ToldYouError):
    """A profile file is missing, malformed, or violates the schema."""


def load_profile(path: Path) -> Profile:
    """Read, parse, and validate a profile. The file stem must equal ``profile.name``."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle, parse_float=Decimal)
    except FileNotFoundError as exc:
        raise ProfileError(f"{path}: file not found") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ProfileError(f"{path}: invalid TOML: {exc}") from exc

    try:
        profile = Profile.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}"
            for error in exc.errors()
        )
        raise ProfileError(f"{path}: {problems}") from exc

    if profile.profile.name != path.stem:
        raise ProfileError(
            f"{path}: profile.name {profile.profile.name!r} must match the file name {path.stem!r}"
        )
    return profile
