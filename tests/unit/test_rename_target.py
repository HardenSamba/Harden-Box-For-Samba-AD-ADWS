#!/usr/bin/env python3
"""The name a rename or a move produces, and the password change's opaque.

`Move-ADObject` sends only `container-hierarchy-parent`, and the Python client's
`rename` sends only the half that changed, so `ModifyHandler._apply_rename` has
to keep the object's own relative name. It used to rebuild it from
`get_rdn_value()`, which is the unescaped value: `OU=a+b,c` came back as a
string ldb could not parse, and the move failed with "unable to parse dn
string". `rename_target` works on the parsed name instead.

The second half pins the ChangePassword fix: Samba's `password_hash` module
refuses a user password change on a connection with no `remoteAddress` opaque
("Failed to obtain remote address for the LDAP client while changing the
password"), so the handler sets one before the modify.

Needs `ldb` (python3-samba) but no directory: an in-memory and a temporary tdb
database stand in for one.
"""
from __future__ import annotations

import os
from typing import Any, List, Optional, Tuple

import pytest

ldb = pytest.importorskip("ldb")

BASE = "DC=example,DC=test"
SOURCE = f"OU=Old,{BASE}"
DESTINATION = f"OU=New,{BASE}"
# Relative names a DN spells only with escapes: RFC 4514 specials, a leading
# space and '#', a trailing space, a backslash and a quote. ldb parses no
# multi-valued RDN, and Active Directory names have none, so none is listed.
AWKWARD_RDNS = [
    r"OU=a\+b\,c",
    r"CN=x\=y\;z\<w\>",
    r"CN=\#lead",
    r"CN=\ spaced\ ",
    r"CN=back\\slash",
    r'CN=quo\"te',
]


# Builds the target the way ModifyHandler does, from the strings a Put carries.
def target(dn: str, rdn: Optional[str], parent: Optional[str]) -> Any:
    from classes.directory.rename_target import rename_target

    db = ldb.Ldb()
    return rename_target(db, ldb.Dn(db, dn), rdn, parent)


# A move keeps the relative name exactly, escapes included.
@pytest.mark.parametrize("rdn", AWKWARD_RDNS)
def test_a_move_keeps_an_escaped_relative_name(rdn: str) -> None:
    db = ldb.Ldb()
    moved = target(f"{rdn},{SOURCE}", None, DESTINATION)
    assert moved == ldb.Dn(db, f"{rdn},{DESTINATION}")
    assert moved.is_valid()


# A rename in place keeps the parent, escapes included.
def test_a_rename_keeps_an_escaped_parent() -> None:
    parent = rf"OU=R\+D\, Paris,{BASE}"
    renamed = target(f"CN=old,{parent}", "CN=new", None)
    assert renamed == ldb.Dn(ldb.Ldb(), f"CN=new,{parent}")


# A rename and a move together take both halves from the request.
def test_a_rename_and_move_takes_both_halves() -> None:
    both = target(rf"CN=a\,b,{SOURCE}", r"CN=c\+d", DESTINATION)
    assert both == ldb.Dn(ldb.Ldb(), rf"CN=c\+d,{DESTINATION}")


# A parent that is not a distinguished name is refused, not guessed at.
def test_an_unparsable_parent_is_refused() -> None:
    with pytest.raises(ValueError):
        target(f"CN=a,{SOURCE}", None, "not a dn ,,=")


# Names whose text and parse disagree, or that place the object nowhere, are
# refused before the directory sees them: a relative name ending in a lone
# backslash, a parent with no component, and a relative name with none.
@pytest.mark.parametrize("rdn,parent", [
    ("CN=foo\\", DESTINATION),
    ("CN=foo\\", None),
    (None, "@SPECIAL"),
    ("CN=b", "@SPECIAL"),
])
def test_a_name_that_places_the_object_nowhere_is_refused(
        rdn: Optional[str], parent: Optional[str]) -> None:
    with pytest.raises(ValueError):
        target(f"CN=a,{SOURCE}", rdn, parent)


