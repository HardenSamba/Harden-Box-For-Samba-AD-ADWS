"""The ADWS listener: one forked process per client connection."""

import socketserver
from typing import Type, cast

from classes.server.config import Config
from classes.server.connection import ConnectionHandler


# Accepts client connections on the ADWS port and serves each one in its own
# child process, at most `max_connections` of them at a time.
class ADWSServer:

    # Checks the directory bindings, then binds the listener. The address is
    # made reusable before the bind, or a socket left in TIME_WAIT by the
    # previous run makes a restart fail with EADDRINUSE.
    def __init__(self, config: Config) -> None:
        self.config = config
        self.logger = config.get_logger("server")
        self._verify_ldb_backends()
        self.server = socketserver.ForkingTCPServer(
            (config.server.host, config.server.port),
            self._create_handler_class(),
            bind_and_activate=False,
        )
        self.server.allow_reuse_address = True
        self.server.max_children = config.server.max_connections
        self.server.server_bind()
        self.server.server_activate()

    # Logs whether the Samba configuration loads and a system session opens.
    def _verify_ldb_backends(self) -> None:
        try:
            from samba.auth import system_session
            from samba.param import LoadParm

            self.logger.info("[LDB] Checking backends...")
            lp = LoadParm()
            lp.load_default()
            self.logger.info("[LDB] Samba config loaded OK")
            try:
                system_session()
                self.logger.info("[LDB] System session created OK")
            except Exception as e:
                self.logger.warning(f"[LDB] System session issue: {str(e)}")
            self.logger.info("[LDB] Backend verification passed")
        except Exception as e:
            self.logger.error(f"[LDB] Backend verification failed: {str(e)}")
            self.logger.error("[LDB] Samba/LDB modules may not be properly installed")

    # The connection handler class, bound to this server's config and logger.
    def _create_handler_class(self) -> Type[ConnectionHandler]:
        return cast(Type[ConnectionHandler], type(
            "ConfiguredHandler", (ConnectionHandler,),
            {"config": self.config, "logger": self.logger}))

    # Serves connections until interrupted, then closes the listener.
    def start(self) -> None:
        settings = self.config.server
        self.logger.info(
            f"ADWS server started on {settings.host}:{settings.port}, at most "
            f"{settings.max_connections} connections, sessions idle for "
            f"{settings.timeout} s closed")
        try:
            self.server.serve_forever()
        except KeyboardInterrupt:
            self.logger.info("Server shutdown requested")
            self.stop()

    # Stops serving and closes the listening socket.
    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.logger.info("Server stopped")
