"""Which enumeration contexts make way when one process holds too many."""
import logging
from typing import Dict, List, Set

from classes.enumeration.enumeration_context import EnumerationContext


# Names the contexts to drop before one more is stored: every expired one,
# then as many live ones as the limit requires, least recently used first.
# The cache has to be ordered from least to most recently used.
def contexts_to_evict(cache: Dict[str, EnumerationContext], limit: int) -> List[str]:
    expired: Set[str] = {ctx_id for ctx_id, ctx in cache.items() if ctx.is_expired}
    live: List[str] = [ctx_id for ctx_id in cache if ctx_id not in expired]
    overflow: int = max(len(live) - limit + 1, 0)
    return [ctx_id for ctx_id in cache if ctx_id in expired] + live[:overflow]


# Drops the contexts that make way for a new one. Losing a live context fails
# its client's next Pull, so only that is logged as a warning.
def make_room(cache: Dict[str, EnumerationContext], limit: int,
              logger: logging.Logger) -> None:
    for ctx_id in contexts_to_evict(cache, limit):
        if cache.pop(ctx_id).is_expired:
            logger.info(f"[ENUM] Dropped expired context {ctx_id}")
        else:
            logger.warning(f"[ENUM] {limit} contexts open, evicting live {ctx_id}")
