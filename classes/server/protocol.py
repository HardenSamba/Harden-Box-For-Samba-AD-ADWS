"""The three phases of a net.tcp connection: preamble, security, messages."""

import logging
from typing import Any

from src.nettcp import nmf
from src.nettcp.stream.socket import SocketStream

from classes.handlers.dispatcher import ADWSDispatcher
from classes.server.message_phase import exchange_messages
from classes.server.phase_guard import guarded
from classes.server.preamble_phase import read_preamble
from classes.server.security_phase import negotiate_security


# One connection's progress through the net.tcp phases, and the stream it
# reads them from, which phase 2 replaces with the sealed GSSAPI one.
class ProtocolHandler:

    # Starts at phase 1, on the client's socket stream.
    def __init__(self, stream: SocketStream, logger: logging.Logger,
                 peer: str = "") -> None:
        self.stream: Any = stream
        self.logger = logger
        self.peer = peer
        self.negotiated = False
        self.request_index = 0
        self.pending_upgrade: Any = None

    # Phase 1: the preamble records, up to the upgrade request or the preamble
    # end; False on any other record.
    def handle_preamble(self) -> bool:
        self.logger.info("\n[PREAMBLE] ─── PHASE 1: PREAMBLE NEGOTIATION ───")
        return guarded("PREAMBLE", self.logger, lambda: read_preamble(self))

    # Phase 2: the security upgrade, then the GSSAPI negotiation over it.
    def handle_security(self) -> bool:
        self.logger.info("[SECURITY] ─── PHASE 2: SECURITY NEGOTIATION ───\n")
        return guarded("SECURITY", self.logger, lambda: negotiate_security(self))

    # Phase 3: dispatches each request until the client ends, goes quiet or leaves.
    def handle_messages(self, dispatcher: ADWSDispatcher) -> bool:
        self.logger.info("\n[MESSAGES] ─── PHASE 3: MESSAGE EXCHANGE ───\n")
        return guarded("MESSAGES", self.logger, lambda: exchange_messages(self, dispatcher))

    # Writes one NMF record to the client, sealed once phase 2 has passed.
    def send_record(self, record: nmf.Record) -> None:
        data = record.to_bytes()
        self.logger.debug(f"[SEND] {record.__class__.__name__} ({len(data)} bytes)")
        self.stream.write(data)
