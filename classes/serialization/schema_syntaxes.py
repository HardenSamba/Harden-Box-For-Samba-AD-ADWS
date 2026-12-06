"""The schema's syntax for each attribute, read once per process and kept an hour."""
import logging
import time
from typing import Any, Dict, Optional

from src.directory.schema_syntax_reader import read_schema_syntaxes

DEFAULT_TTL_SECONDS: int = 3600


# Holds the [MS-ADDM] syntax name of every schema attribute for one process.
# It holds no connection: the schema is read through the directory of the
# lookup that first needs it, opened lazily in this process (CLAUDE.md 5).
class SchemaSyntaxes:

    # Starts empty: nothing is read until a lookup needs it.
    def __init__(self, logger: logging.Logger,
                 ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self.logger = logger
        self.ttl_seconds = ttl_seconds
        self._syntaxes: Dict[str, str] = {}
        self._read_at: Optional[float] = None

    # The syntax name the schema gives the attribute, or None when the schema
    # does not hold it or could not be read.
    def lookup(self, attr_name: str, directory: Any) -> Optional[str]:
        if self._stale():
            self._read(directory)
        return self._syntaxes.get(attr_name.lower())

    # Whether the schema was never read, or was read longer ago than the TTL.
    def _stale(self) -> bool:
        if self._read_at is None:
            return True
        return time.monotonic() - self._read_at > self.ttl_seconds

    # Reads the schema through the directory's SamDB. A failure keeps what was
    # read before, is logged, and is not retried before the TTL runs out.
    def _read(self, directory: Any) -> None:
        self._read_at = time.monotonic()
        try:
            self._syntaxes = read_schema_syntaxes(directory.db)
        except Exception as error:
            self.logger.warning(
                f"[SCHEMA] attribute syntaxes unreadable, using the fixed lists: {error}")
