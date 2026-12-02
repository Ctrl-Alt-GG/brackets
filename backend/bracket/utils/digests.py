"""Digests of what an organizer reviewed, which tell whether the server would still do the same."""

import hashlib
import json
from typing import Any

from pydantic_core import to_jsonable_python


def json_digest(content: Any) -> str:
    """
    SHA-256 of `content` as canonical JSON, models included: equal content gives the same digest,
    whatever the order of its keys.
    """
    canonical = json.dumps(to_jsonable_python(content), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
