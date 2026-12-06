"""Where the service logs, and how much."""

import logging
from dataclasses import dataclass


# The log level, the rotating log file with its size and count, and the format
# of a line.
@dataclass
class LogConfig:
    level: int = logging.INFO
    file: str = "adws.log"
    max_size: int = 10 * 1024 * 1024
    backup_count: int = 5
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
