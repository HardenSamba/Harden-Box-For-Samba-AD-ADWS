"""Runs one protocol phase, turning an unexpected error into a refusal."""

import logging
from typing import Callable

from src.nettcp.nmf import MessageSizeExceeded


# The phase's own result, or False once it fails. A length over the ceiling
# goes on up, so that the connection logs it as a refusal and not as a fault.
def guarded(phase: str, logger: logging.Logger, step: Callable[[], bool]) -> bool:
    try:
        return step()
    except MessageSizeExceeded:
        raise
    except Exception as e:
        logger.error(f"[{phase}] ✗ Error: {str(e)}", exc_info=True)
        return False
