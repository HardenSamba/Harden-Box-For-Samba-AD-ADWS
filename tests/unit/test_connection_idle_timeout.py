"""A session keeps its client's silence for minutes, but only once authenticated.

samba-adws used to end every connection after 10 seconds without a request.
A PowerShell session keeps its connection between cmdlets, so the first
cmdlet typed more than 10 seconds after the previous one failed with a broken
pipe, and a search read at a human pace lost its enumeration context, which
lives in the process serving the connection. The long timeout must not reach
the handshake, though: a peer that never authenticates would then hold a
forked process for minutes.

The phases are stood in for, so the test needs neither a client nor a domain.
"""
from __future__ import annotations

import importlib
import logging
import sys
from types import ModuleType
from typing import Any, Iterator, List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

from classes.server.config import Config

# The directory bindings the dispatcher and the protocol handler import.
BINDINGS = ("ldb", "samba", "samba.param", "samba.credentials", "samba.gensec",
            "samba.auth", "samba.samdb", "samba.dcerpc", "samba.ndr",
            "samba.dsdb", "gssapi")


# The connection module, imported over stubs where the bindings are absent.
#
# The stubs, and every module imported over them, are taken out of
# `sys.modules` afterwards: left there, they would stand in for the real
# bindings in the tests collected after this one, which skip when `ldb` is
# missing and would otherwise run against a stub.
@pytest.fixture(scope="module")
def connection() -> Iterator[ModuleType]:
    before = set(sys.modules)
    stubbed = False
    for name in BINDINGS:
        try:
            importlib.import_module(name)
        except ImportError:
            sys.modules.setdefault(name, MagicMock())
            stubbed = True
    try:
        yield importlib.import_module("classes.server.connection")
    finally:
        for name in set(sys.modules) - before if stubbed else ():
            del sys.modules[name]


class RecordingSocket:
    """Keeps every timeout set on it, in order."""

    def __init__(self) -> None:
        self.timeouts: List[float] = []

    def settimeout(self, value: float) -> None:
        self.timeouts.append(value)


class Phases:
    """Passes the handshake and notes the timeout in force for the messages."""

    def __init__(self, sock: RecordingSocket) -> None:
        self.sock = sock
        self.stream = object()
        self.served_with: Optional[float] = None

    def handle_preamble(self) -> bool:
        return True

    def handle_security(self) -> bool:
        return True

    def handle_messages(self, dispatcher: Any) -> bool:
        self.served_with = self.sock.timeouts[-1]
        return True


# Serves one connection through the stand-ins and returns what it saw.
def run(connection: ModuleType, monkeypatch: pytest.MonkeyPatch,
        authenticated: bool) -> Tuple[List[float], Optional[float], int]:
    sock = RecordingSocket()
    phases = Phases(sock)
    monkeypatch.setattr(connection, "SocketStream", lambda request: request)
    monkeypatch.setattr(connection, "LimitedStream", lambda inner, *rest: inner)
    monkeypatch.setattr(connection, "ProtocolHandler", lambda *args: phases)
    monkeypatch.setattr(connection, "ADWSDispatcher", MagicMock())
    monkeypatch.setattr(connection.identity, "required",
                        lambda *args: object() if authenticated else None)
    handler = connection.ConnectionHandler.__new__(connection.ConnectionHandler)
    handler.request = sock
    handler.client_address = ("192.0.2.1", 49152)
    handler.config = Config()
    handler.logger = logging.getLogger("test_connection_idle_timeout")
    handler.handle()
    return sock.timeouts, phases.served_with, handler.config.server.timeout


def test_an_authenticated_session_is_served_with_the_idle_timeout(
        connection: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    timeouts, served_with, idle = run(connection, monkeypatch, authenticated=True)
    assert timeouts == [connection.HANDSHAKE_TIMEOUT, idle]
    assert served_with == idle


def test_a_client_that_does_not_authenticate_keeps_the_short_timeout(
        connection: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    timeouts, served_with, _ = run(connection, monkeypatch, authenticated=False)
    assert timeouts == [connection.HANDSHAKE_TIMEOUT]
    assert served_with is None


# The values the documentation gives. Five minutes is long enough for a person
# between two cmdlets, and short enough that an idle session does not keep its
# forked process, about 35 MB, for long; the server forks at most 40.
def test_the_timeouts_are_ten_seconds_then_five_minutes(connection: ModuleType) -> None:
    assert connection.HANDSHAKE_TIMEOUT == 10
    assert Config().server.timeout == 300
