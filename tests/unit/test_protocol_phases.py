"""The three net.tcp phases, driven record by record without a client.

`ProtocolHandler` was split so that each phase fits the coding standard. These
tests pin what each phase reads, writes and returns, and what it lets through,
so that the split, and any later one, changes nothing a client sees. They ran
unchanged against the handler before the split.
"""
from __future__ import annotations

import logging
import socket
from types import ModuleType
from typing import Any, Iterator, List, Optional, Tuple

import pytest

from src.nettcp import nmf

from tests.unit.binding_stubs import imported_over_stubs

nmf.register_types()

PEER = "10.0.0.5:52344"
NEGOTIATE = "application/negotiate"


# The protocol module, imported over stubs where the bindings are absent.
@pytest.fixture(scope="module")
def protocol() -> Iterator[ModuleType]:
    with imported_over_stubs("classes.server.protocol") as module:
        yield module


class ScriptedStream:
    """Serves encoded records, then raises what the script ends on."""

    def __init__(self, records: List[Any], end: BaseException) -> None:
        self._data = b"".join(bytes(record.to_bytes()) for record in records)
        self._end = end
        self.written: List[bytes] = []

    def read(self, count: Optional[int] = None) -> bytes:
        if not self._data:
            raise self._end
        size = len(self._data) if count is None else count
        data, self._data = self._data[:size], self._data[size:]
        return data

    def write(self, data: bytes) -> None:
        self.written.append(bytes(data))


class Dispatcher:
    """Answers every request with a payload naming its index."""

    def __init__(self, failure: Optional[Exception] = None) -> None:
        self.requests: List[Tuple[bytes, int]] = []
        self._failure = failure

    def dispatch(self, record: Any, index: int) -> bytes:
        if self._failure is not None:
            raise self._failure
        self.requests.append((bytes(record.Payload), index))
        return f"response {index}".encode("ascii")


# A handler reading the given records, and the stream it writes to.
def handler(protocol: ModuleType, records: List[Any],
            end: Optional[BaseException] = None) -> Tuple[Any, ScriptedStream]:
    stream = ScriptedStream(records, end or EOFError("no more data"))
    log = logging.getLogger("test.protocol")
    log.addHandler(logging.NullHandler())
    return protocol.ProtocolHandler(stream, log, PEER), stream


# The preamble a .NET client sends before it asks for the upgrade.
def preamble() -> List[Any]:
    via = "net.tcp://dc.example.test:9389/ActiveDirectoryWebServices/Windows/Resource"
    return [nmf.VersionRecord(MajorVersion=1, MinorVersion=0),
            nmf.ModeRecord(Mode=nmf.Mode.DUPLEX),
            nmf.ViaRecord(ViaLength=len(via), Via=via),
            nmf.KnownEncodingRecord(Encoding=nmf.KnownEncoding.BINARY_DICT)]


def upgrade(value: str = NEGOTIATE) -> Any:
    return nmf.UpgradeRequestRecord(UpgradeProtocolLength=len(value), UpgradeProtocol=value)


def request(payload: bytes) -> Any:
    return nmf.SizedEnvelopedMessageRecord(Size=len(payload), Payload=payload)


def sent(stream: ScriptedStream) -> bytes:
    return b"".join(stream.written)


# The upgrade request ends the preamble and is kept for phase 2, unanswered.
def test_the_preamble_ends_on_the_upgrade_request(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, preamble() + [upgrade()])
    assert phases.handle_preamble() is True
    assert phases.pending_upgrade.UpgradeProtocol == NEGOTIATE
    assert stream.written == []


# A preamble end is acknowledged, and nothing more is read.
def test_a_preamble_end_is_acknowledged(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, preamble() + [nmf.PreambleEndRecord(), nmf.EndRecord()])
    assert phases.handle_preamble() is True
    assert stream.written == [nmf.PreambleAckRecord().to_bytes()]
    assert phases.pending_upgrade is None


def test_a_record_out_of_place_fails_the_preamble(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, preamble() + [nmf.EndRecord()])
    assert phases.handle_preamble() is False
    assert stream.written == []


# A stream that stops mid-preamble fails the phase, logged, rather than the process.
def test_an_error_while_reading_fails_the_phase(
        protocol: ModuleType, caplog: pytest.LogCaptureFixture) -> None:
    phases, _ = handler(protocol, preamble())
    with caplog.at_level(logging.ERROR, logger="test.protocol"):
        assert phases.handle_preamble() is False
    assert any(r.getMessage().startswith("[PREAMBLE] ✗ Error") for r in caplog.records)


