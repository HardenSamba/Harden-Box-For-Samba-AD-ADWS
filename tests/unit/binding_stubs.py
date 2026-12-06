"""Imports a server module over stubs where the directory bindings are absent."""
from __future__ import annotations

import importlib
import sys
from contextlib import contextmanager
from types import ModuleType
from typing import Iterator
from unittest.mock import MagicMock

# The directory bindings the dispatcher and the protocol handler import.
BINDINGS = ("ldb", "samba", "samba.param", "samba.credentials", "samba.gensec",
            "samba.auth", "samba.samdb", "samba.dcerpc", "samba.ndr",
            "samba.dsdb", "gssapi")


# The named module, imported over stubs for whichever bindings are missing.
#
# The stubs, and every module imported over them, are taken out of
# `sys.modules` afterwards: left there, they would stand in for the real
# bindings in the tests collected after this one, which skip when `ldb` is
# missing and would otherwise run against a stub. Use it from a module-scoped
# fixture, so the removal happens once the module's tests are done.
@contextmanager
def imported_over_stubs(module: str) -> Iterator[ModuleType]:
    before = set(sys.modules)
    stubbed = False
    for name in BINDINGS:
        try:
            importlib.import_module(name)
        except ImportError:
            sys.modules.setdefault(name, MagicMock())
            stubbed = True
    try:
        yield importlib.import_module(module)
    finally:
        for name in set(sys.modules) - before if stubbed else ():
            del sys.modules[name]
