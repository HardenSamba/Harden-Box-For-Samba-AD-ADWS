"""Settings of the listener and of the client connections it serves."""

import os
import re
from dataclasses import dataclass
from typing import Tuple

from src.nettcp.nmf import MAX_MESSAGE_SIZE as DEFAULT_MAX_MESSAGE_SIZE

# Seconds an authenticated session may stay silent before the server closes it:
# long enough for a person between two cmdlets, short enough that an idle
# session does not keep its forked process, about 35 MB, for long.
DEFAULT_IDLE_TIMEOUT = 300

# Connections served at once, one forked process each. 40 is the socketserver
# default the server ran with before the setting was read, so an installation
# that does not set it forks no more than it did.
DEFAULT_MAX_CONNECTIONS = 40

# What each setting accepts. A timeout of 0 would make every read fail at once
# and one past a day keeps a vanished client's process that long; 0
# connections would leave the listener waiting forever for a free place.
IDLE_TIMEOUT_RANGE = (1, 86400)
MAX_CONNECTIONS_RANGE = (1, 1000)


# The listener's address, how many connections it serves at once, how long an
# authenticated session may stay idle, and the ceiling on announced lengths.
@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 9389
    max_connections: int = DEFAULT_MAX_CONNECTIONS
    timeout: int = DEFAULT_IDLE_TIMEOUT
    max_message_size: int = DEFAULT_MAX_MESSAGE_SIZE

    # The settings the configuration file's variables give, each variable left
    # unset keeping its default.
    @classmethod
    def from_environment(cls) -> "ServerConfig":
        return cls(
            host=os.environ.get("ADWS_HOST", "0.0.0.0"),
            port=int(os.environ.get("ADWS_PORT", "9389")),
            max_connections=whole_number(
                "ADWS_MAX_CONNECTIONS", DEFAULT_MAX_CONNECTIONS, MAX_CONNECTIONS_RANGE),
            timeout=whole_number("ADWS_IDLE_TIMEOUT", DEFAULT_IDLE_TIMEOUT, IDLE_TIMEOUT_RANGE),
            max_message_size=int(os.environ.get(
                "ADWS_MAX_MESSAGE_SIZE", str(DEFAULT_MAX_MESSAGE_SIZE))))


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
