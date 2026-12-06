"""Reads a numeric setting from the environment, refusing what cannot be used."""

import os
import re
from typing import Tuple


# The whole number a variable holds, or the default when it is unset or empty.
# Anything else outside the bounds stops the start with the variable named,
# rather than leaving every connection to fail on it later.
def whole_number(name: str, default: int, bounds: Tuple[int, int]) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    low, high = bounds
    if re.fullmatch(r"[0-9]+", raw) is None or not low <= int(raw) <= high:
        raise ValueError(f"{name}={raw!r}: expected a whole number from {low} to {high}")
    return int(raw)