# A length over the ceiling is the connection's to log as a refusal, from any phase.
def test_a_length_over_the_ceiling_goes_through_every_phase(
        protocol: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nmf, "MAX_MESSAGE_SIZE", 16)
    oversized = "x" * 17
    phases, _ = handler(protocol, [nmf.ViaRecord(ViaLength=17, Via=oversized)])
    with pytest.raises(nmf.MessageSizeExceeded):
        phases.handle_preamble()
    phases, _ = handler(protocol, [upgrade(oversized)])
    with pytest.raises(nmf.MessageSizeExceeded):
        phases.handle_security()
    phases, _ = handler(protocol, [request(b"y" * 17)])
    with pytest.raises(nmf.MessageSizeExceeded):
        phases.handle_messages(Dispatcher())


# Phase 2 reads the next record when the preamble did not end on an upgrade.
def test_security_reads_the_upgrade_when_none_is_pending(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, [nmf.EndRecord()])
    assert phases.handle_security() is False
    assert stream.written == []


# The pending request is used once and then forgotten.
def test_the_pending_upgrade_is_taken_by_phase_two(
        protocol: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    negotiated: List[Any] = []
    monkeypatch.setattr(protocol.ProtocolHandler, "send_record",
                        lambda self, record: negotiated.append(record))
    phases, _ = handler(protocol, preamble() + [upgrade()])
    phases.handle_preamble()
    phases.stream = _Negotiating(phases.stream)
    monkeypatch.setattr(_security_module(protocol), "GENSECStream", lambda inner: inner)
    assert phases.handle_security() is True
    assert phases.pending_upgrade is None
    assert phases.negotiated is True
    assert [type(r).__name__ for r in negotiated] == ["UpgradeResponseRecord"]


class _Negotiating:
    """Stands in for the GSSAPI stream, whose negotiation always succeeds."""

    def __init__(self, inner: ScriptedStream) -> None:
        self.inner = inner
        self.negotiated = False

    def negotiate_server(self) -> None:
        self.negotiated = True


# The module that wraps the stream in GSSAPI, wherever the split puts it.
def _security_module(protocol: ModuleType) -> Any:
    import importlib
    for name in ("classes.server.security_phase", "classes.server.protocol"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        if hasattr(module, "GENSECStream"):
            return module
    raise AssertionError("no module wraps the stream in GSSAPI")


# Requests are dispatched in order and answered in sized records, until the end.
def test_messages_are_dispatched_and_answered_until_the_end(protocol: ModuleType) -> None:
    dispatcher = Dispatcher()
    phases, stream = handler(protocol, [request(b"first"), nmf.PreambleEndRecord(),
                                        request(b"second"), nmf.EndRecord()])
    assert phases.handle_messages(dispatcher) is True
    assert dispatcher.requests == [(b"first", 0), (b"second", 1)]
    assert phases.request_index == 2
    assert stream.written == [request(b"response 0").to_bytes(),
                              nmf.PreambleAckRecord().to_bytes(),
                              request(b"response 1").to_bytes()]


# A client silent past the idle timeout is sent an EndRecord, and the phase passes.
def test_a_silent_client_is_sent_an_end_record(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, [], socket.timeout("timed out"))
    assert phases.handle_messages(Dispatcher()) is True
    assert stream.written == [nmf.EndRecord().to_bytes()]


# The EndRecord to a client already gone fails quietly.
def test_an_end_record_that_cannot_be_sent_is_not_an_error(
        protocol: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    phases, stream = handler(protocol, [], ConnectionResetError())
    monkeypatch.setattr(stream, "write", _broken_pipe)
    assert phases.handle_messages(Dispatcher()) is True


def _broken_pipe(data: bytes) -> None:
    raise BrokenPipeError()


# A client that closes the connection ends the phase without an EndRecord.
def test_a_closed_connection_ends_the_phase(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, [], EOFError())
    assert phases.handle_messages(Dispatcher()) is True
    assert stream.written == []


def test_an_unexpected_record_fails_the_exchange(protocol: ModuleType) -> None:
    phases, stream = handler(protocol, [upgrade()])
    assert phases.handle_messages(Dispatcher()) is False
    assert stream.written == []


# A request the dispatcher cannot answer fails the phase, logged.
def test_a_dispatch_failure_fails_the_exchange(
        protocol: ModuleType, caplog: pytest.LogCaptureFixture) -> None:
    phases, stream = handler(protocol, [request(b"first")])
    with caplog.at_level(logging.ERROR, logger="test.protocol"):
        assert phases.handle_messages(Dispatcher(RuntimeError("boom"))) is False
    assert stream.written == []
    assert any("[MESSAGES] ✗ Error: boom" in r.getMessage() for r in caplog.records)
