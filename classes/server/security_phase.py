"""Phase 2 of a connection: the security upgrade and the GSSAPI negotiation."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.nettcp import nmf
from src.nettcp.stream.gssapi import GENSECStream

from classes.server import upgrade_check

if TYPE_CHECKING:
    from classes.server.protocol import ProtocolHandler


# The upgrade request the preamble ended on, or else the next record read.
def upgrade_request(handler: ProtocolHandler) -> Any:
    record = handler.pending_upgrade
    handler.pending_upgrade = None
    return record if record else nmf.Record.parse_stream(handler.stream)


# Grants the Negotiate upgrade and runs GSSAPI over it, after which the stream
# is sealed. Any other record, or any other upgrade, ends the connection.
def negotiate_security(handler: ProtocolHandler) -> bool:
    record = upgrade_request(handler)
    code = getattr(record, "code", None)
    if code != nmf.UpgradeRequestRecord.code:
        handler.logger.error(f"[SECURITY] ✗ Expected UpgradeRequestRecord, got {code:#04x}")
        return False
    handler.logger.info("[SECURITY] ◀ UpgradeRequestRecord received from client")
    if not upgrade_check.is_supported(record):
        return refuse_upgrade(handler, record)
    handler.logger.info("[SECURITY] ▶ Sending UpgradeResponseRecord to client")
    handler.send_record(nmf.UpgradeResponseRecord())
    handler.logger.info("[SECURITY] → Starting GSSAPI negotiation...")
    handler.stream = GENSECStream(handler.stream)
    handler.stream.negotiate_server()
    handler.negotiated = True
    handler.logger.info("[SECURITY] ✓ GSSAPI negotiation completed\n")
    return True


# Answers an unsupported upgrade with a fault record and nothing granted, as
# [MC-NMF] 3.1.4.7 has it, and logs the peer with the value it asked for.
def refuse_upgrade(handler: ProtocolHandler, record: Any) -> bool:
    handler.logger.warning(
        f"[SECURITY] ✗ {handler.peer} requested an unsupported upgrade: "
        f"{upgrade_check.describe(record)}")
    handler.send_record(upgrade_check.fault_record())
    return False
