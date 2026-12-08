"""A stand-in `ldb` module and a two-DC directory for the FSMO move tests.

The move is samba-tool's, so what matters is which writes reach Samba, in which
order and in which transaction. The fakes record exactly that, and play the
part of Samba's rootdse module and replication service for a transfer.
"""
from __future__ import annotations

import importlib
import sys
from contextlib import contextmanager
from types import ModuleType
from typing import Any, Dict, Iterator, List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

DOMAIN = "DC=example,DC=test"
CONFIG = f"CN=Configuration,{DOMAIN}"
SCHEMA = f"CN=Schema,{CONFIG}"
SERVERS = f"CN=Servers,CN=Default-First-Site-Name,CN=Sites,{CONFIG}"
# The DC serving the request, and another one: the old code gave every role to
# whichever nTDSDSA its subtree search found first.
OWN = f"CN=NTDS Settings,CN=DC1,{SERVERS}"
OTHER = f"CN=NTDS Settings,CN=DC2,{SERVERS}"
DOMAIN_SID = bytes.fromhex("010400000000000515000000a1b2c3d4e5f60718293a4b5c")

ROLE_DNS: Dict[str, str] = {
    "PDCEmulator": DOMAIN,
    "RIDMaster": f"CN=RID Manager$,CN=System,{DOMAIN}",
    "InfrastructureMaster": f"CN=Infrastructure,{DOMAIN}",
    "SchemaMaster": SCHEMA,
    "DomainNamingMaster": f"CN=Partitions,{CONFIG}",
}
BECOME: Dict[str, str] = {
    "becomePdc": "PDCEmulator",
    "becomeRidMaster": "RIDMaster",
    "becomeInfrastructureMaster": "InfrastructureMaster",
    "becomeSchemaMaster": "SchemaMaster",
    "becomeDomainMaster": "DomainNamingMaster",
}
NAMING_CONTEXTS = {
    "defaultNamingContext": DOMAIN,
    "configurationNamingContext": CONFIG,
    "schemaNamingContext": SCHEMA,
}

ERR_INSUFFICIENT_ACCESS_RIGHTS = 50
ERR_UNAVAILABLE = 52
ERR_UNWILLING_TO_PERFORM = 53
ERR_ENTRY_ALREADY_EXISTS = 68
FLAG_MOD_REPLACE = 2

# The bindings the handler's import chain needs, imported for real when they
# exist so that they are bound to the real ldb before the fake replaces it.
BINDINGS = ("samba", "samba.param", "samba.credentials", "samba.gensec",
            "samba.auth", "samba.samdb", "samba.dcerpc", "samba.ndr",
            "samba.dsdb", "gssapi")


class LdbError(Exception):
    """ldb's error: (code, message)."""


class Dn:
    """A DN compared without regard to case, as ldb_dn_compare does."""

    def __init__(self, db: Any, text: str) -> None:
        self.text = text

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Dn) and self.text.lower() == other.text.lower()

    def __hash__(self) -> int:
        return hash(self.text.lower())

    def __str__(self) -> str:
        return self.text


class MessageElement:
    """The values, flag and name of one attribute change."""

    def __init__(self, values: List[bytes], flags: int, name: str) -> None:
        self.values = list(values)
        self.flags = flags
        self.name = name


class Message(dict):
    """A modify request: its DN and its elements by name."""

    def __init__(self, dn: Optional[Dn] = None) -> None:
        super().__init__()
        self.dn = dn


# The fake `ldb` module. Attributes it does not define are mocks, so modules
# imported over it that only name an ldb constant still load.
def fake_ldb() -> ModuleType:
    module = ModuleType("ldb")
    values: Dict[str, Any] = {
        "LdbError": LdbError, "Dn": Dn, "Message": Message,
        "MessageElement": MessageElement, "SCOPE_BASE": 0, "SCOPE_ONELEVEL": 1,
        "SCOPE_SUBTREE": 2, "FLAG_MOD_ADD": 1, "FLAG_MOD_REPLACE": FLAG_MOD_REPLACE,
        "FLAG_MOD_DELETE": 3, "ERR_ENTRY_ALREADY_EXISTS": ERR_ENTRY_ALREADY_EXISTS,
        "ERR_INSUFFICIENT_ACCESS_RIGHTS": ERR_INSUFFICIENT_ACCESS_RIGHTS,
        "ERR_UNAVAILABLE": ERR_UNAVAILABLE,
    }
    for name, value in values.items():
        setattr(module, name, value)
    setattr(module, "__getattr__", lambda name: MagicMock(name=f"ldb.{name}"))
    return module


