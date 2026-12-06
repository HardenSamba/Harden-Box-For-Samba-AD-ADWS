"""A client has a fixed time to authenticate, however it spaces its bytes.

Before authentication the server waited at most 10 seconds for each read, but
nothing bounded the handshake as a whole: a peer that sent one byte every few
seconds kept its forked process, about 35 MB, for as long as it liked, and 40
such peers stopped the listener accepting anyone. `DeadlineSocket` gives every
read of the handshake the per-read timeout or what is left of the deadline,
whichever is shorter, and lifts the deadline once the client has authenticated.

The clock and the socket are stood in for in the first tests; the last one
runs a real connection over a socket pair, so none of them needs a domain.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
from types import ModuleType
from typing import Iterator, List, Optional

import pytest

from classes.server import deadline_socket
from classes.server.config import Config
from classes.server.deadline_socket import DeadlineSocket
from tests.unit.binding_stubs import imported_over_stubs

PER_READ = 10.0
DEADLINE = 30.0
EXPIRED = "the client did not authenticate within 30 seconds"


class Clock:
    """A monotonic clock that only moves when told to."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeSocket:
    """Records the timeouts set on it; each read returns a byte or times out."""

    def __init__(self, times_out: bool = False) -> None:
        self.timeouts: List[Optional[float]] = []
        self.reads = 0
        self.times_out = times_out

    def settimeout(self, value: Optional[float]) -> None:
        self.timeouts.append(value)

    def recv(self, count: int) -> bytes:
        self.reads += 1
        if self.times_out:
            raise TimeoutError("timed out")
        return b"x"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(deadline_socket, "monotonic", fake)
    return fake


# A guarded socket over a fake one, as the connection builds it.
def guarded(sock: FakeSocket) -> DeadlineSocket:
    return DeadlineSocket(sock, PER_READ, DEADLINE)  # type: ignore[arg-type]


def test_a_read_far_from_the_deadline_waits_the_per_read_timeout(clock: Clock) -> None:
    sock = FakeSocket()
    guard = guarded(sock)
    clock.now += 5
    assert guard.recv(1) == b"x"
    assert sock.timeouts == [PER_READ, PER_READ]


def test_a_read_near_the_deadline_waits_only_what_is_left(clock: Clock) -> None:
    sock = FakeSocket()
    guard = guarded(sock)
    clock.now += 26
    guard.recv(1)
    assert sock.timeouts[-1] == pytest.approx(4.0)


# The case the per-read timeout missed: every read is answered quickly, yet the
# handshake never ends. The deadline stops it without reading any further.
def test_a_peer_that_trickles_bytes_is_stopped_at_the_deadline(clock: Clock) -> None:
    sock = FakeSocket()
    guard = guarded(sock)
    for _ in range(3):
        clock.now += 9
        guard.recv(1)
    clock.now += 9
    with pytest.raises(TimeoutError, match=EXPIRED):
        guard.recv(1)
    assert sock.reads == 3


def test_a_read_the_deadline_cuts_short_says_so(clock: Clock) -> None:
    guard = guarded(FakeSocket(times_out=True))
    clock.now += 25
    with pytest.raises(TimeoutError, match=EXPIRED):
        guard.recv(1)


# A silent peer early in the handshake hits the per-read timeout, as before;
# the message must not blame a deadline that has not passed.
def test_a_read_the_per_read_timeout_cuts_short_stays_a_plain_timeout(clock: Clock) -> None:
    guard = guarded(FakeSocket(times_out=True))
    with pytest.raises(TimeoutError) as raised:
        guard.recv(1)
    assert str(raised.value) == "timed out"


# Authentication lifts the deadline: a session may stay open for hours as long
# as its client speaks within the idle timeout.
def test_an_authenticated_session_has_no_deadline(clock: Clock) -> None:
    sock = FakeSocket()
    guard = guarded(sock)
    guard.authenticated(300)
    clock.now += 3600
    assert guard.recv(1) == b"x"
    assert sock.timeouts == [PER_READ, 300]


# The connection module, imported over stubs where the bindings are absent.
@pytest.fixture(scope="module")
def connection() -> Iterator[ModuleType]:
    with imported_over_stubs("classes.server.connection") as module:
        yield module


# The values the documentation gives: 10 seconds for each read, 30 for the
# whole handshake, the default channelInitializationTimeout of WCF.
def test_the_handshake_has_ten_seconds_a_read_and_thirty_in_all(
        connection: ModuleType) -> None:
    assert connection.HANDSHAKE_TIMEOUT == 10
    assert connection.HANDSHAKE_DEADLINE == 30


# Sends a preamble whose Via address announces 100 bytes, then one byte every
# 50 ms: each read is answered well within its timeout, and the address would
# take five seconds to arrive.
def trickle(sock: socket.socket, stop: threading.Event) -> None:
    try:
        sock.sendall(bytes([0x00, 0x01, 0x00, 0x01, 0x02, 0x02, 100]))
        while not stop.wait(0.05):
            sock.sendall(b"a")
    except OSError:
        pass


def test_a_trickling_peer_is_disconnected_at_the_deadline(
        connection: ModuleType, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    from src.nettcp import nmf
    nmf.register_types()
    monkeypatch.setattr(connection, "HANDSHAKE_TIMEOUT", 0.3)
    monkeypatch.setattr(connection, "HANDSHAKE_DEADLINE", 0.5)
    server_end, client_end = socket.socketpair()
    stop = threading.Event()
    peer = threading.Thread(target=trickle, args=(client_end, stop), daemon=True)
    peer.start()
    handler = connection.ConnectionHandler.__new__(connection.ConnectionHandler)
    handler.request = server_end
    handler.client_address = ("192.0.2.1", 49152)
    handler.config = Config()
    handler.logger = logging.getLogger("test_handshake_deadline")
    started = time.monotonic()
    try:
        with caplog.at_level(logging.INFO, logger="test_handshake_deadline"):
            handler.handle()
        elapsed = time.monotonic() - started
    finally:
        stop.set()
        server_end.close()
        peer.join(2)
        client_end.close()
    assert 0.4 < elapsed < 2.0
    assert "did not authenticate within 0.5 seconds" in caplog.text
    assert "Preamble negotiation failed" in caplog.text
