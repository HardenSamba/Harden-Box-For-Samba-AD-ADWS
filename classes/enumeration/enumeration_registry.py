import logging
import uuid
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from classes.enumeration.context_eviction import make_room
from classes.enumeration.enumeration_context import EnumerationContext


# Holds the enumeration contexts one server process has handed out, ordered
# from least to most recently used, so that a full registry gives up the one
# its client has left alone the longest.
class EnumerationRegistry:

    MAX_CONTEXTS = 256
    MAX_RESULTS_PER_CONTEXT = 50000

    # Starts with no context; the registry lives as long as its process.
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger
        self._cache: Dict[str, EnumerationContext] = {}

    # Stores a new context and returns its identifier, after dropping the
    # expired ones and, at the limit, the least recently used live one.
    def create_context(
        self,
        base_dn: str,
        search_filter: str,
        attributes: Optional[List[str]] = None,
        session_id: Optional[str] = None,
        ttl_seconds: int = 3600,
    ) -> str:
        make_room(self._cache, self.MAX_CONTEXTS, self.logger)
        ctx_id = str(uuid.uuid4())
        now = datetime.utcnow()
        self._cache[ctx_id] = EnumerationContext(
            context_id=ctx_id, created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
            base_dn=base_dn, search_filter=search_filter,
            attributes=attributes or [], session_id=session_id,
        )
        self.logger.info(
            f"[ENUM] Created context {ctx_id} for {base_dn} (TTL: {ttl_seconds}s)"
        )
        return ctx_id

    # Returns the named context and marks it as the most recently used, or
    # None when it is unknown or has expired, in which case it is dropped.
    def get_context(self, ctx_id: str) -> Optional[EnumerationContext]:
        ctx = self._cache.pop(ctx_id, None)
        if ctx is None:
            return None
        if ctx.is_expired:
            self.logger.info(f"[ENUM] Context {ctx_id} has expired, removing")
            return None
        self._cache[ctx_id] = ctx
        return ctx

    # Forgets the named context; False when the registry did not hold it.
    def release_context(self, ctx_id: str) -> bool:
        if ctx_id in self._cache:
            del self._cache[ctx_id]
            self.logger.info(f"[ENUM] Released context {ctx_id}")
            return True
        return False

    # Pushes the expiry of a context the registry still honours.
    def renew_context(self, ctx_id: str, ttl_seconds: int = 3600) -> bool:
        ctx = self.get_context(ctx_id)
        if ctx is None:
            return False
        ctx.expires_at = datetime.utcnow() + timedelta(seconds=ttl_seconds)
        return True