class FakeSamDB:
    """One DC's directory, as SamDB shows it to a caller of this server.

    `owners` maps each role object to the nTDSDSA its fSMORoleOwner names.
    `transfer` is what Samba does with a rootDSE become* modify: "moves" hands
    the role to this DC, "silent" succeeds and changes nothing, and an exception
    is raised as the modify's failure. `log` records every write, transaction
    step and RID Set creation in order.
    """

    def __init__(self, owners: Dict[str, Optional[str]]) -> None:
        self.owners: Dict[str, Optional[str]] = dict(owners)
        self.transfer: Any = "moves"
        self.rid_set_error: Optional[Exception] = None
        self.write_error: Optional[Exception] = None
        self.rodc = False
        self.log: List[Tuple[Any, ...]] = []
        self._snapshot: Optional[Dict[str, Optional[str]]] = None

    def search(self, base: str = "", scope: int = 0, attrs: Optional[List[str]] = None,
               expression: Optional[str] = None) -> List[Dict[str, List[bytes]]]:
        wanted = attrs or []
        if base == "":
            return [{a: [NAMING_CONTEXTS[a].encode()] for a in wanted if a in NAMING_CONTEXTS}]
        if wanted == ["objectSid"]:
            return [{"objectSid": [DOMAIN_SID]}]
        if base not in self.owners:
            raise LdbError(32, f"No such Base DN: {base}")
        owner = self.owners[base]
        return [{"fSMORoleOwner": [owner.encode()]} if owner else {}]

    def modify(self, message: Message) -> None:
        changes = {name: (element.values, element.flags) for name, element in message.items()}
        self.log.append(("modify", str(message.dn), changes))
        if str(message.dn) == "":
            self._become(changes)
            return
        if self.write_error is not None:
            raise self.write_error
        self.owners[str(message.dn)] = changes["fSMORoleOwner"][0][0].decode()

    def _become(self, changes: Dict[str, Any]) -> None:
        if isinstance(self.transfer, Exception):
            raise self.transfer
        if self.transfer == "moves":
            (name,) = changes
            self.owners[ROLE_DNS[BECOME[name]]] = OWN

    def get_dsServiceName(self) -> str:
        return OWN

    def am_rodc(self) -> bool:
        return self.rodc

    def create_own_rid_set(self) -> None:
        self.log.append(("rid_set",))
        if self.rid_set_error is not None:
            raise self.rid_set_error

    def transaction_start(self) -> None:
        self.log.append(("start",))
        self._snapshot = dict(self.owners)

    def transaction_commit(self) -> None:
        self.log.append(("commit",))
        self._snapshot = None

    def transaction_cancel(self) -> None:
        self.log.append(("cancel",))
        assert self._snapshot is not None
        self.owners = self._snapshot
        self._snapshot = None

    def writes(self) -> List[Tuple[Any, ...]]:
        """The modifies alone, as (DN, changes)."""
        return [entry[1:] for entry in self.log if entry[0] == "modify"]


class FakeSambaDB:
    """classes.directory.SambaDB over a FakeSamDB."""

    def __init__(self, samdb: FakeSamDB) -> None:
        self.db = samdb

    def naming_context(self, kind: str = "defaultNamingContext") -> str:
        return NAMING_CONTEXTS[kind]


# A directory where DC2 holds every role, the case a move is for.
def held_by_other() -> FakeSamDB:
    return FakeSamDB({dn: OTHER for dn in ROLE_DNS.values()})


# Imports the named modules over the fake `ldb`, then puts everything back.
#
# The real bindings are imported first where they exist, so that they stay
# bound to the real ldb; missing ones are mocks. Every `classes` module is
# dropped from the cache for the duration, so that the code under test and the
# package imports it triggers all see the fake.
@contextmanager
def over_fake_ldb(*names: str) -> Iterator[List[ModuleType]]:
    with pytest.MonkeyPatch.context() as patch:
        for binding in ("ldb",) + BINDINGS:
            try:
                importlib.import_module(binding)
            except ImportError:
                patch.setitem(sys.modules, binding, MagicMock(name=binding))
        before = set(sys.modules)
        patch.setitem(sys.modules, "ldb", fake_ldb())
        for cached in [m for m in sys.modules if m == "classes" or m.startswith("classes.")]:
            patch.delitem(sys.modules, cached)
        try:
            yield [importlib.import_module(name) for name in names]
        finally:
            for name in set(sys.modules) - before:
                del sys.modules[name]
