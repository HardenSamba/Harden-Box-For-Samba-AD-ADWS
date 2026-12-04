#!/usr/bin/env python3
"""A move of an escaped name and a password change, against a real directory.

Both failed on 1.0.2 and both are invisible offline:

- `Move-ADObject` sends only the new parent. The server rebuilt the relative
  name from its unescaped value, so a user named `a+b, c` could not be moved
  ("unable to parse dn string").
- `Set-ADAccountPassword -OldPassword` reached Samba's `password_hash` module
  with no `remoteAddress` opaque, and Samba refused the change ("Failed to
  obtain remote address for the LDAP client while changing the password").

`tests/unit/test_rename_target.py` pins the name arithmetic and the order of
the opaque; this proves the directory accepts both. Skipped without a DC.
"""
from __future__ import annotations

import html
import uuid
from typing import Any, Tuple

import pytest
from samba_adws._write_request import (
    Placement,
    build_create_request,
    build_delete_request,
    build_modify_request,
    build_rename_request,
    build_set_password_request,
)
from samba_adws._write_wire import ACCOUNT_PATH, WriteVerb, build_envelope, endpoint
from src.soap.namespaces import CUSTOM_ACTIONS

from tests.dc.test_write_verbs import PORT, SERVER, answered, directory, found, refuse_faults

pytestmark = pytest.mark.dc

FIRST = "Tr0ub4dor&<3>-" + uuid.uuid4().hex[:8]
SECOND = "C0rrect-H0rse+" + uuid.uuid4().hex[:8]
CHANGE = WriteVerb(f"{CUSTOM_ACTIONS}/AccountManagement/ChangePassword", ACCOUNT_PATH, False)


# Builds the ChangePassword request Set-ADAccountPassword sends with -OldPassword.
def change_password_request(dn: str, old: str, new: str) -> Tuple[str, str]:
    body = (
        f'<ChangePasswordRequest xmlns="{CUSTOM_ACTIONS}">'
        f'<AccountDN>{html.escape(dn)}</AccountDN>'
        f'<OldPassword>{html.escape(old)}</OldPassword>'
        f'<NewPassword>{html.escape(new)}</NewPassword>'
        '</ChangePasswordRequest>'
    )
    return build_envelope(CHANGE, endpoint(SERVER, PORT, CHANGE.path), dn, body)


# Creates a user whose name needs escaping, changes its password with the old
# one, moves it with only the new parent, then removes everything it made.
# pwdLastSet=0 (must change at next logon) is what lets a change follow the
# reset at once: the domain's minimum password age does not apply to it.
def test_an_escaped_user_changes_password_and_moves(registry: Any) -> None:
    db, domain = directory()
    tag = uuid.uuid4().hex[:8]
    rdn = rf"CN=adws a\+b\, c {tag}"
    source, target = f"CN=Users,{domain}", f"OU=adws-move-{tag},{domain}"
    dn, moved = f"{rdn},{source}", f"{rdn},{target}"
    try:
        refuse_faults(answered(registry, build_create_request(
            SERVER, PORT, Placement(f"OU=adws-move-{tag}", domain),
            {"objectClass": ("organizationalUnit",)})), "the OU create")
        refuse_faults(answered(registry, build_create_request(
            SERVER, PORT, Placement(rdn, source),
            {"objectClass": ("user",), "sAMAccountName": (f"adws-{tag}",),
             "userAccountControl": ("514",)})), "the user create")
        refuse_faults(answered(registry, build_set_password_request(
            SERVER, PORT, dn, FIRST)), "the password reset")
        refuse_faults(answered(registry, build_modify_request(
            SERVER, PORT, dn, {"pwdLastSet": ("0",)})), "the must-change flag")
        refuse_faults(answered(registry, change_password_request(dn, FIRST, SECOND)),
                      "the password change")
        refuse_faults(answered(registry, build_rename_request(
            SERVER, PORT, dn, Placement("", target))), "the move")
        assert found(db, moved) and not found(db, dn)
    finally:
        for leftover in (moved, dn, target):
            if found(db, leftover):
                answered(registry, build_delete_request(SERVER, PORT, leftover))
        assert not found(db, target)
