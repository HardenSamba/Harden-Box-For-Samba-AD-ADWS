#!/usr/bin/env python3
"""UndeleteRequest: a deleted object is restored under a live parent only.

A plain Restore goes back to lastKnownParent. When that parent is itself
deleted, stock Samba (and HardenSamba without "harden:recycle bin") takes the
undelete modify and makes the object live inside CN=Deleted Objects; AD refuses
it with ERROR_DS_NO_PARENT_OBJECT. The server checks the parent first, with a
base search carrying no visibility control, so that only a live parent is
found. The fake directory records the searches and the modify.
"""
from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest

from tests.unit.fsmo_fakes import DOMAIN, Dn, LdbError, over_fake_ldb

ERR_NO_SUCH_OBJECT = 32
OU = f"OU=Sales,{DOMAIN}"
DELETED = f"CN=Ann\\0ADEL:1234,CN=Deleted Objects,{DOMAIN}"
TARGET = f"CN=Ann,{OU}"


class ParentDn(Dn):
    """A fake DN that also knows its parent."""

    def parent(self) -> "ParentDn":
        return ParentDn(None, self.text.split(",", 1)[1])


class Entry(dict):  # type: ignore[type-arg]
    """A search result: its attributes and its DN."""

    def __init__(self, dn: str, attrs: Dict[str, Any]) -> None:
        super().__init__(attrs)
        self.dn = ParentDn(None, dn)


class UndeleteSamDB:
    """A deleted user under DELETED; the OU is live, deleted, or the search
    for it fails with `parent_error`."""

    def __init__(self, parent_live: bool, parent_error: Optional[Exception] = None) -> None:
        self.parent_live = parent_live
        self.parent_error = parent_error
        self.searches: List[Tuple[str, Optional[List[str]]]] = []
        self.modifies: List[Any] = []

    def search(self, base: Any = "", scope: int = 0, attrs: Optional[List[str]] = None,
               controls: Optional[List[str]] = None) -> List[Entry]:
        self.searches.append((str(base), controls))
        if str(base) == DELETED:
            return [Entry(DELETED, {"isDeleted": "TRUE", "lastKnownParent": OU})]
        if self.parent_error is not None:
            raise self.parent_error
        return [Entry(OU, {"objectClass": "organizationalUnit"})] if self.parent_live else []

    def modify(self, message: Any, controls: Optional[List[str]] = None) -> None:
        self.modifies.append(message)


# The undelete and exception modules over a fake ldb whose DNs have a parent.
@pytest.fixture(scope="module")
def modules() -> Iterator[Tuple[Any, Any]]:
    names = ("classes.directory.undelete_request", "classes.faults.exceptions")
    with over_fake_ldb(*names) as (undelete, exceptions):
        undelete.ldb.Dn = ParentDn
        undelete.ldb.ERR_NO_SUCH_OBJECT = ERR_NO_SUCH_OBJECT
        yield undelete, exceptions


# Restores DELETED to TARGET, as Restore-ADObject -TargetPath would ask.
def restore(modules: Tuple[Any, Any], samdb: UndeleteSamDB) -> str:
    entries = [{"name": "isDeleted", "operation": "delete", "values": []},
               {"name": "distinguishedName", "operation": "replace", "values": [TARGET]}]
    restored: str = modules[0].UndeleteRequest(samdb, None).restore(DELETED, entries)
    return restored


# A live parent: one undelete modify, after a parent search with no control.
def test_restore_under_a_live_parent(modules: Tuple[Any, Any]) -> None:
    samdb = UndeleteSamDB(parent_live=True)
    assert restore(modules, samdb) == TARGET
    assert (OU, None) in samdb.searches
    assert len(samdb.modifies) == 1


# A deleted parent is not seen without show_deleted: no modify, and the
# refusal carries ERROR_DS_NO_PARENT_OBJECT.
@pytest.mark.parametrize("error", [None, LdbError(ERR_NO_SUCH_OBJECT, "No such Base DN")])
def test_a_deleted_parent_is_refused_with_no_parent_object(
        modules: Tuple[Any, Any], error: Optional[Exception]) -> None:
    samdb = UndeleteSamDB(parent_live=False, parent_error=error)
    with pytest.raises(modules[1].ADWSObjectNotFoundException) as refused:
        restore(modules, samdb)
    assert refused.value.code == 0x2089
    assert str(refused.value).startswith("00002089:") and OU in str(refused.value)
    assert samdb.modifies == []


# Any other failure of the parent search is the directory's, passed on as is.
def test_another_parent_search_error_is_passed_on(modules: Tuple[Any, Any]) -> None:
    samdb = UndeleteSamDB(parent_live=False, parent_error=LdbError(1, "operations error"))
    with pytest.raises(LdbError):
        restore(modules, samdb)
    assert samdb.modifies == []
