"""The client socket, with a deadline on the handshake as a whole."""

import socket
from time import monotonic
from typing import Optional


# Wraps the client socket. Until the client has authenticated, each read waits
# at most the per-read timeout and never past the handshake deadline, so a
# peer that sends a byte now and then cannot keep its process.
class DeadlineSocket:

    # Starts the handshake clock: the deadline counts from the connection.
    def __init__(self, sock: socket.socket, timeout: float, deadline: float) -> None:
        self._socket = sock
        self._timeout = timeout
        self._deadline: Optional[float] = monotonic() + deadline
        self._expired = f"the client did not authenticate within {deadline:g} seconds"
        sock.settimeout(timeout)

    # Reads what the peer sent. A read the deadline cuts short, or one asked
    # for once it has passed, raises a timeout that says so.
    def recv(self, count: int) -> bytes:
        if self._deadline is None:
            return self._socket.recv(count)
        left = self._deadline - monotonic()
        if left <= 0:
            raise TimeoutError(self._expired)
        self._socket.settimeout(min(self._timeout, left))
        try:
            return self._socket.recv(count)
        except TimeoutError:
            if left > self._timeout:
                raise
            raise TimeoutError(self._expired) from None

    # Sends a whole record, within the timeout of the current phase.
    def sendall(self, data: bytes) -> None:
        self._socket.sendall(data)

    # Closes the socket.
    def close(self) -> None:
        self._socket.close()

    # Ends the handshake: no deadline any more, and each read waits up to the
    # idle timeout of an authenticated session.
    def authenticated(self, idle_timeout: float) -> None:
        self._deadline = None
        self._timeout = idle_timeout
        self._socket.settimeout(idle_timeout)
