"""The idle timeout and the cap on connections come from the configuration file.

Both were fixed in the code: the idle timeout of an authenticated session at
300 seconds, and the number of connections served at once at 40, the default
`socketserver` gives `ForkingMixIn.max_children`. A `max_connections` setting
of 128 existed but nothing read it. Each connection is a forked process of
about 35 MB, so these are the two numbers an administrator sizes the service
with; they are now `ADWS_IDLE_TIMEOUT` and `ADWS_MAX_CONNECTIONS`, checked when
the service starts.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from types import ModuleType
from typing import Dict, Iterator

import pytest

from classes.server.config import Config
from classes.server.server_config import DEFAULT_IDLE_TIMEOUT, DEFAULT_MAX_CONNECTIONS
from tests.unit.binding_stubs import imported_over_stubs

ROOT = Path(__file__).resolve().parents[2]
VARIABLES = ("ADWS_IDLE_TIMEOUT", "ADWS_MAX_CONNECTIONS")


@pytest.fixture
def unset(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


# Unchanged for an installation that sets neither variable: five minutes, and
# the 40 children the server forked before the setting was read.
def test_the_defaults_are_five_minutes_and_forty_connections(
        unset: pytest.MonkeyPatch) -> None:
    server = Config().server
    assert (server.timeout, server.max_connections) == (300, 40)


def test_the_configuration_file_sets_both(unset: pytest.MonkeyPatch) -> None:
    unset.setenv("ADWS_IDLE_TIMEOUT", "900")
    unset.setenv("ADWS_MAX_CONNECTIONS", " 80 ")
    server = Config().server
    assert (server.timeout, server.max_connections) == (900, 80)


# systemd passes `NAME=` as an empty value; it means the default, not zero.
def test_an_empty_value_keeps_the_default(unset: pytest.MonkeyPatch) -> None:
    unset.setenv("ADWS_IDLE_TIMEOUT", "")
    unset.setenv("ADWS_MAX_CONNECTIONS", "")
    server = Config().server
    assert (server.timeout, server.max_connections) == (300, 40)


# A value the server cannot use stops the start with the variable named. Left
# through, 0 seconds would fail every read at once, more than a day would keep
# a vanished client's process that long, and 0 connections would leave the
# listener waiting forever for a free place.
@pytest.mark.parametrize("name, value", [
    ("ADWS_IDLE_TIMEOUT", "0"),
    ("ADWS_IDLE_TIMEOUT", "-5"),
    ("ADWS_IDLE_TIMEOUT", "1.5"),
    ("ADWS_IDLE_TIMEOUT", "5m"),
    ("ADWS_IDLE_TIMEOUT", "86401"),
    ("ADWS_IDLE_TIMEOUT", "²"),
    ("ADWS_MAX_CONNECTIONS", "0"),
    ("ADWS_MAX_CONNECTIONS", "1001"),
    ("ADWS_MAX_CONNECTIONS", "forty"),
])
def test_a_value_out_of_range_stops_the_start(
        unset: pytest.MonkeyPatch, name: str, value: str) -> None:
    unset.setenv(name, value)
    with pytest.raises(ValueError, match=rf"^{name}="):
        Config()


def test_the_bounds_are_accepted(unset: pytest.MonkeyPatch) -> None:
    unset.setenv("ADWS_IDLE_TIMEOUT", "86400")
    unset.setenv("ADWS_MAX_CONNECTIONS", "1")
    server = Config().server
    assert (server.timeout, server.max_connections) == (86400, 1)


# The variables of the shipped configuration file, as systemd reads them.
def shipped() -> Dict[str, str]:
    text = (ROOT / "debian" / "samba-adws.conf").read_text(encoding="utf-8")
    return dict(re.findall(r"^(ADWS_[A-Z_]+)=(.*)$", text, flags=re.M))


# The file an administrator edits names both settings, at the code's defaults.
def test_the_shipped_configuration_file_names_both_at_their_defaults() -> None:
    variables = shipped()
    assert variables["ADWS_IDLE_TIMEOUT"] == str(DEFAULT_IDLE_TIMEOUT)
    assert variables["ADWS_MAX_CONNECTIONS"] == str(DEFAULT_MAX_CONNECTIONS)


# The server module, imported over stubs where the bindings are absent.
@pytest.fixture(scope="module")
def server_module() -> Iterator[ModuleType]:
    with imported_over_stubs("classes.server.server") as module:
        yield module


# The listener forks at most the configured number of children, and each one
# serves its connection with the server's own configuration and logger.
def test_the_listener_forks_at_most_max_connections(
        server_module: ModuleType, unset: pytest.MonkeyPatch) -> None:
    unset.setenv("ADWS_HOST", "127.0.0.1")
    unset.setenv("ADWS_PORT", "0")
    unset.setenv("ADWS_MAX_CONNECTIONS", "7")
    unset.setattr(server_module.ADWSServer, "_verify_ldb_backends", lambda self: None)
    config = Config()
    logger = logging.getLogger("test_connection_settings")
    unset.setattr(config, "get_logger", lambda name: logger)
    server = server_module.ADWSServer(config)
    try:
        handler = server.server.RequestHandlerClass
        assert server.server.max_children == 7
        assert issubclass(handler, server_module.ConnectionHandler)
        assert handler.config is config
        assert handler.logger is logger
    finally:
        server.server.server_close()
