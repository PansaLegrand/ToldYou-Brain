"""Content fingerprint of a parsed profile.

The fingerprint changes when any rule or parameter changes, and does not change for
comments, key order, whitespace, or equivalent number spellings (``0.7`` vs ``0.70``).
"""

import hashlib
import json
from decimal import Decimal
from enum import Enum

from toldyou_brain.config.profile import Profile


def _canonical(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_canonical(item) for item in value]
    return value


def fingerprint(profile: Profile) -> str:
    """Return ``sha256:<hex>`` for the canonical JSON form of ``profile``."""
    payload = json.dumps(
        _canonical(profile.model_dump(mode="python")),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
