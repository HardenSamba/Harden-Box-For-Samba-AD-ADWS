"""The service's configuration, read once from its environment at start."""

import logging
import logging.handlers
import os
from typing import Optional

from classes.server.log_config import LogConfig
from classes.server.samba_config import SambaConfig
from classes.server.server_config import ServerConfig


# The listener, domain and logging settings, and the service's one logger.
class Config:

    # Reads every setting from the environment, which the configuration file
    # fills; an invalid listener setting stops the start here.
    def __init__(self) -> None:
        self.server = ServerConfig.from_environment()
        self.samba = SambaConfig(realm=os.environ.get("ADWS_REALM"))
        self.logging = LogConfig(
            file=os.environ.get("ADWS_LOG_FILE", "adws.log"),
            level=getattr(logging, os.environ.get("ADWS_LOG_LEVEL", "INFO").upper(),
                          logging.INFO))
        self._logger: Optional[logging.Logger] = None

    # Sends the service's log to the console and to the rotating file, once.
    def setup_logging(self) -> logging.Logger:
        if self._logger:
            return self._logger
        logger = logging.getLogger("adws")
        logger.setLevel(self.logging.level)
        formatter = logging.Formatter(self.logging.format)
        console = logging.StreamHandler()
        console.setLevel(logging.INFO)
        console.setFormatter(formatter)
        logger.addHandler(console)
        rotating = logging.handlers.RotatingFileHandler(
            self.logging.file, maxBytes=self.logging.max_size,
            backupCount=self.logging.backup_count)
        rotating.setLevel(logging.DEBUG)
        rotating.setFormatter(formatter)
        logger.addHandler(rotating)
        self._logger = logger
        return logger

    # The logger of one part of the service, under the service's own.
    def get_logger(self, name: str) -> logging.Logger:
        if not self._logger:
            self.setup_logging()
        return logging.getLogger(f"adws.{name}")