# An extended-only parent (<GUID=...>) names no components: it is refused
# rather than moving the object to the root of the directory.
def test_an_extended_only_parent_is_refused() -> None:
    samba = pytest.importorskip("samba")
    from classes.directory.rename_target import rename_target

    db = samba.Ldb()
    current = ldb.Dn(db, f"CN=a,{SOURCE}")
    with pytest.raises(ValueError):
        rename_target(db, current, None, "<GUID=7d9a3ab5-3c3c-4a5b-9a8e-0d6b5f4c2a11>")
    with pytest.raises(ValueError):
        rename_target(db, current, "<GUID=7d9a3ab5-3c3c-4a5b-9a8e-0d6b5f4c2a11>", None)


# The target a move builds is one a real ldb database accepts as a rename.
@pytest.mark.parametrize("rdn", AWKWARD_RDNS)
def test_a_real_database_moves_an_escaped_name(rdn: str, tmp_path: Any) -> None:
    from classes.directory.rename_target import rename_target

    db = ldb.Ldb(os.path.join(str(tmp_path), "names.ldb"))
    for dn in (BASE, SOURCE, DESTINATION, f"{rdn},{SOURCE}"):
        db.add({"dn": dn, "objectClass": "top"})
    current = ldb.Dn(db, f"{rdn},{SOURCE}")
    db.rename(current, rename_target(db, current, None, DESTINATION))
    moved = db.search(base=DESTINATION, scope=ldb.SCOPE_ONELEVEL)
    assert [m.dn for m in moved] == [ldb.Dn(db, f"{rdn},{DESTINATION}")]


# Records the order of what the change-password path does to the database.
class RecordingLdb(ldb.Ldb):  # type: ignore[misc]

    # Starts with nothing recorded.
    def __init__(self) -> None:
        super().__init__()
        self.calls: List[Tuple[str, Any]] = []

    # Records an opaque being set, and sets it.
    def set_opaque(self, name: str, value: Any) -> None:
        self.calls.append(("set_opaque", (name, value)))
        super().set_opaque(name, value)

    # Records the modify and the unicodePwd flags it carried, without writing.
    def modify(self, message: Any, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("modify", message["unicodePwd"].flags()))


# The remoteAddress opaque is set before the modify that needs it.
def test_a_password_change_sets_the_remote_address_first() -> None:
    from classes.handlers.change_password import (
        REMOTE_ADDRESS_MARKER,
        REMOTE_ADDRESS_OPAQUE,
        ChangePasswordHandler,
    )

    recording = RecordingLdb()
    handler = ChangePasswordHandler.__new__(ChangePasswordHandler)
    handler.db = type("Db", (), {"db": recording})()
    handler._change(f"CN=u,{BASE}", "old", "new")
    assert [name for name, _ in recording.calls] == ["set_opaque", "modify"]
    assert recording.calls[0][1] == (REMOTE_ADDRESS_OPAQUE, REMOTE_ADDRESS_MARKER)
    assert recording.get_opaque(REMOTE_ADDRESS_OPAQUE) == REMOTE_ADDRESS_MARKER


# An empty current password, which an account without one has, is read as ""
# and reaches the directory; only a missing element is refused.
def test_an_empty_current_password_is_read_as_empty() -> None:
    from classes.handlers.change_password import ChangePasswordHandler
    from classes.parsing.context import RequestContext

    custom = "http://schemas.microsoft.com/2008/1/ActiveDirectory/CustomActions"
    envelope = (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://www.w3.org/2005/08/addressing"><s:Header>'
        f'<a:Action>{custom}/AccountManagement/ChangePassword</a:Action>'
        '<a:MessageID>urn:uuid:change-1</a:MessageID></s:Header><s:Body>'
        f'<ChangePasswordRequest xmlns="{custom}"><AccountDN>CN=u,{BASE}</AccountDN>'
        '<OldPassword></OldPassword><NewPassword>N3w-pass</NewPassword>'
        '</ChangePasswordRequest></s:Body></s:Envelope>'
    )
    context = RequestContext.from_xml(envelope)
    assert ChangePasswordHandler._extract(context) == (f"CN=u,{BASE}", "", "N3w-pass")
