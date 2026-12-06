"""Phase 3 of a connection: requests in, responses out, until either side ends."""

from __future__ import annotations

import socket
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Optional

from src.nettcp import nmf

if TYPE_CHECKING:
    from classes.handlers.dispatcher import ADWSDispatcher
    from classes.server.protocol import ProtocolHandler


# Answers each record in turn until the client ends, goes quiet or leaves.
def exchange_messages(handler: ProtocolHandler, dispatcher: ADWSDispatcher) -> bool:
    while True:
        record = next_record(handler)
        if record is None:
            return True
        outcome = answer(handler, dispatcher, record)
        if outcome is not None:
            return outcome


# The next record, or None once the client has stayed silent past the idle
# timeout, which is answered with an EndRecord, or has closed the connection.
def next_record(handler: ProtocolHandler) -> Any:
    try:
        return nmf.Record.parse_stream(handler.stream)
    except (socket.timeout, ConnectionResetError, BrokenPipeError):
        handler.logger.debug("[MESSAGES] ⏱ Connection timeout (no more client messages)")
        end_exchange(handler)
        return None
    except (EOFError, OSError):
        handler.logger.info("[MESSAGES] ◀ Connection closed by client\n")
        return None


# Tells a silent client the exchange is over; a client already gone is no error.
def end_exchange(handler: ProtocolHandler) -> None:
    with suppress(Exception):
        handler.logger.info("[MESSAGES] ▶ Sending EndRecord to client")
        handler.send_record(nmf.EndRecord())
        handler.logger.info("[MESSAGES] ✓ EndRecord sent, connection closing\n")


# Acts on one record: None to read the next one, or else the phase's result.
def answer(handler: ProtocolHandler, dispatcher: ADWSDispatcher, record: Any) -> Optional[bool]:
    code = getattr(record, "code", None)
    if code == nmf.PreambleEndRecord.code:
        handler.logger.debug("[MESSAGES] ◀ PreambleEndRecord received, sending PreambleAckRecord")
        handler.send_record(nmf.PreambleAckRecord())
        return None
    if code == nmf.SizedEnvelopedMessageRecord.code:
        respond(handler, dispatcher, record)
        return None
    if code == nmf.EndRecord.code:
        handler.logger.info("[MESSAGES] ◀ EndRecord received from client")
        handler.logger.info("[MESSAGES] ✓ Connection closing\n")
        return True
    handler.logger.warning(f"[MESSAGES] ⚠ Unexpected record code: {code:#04x}")
    return False


# Dispatches one request and sends its response back in a sized record.
def respond(handler: ProtocolHandler, dispatcher: ADWSDispatcher, record: Any) -> None:
    index = handler.request_index
    handler.logger.info(f"\n[MESSAGES] ◀ MESSAGE #{index} received from client")
    handler.logger.info(f"[MESSAGES] Request payload size: {len(record.Payload)} bytes")
    payload = dispatcher.dispatch(record, index)
    handler.logger.info(f"[MESSAGES] ▶ SENDING message #{index} to client")
    handler.send_record(nmf.SizedEnvelopedMessageRecord(Payload=payload, Size=len(payload)))
    handler.logger.info(
        f"[MESSAGES] Response payload size: {len(payload)} bytes (sent to client)\n")
    handler.request_index += 1
