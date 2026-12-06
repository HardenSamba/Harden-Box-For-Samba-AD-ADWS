"""Phase 1 of a connection: the [MS-NMF] preamble, up to the security upgrade."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from src.nettcp import nmf

if TYPE_CHECKING:
    from classes.server.protocol import ProtocolHandler

# The records a client sends before it ends the preamble, by code, with the
# name each one is logged under.
PREAMBLE_RECORDS: Mapping[int, str] = {
    nmf.VersionRecord.code: "VersionRecord",
    nmf.ModeRecord.code: "ModeRecord",
    nmf.ViaRecord.code: "ViaRecord",
    nmf.KnownEncodingRecord.code: "KnownEncodingRecord",
}


# Logs each preamble record up to the one that ends the preamble, then ends it.
def read_preamble(handler: ProtocolHandler) -> bool:
    while True:
        record: Any = nmf.Record.parse_stream(handler.stream)
        code: Any = getattr(record, "code", None)
        if code not in PREAMBLE_RECORDS:
            return end_preamble(handler, record, code)
        handler.logger.info(f"[PREAMBLE] ◀ {PREAMBLE_RECORDS[code]} received from client")


# Keeps an upgrade request for phase 2, or acknowledges a preamble end; any
# other record fails the preamble.
def end_preamble(handler: ProtocolHandler, record: Any, code: Any) -> bool:
    if code == nmf.UpgradeRequestRecord.code:
        handler.logger.info("[PREAMBLE] ◀ UpgradeRequestRecord received (preamble end)")
        handler.pending_upgrade = record
    elif code == nmf.PreambleEndRecord.code:
        handler.logger.info("[PREAMBLE] ◀ PreambleEndRecord received from client")
        handler.logger.info("[PREAMBLE] ▶ Sending PreambleAckRecord to client")
        handler.send_record(nmf.PreambleAckRecord())
    else:
        handler.logger.warning(f"[PREAMBLE] ⚠ Unexpected record code: {code:#04x}")
        return False
    handler.logger.info("[PREAMBLE] ✓ Preamble complete\n")
    return True
