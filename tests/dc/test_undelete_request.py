#!/usr/bin/env python3
"""Restore-ADObject and the Administrative Center's Restore, against a directory.

The console restores a deleted object with a WS-Transfer Put that removes
isDeleted, and names the new place either with the synthetic
relativeDistinguishedName / container-hierarchy-parent attributes or with
distinguishedName; the plain Restore names none and goes back to the last
known parent. A directory takes the whole undelete as one modify: isDeleted
removed and distinguishedName replaced ([MS-ADTS] 3.1.1.5.3.7.2). A rename of
the deleted object first, as an ordinary Put does, is refused. A restore
under a deleted parent is refused before the modify: stock Samba would make the
object live inside CN=Deleted Objects. Once the Recycle Bin is enabled,
Remove-ADObject -IncludeDeletedObjects deletes a deleted object, which makes
it a recycled object; the WS-Transfer Delete only finds it under the
show_deleted control the client sends.

This pins UndeleteRequest and DeleteHandler on domains provisioned for the
test, so it needs the Samba bindings but not a running controller. With
ADWS_TEST_HARDEN_RECYCLE_BIN=yes in the environment the domains are opened
with "harden:recycle bin = yes", for the HardenSamba bindings. Every import is
inside a function, for the reason test_member_write_flags.py gives.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import pytest

pytestmark = pytest.mark.dc

REALM = "undelete.samba.example.com"
RECYCLE_BIN = "766ddcd8-acd0-445e-f3b9-a7f9b6744f2a"
WST = "http://schemas.xmlsoap.org/ws/2004/09/transfer"
SHOW_DELETED = "1.2.840.113556.1.4.417"
SHOW_RECYCLED = "1.2.840.113556.1.4.2064"
SHOW_DEACTIVATED_LINK = "1.2.840.113556.1.4.2065"


# Provisions a domain in a temporary directory and opens it as the system
# account; yields it, then removes the directory.
def provisioned(prefix: str, realm: str, domain: str) -> Iterator[Any]:
    from samba.auth import system_session
    from samba.provision import provision
    from samba.samdb import SamDB

    tempdir = tempfile.mkdtemp(prefix=prefix)
    result = provision(logging.getLogger("tests"), system_session(),
                       targetdir=tempdir, realm=realm, domain=domain,
                       hostname="undc", use_ntvfs=True, dns_backend="NONE",
                       serverrole="active directory domain controller")
    if os.environ.get("ADWS_TEST_HARDEN_RECYCLE_BIN") == "yes":
        result.lp.set("harden:recycle bin", "yes")
    yield SamDB(url=result.lp.samdb_url(), lp=result.lp,
                session_info=system_session(result.lp))
    shutil.rmtree(tempdir, ignore_errors=True)


# A domain in a temporary directory, opened as the system account.
@pytest.fixture(scope="module")
def samdb() -> Iterator[Any]:
    yield from provisioned("adws-undelete", REALM, "UNDELETE")


# Another domain, with the Recycle Bin enabled through the rootDSE.
@pytest.fixture(scope="module")
def recycle_samdb() -> Iterator[Any]:
    import ldb

    for db in provisioned("adws-recycle", "recycle.samba.example.com", "RECYCLE"):
        partitions = f"CN=Partitions,{db.get_config_basedn()}"
        msg = ldb.Message(ldb.Dn(db, ""))
        msg["enableOptionalFeature"] = ldb.MessageElement(
            [f"{partitions}:{RECYCLE_BIN}".encode()], ldb.FLAG_MOD_ADD,
            "enableOptionalFeature")
        db.modify(msg)
        yield db


# Adds an OU and a user in it, deletes the user and returns (OU DN, deleted DN).
def deleted_user(samdb: Any, name: str) -> tuple[str, str]:
    ou = f"OU={name}-ou,{samdb.get_default_basedn()}"
    samdb.add({"dn": ou, "objectClass": "organizationalUnit"})
    samdb.add({"dn": f"CN={name},{ou}", "objectClass": "user",
               "sAMAccountName": name, "description": "kept"})
    samdb.delete(f"CN={name},{ou}")
    found = samdb.search(base=f"CN=Deleted Objects,{samdb.get_default_basedn()}",
                         expression=f"(sAMAccountName={name})",
                         controls=["show_deleted:1", "show_recycled:1"])
    assert len(found) == 1
    return ou, str(found[0].dn)


# Restores the deleted object as the Put carrying those changes would.
def restore(samdb: Any, dn: str, changes: List[Dict[str, Any]]) -> str:
    from classes.directory.undelete_request import UndeleteRequest

    entries = [{"name": "isDeleted", "operation": "delete", "values": []}] + changes
    assert UndeleteRequest.is_undelete(entries)
    restored: str = UndeleteRequest(samdb, ["sd_flags:1:0"]).restore(dn, entries)
    return restored


# Only an isDeleted removal is an undelete: a plain modify is left alone.
def test_only_an_isdeleted_removal_is_an_undelete() -> None:
    from classes.directory.undelete_request import UndeleteRequest

    assert not UndeleteRequest.is_undelete(
        [{"name": "description", "operation": "replace", "values": ["x"]}])
    assert not UndeleteRequest.is_undelete(
        [{"name": "isDeleted", "operation": "replace", "values": ["TRUE"]}])


# The plain Restore names no place: the object goes back where it was.
def test_restore_to_the_last_known_parent(samdb: Any) -> None:
    ou, deleted = deleted_user(samdb, "undel1")
    assert restore(samdb, deleted, []) == f"CN=undel1,{ou}"
    assert len(samdb.search(base=f"CN=undel1,{ou}", scope=0)) == 1


# Restore To: the new RDN and parent are the synthetic rename attributes.
def test_restore_with_the_rename_attributes(samdb: Any) -> None:
    ou, deleted = deleted_user(samdb, "undel2")
    target = f"CN=undel2-new,{samdb.get_default_basedn()}"
    changes = [
        {"name": "relativeDistinguishedName", "operation": "replace",
         "values": ["CN=undel2-new"]},
        {"name": "container-hierarchy-parent", "operation": "replace",
         "values": [str(samdb.get_default_basedn())]},
    ]
    assert restore(samdb, deleted, changes) == target
    assert len(samdb.search(base=target, scope=0)) == 1


# Restore To through distinguishedName, with another attribute changed at once.
def test_restore_with_the_distinguished_name(samdb: Any) -> None:
    ou, deleted = deleted_user(samdb, "undel3")
    target = f"CN=undel3,{ou}"
    changes = [
        {"name": "distinguishedName", "operation": "replace", "values": [target]},
        {"name": "description", "operation": "replace", "values": ["restored"]},
    ]
    assert restore(samdb, deleted, changes) == target
    found = samdb.search(base=target, scope=0, attrs=["description"])
    assert str(found[0]["description"]) == "restored"


# An object that is not deleted cannot be restored.
def test_restoring_a_live_object_fails(samdb: Any) -> None:
    from classes.faults.exceptions import ADWSDataException

    ou, deleted = deleted_user(samdb, "undel4")
    restored = restore(samdb, deleted, [])
    with pytest.raises(ADWSDataException):
        restore(samdb, restored, [])


# A plain Restore whose last known parent is deleted too is refused with
# ERROR_DS_NO_PARENT_OBJECT, and the object stays in CN=Deleted Objects.
def test_restore_under_a_deleted_parent_is_refused(samdb: Any) -> None:
    from classes.faults.exceptions import ADWSObjectNotFoundException

    ou, deleted = deleted_user(samdb, "undel5")
    samdb.delete(ou)
    with pytest.raises(ADWSObjectNotFoundException) as refused:
        restore(samdb, deleted, [])
    assert refused.value.code == 0x2089
    found = samdb.search(base=deleted, scope=0, attrs=["isDeleted"],
                         controls=["show_deleted:1"])
    assert str(found[0]["isDeleted"]) == "TRUE"
    assert "CN=Deleted Objects" in str(found[0].dn)


# Runs DeleteHandler on a Delete of `dn` carrying those controls (critical,
# as the ActiveDirectory module sends them); returns the reply's action.
def delete_with(db: Any, dn: str, *oids: str) -> str:
    import xml.etree.ElementTree as ET

    from classes.faults.faults import FaultBuilder
    from classes.handlers.delete import DeleteHandler
    from classes.parsing.context import RequestContext
    from classes.soap.soap_envelope import SoapEnvelope

    controls = "".join(f'<ad:control type="{oid}" criticality="true"/>' for oid in oids)
    xml = ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
           'xmlns:a="http://www.w3.org/2005/08/addressing" '
           'xmlns:ad="http://schemas.microsoft.com/2008/1/ActiveDirectory">'
           f'<s:Header><a:Action>{WST}/Delete</a:Action>'
           '<a:MessageID>urn:uuid:delete-1</a:MessageID>'
           f'<ad:objectReferenceProperty>{dn}</ad:objectReferenceProperty>'
           f'<ad:controls>{controls}</ad:controls></s:Header><s:Body/></s:Envelope>')
    handler = DeleteHandler.__new__(DeleteHandler)
    handler.logger = logging.getLogger("tests")
    handler.db = SimpleNamespace(db=db)  # type: ignore[assignment]
    handler.envelope = SoapEnvelope
    handler.faults = FaultBuilder
    reply = ET.fromstring(handler.handle(RequestContext.from_xml(xml)))
    return str(reply.findtext("{http://www.w3.org/2003/05/soap-envelope}Header/"
                              "{http://www.w3.org/2005/08/addressing}Action"))


# Remove-ADObject -IncludeDeletedObjects, as the system account: the deleted
# object, deleted under the client's show_deleted and a critical 2065, becomes
# a recycled object. A critical 2065 used to make ldb refuse the delete.
def test_deleting_a_deleted_object_recycles_it(recycle_samdb: Any) -> None:
    _, deleted = deleted_user(recycle_samdb, "recycle1")
    assert delete_with(recycle_samdb, deleted, SHOW_DELETED, SHOW_DEACTIVATED_LINK) == \
        f"{WST}/DeleteResponse"
    assert is_recycled(recycle_samdb, deleted)


# The same as an administrator. Stock Samba lets only the system account
# delete a deleted object ("Delete of '...' failed"); HardenSamba with
# "harden:recycle bin = yes" recycles it, as Windows does.
def test_an_administrator_deleting_a_deleted_object(recycle_samdb: Any) -> None:
    _, deleted = deleted_user(recycle_samdb, "recycle2")
    action = delete_with(administrator(recycle_samdb), deleted,
                         SHOW_DELETED, SHOW_DEACTIVATED_LINK)
    if os.environ.get("ADWS_TEST_HARDEN_RECYCLE_BIN") == "yes":
        assert action == f"{WST}/DeleteResponse" and is_recycled(recycle_samdb, deleted)
    else:
        assert action.endswith("/fault") and not is_recycled(recycle_samdb, deleted)


# Get-ADObject -IncludeDeletedObjects on a live object: the controls the client
# sends, all critical, are accepted by the directory once translated.
def test_include_deleted_objects_controls_read_a_live_object(samdb: Any) -> None:
    import xml.etree.ElementTree as ET

    from classes.parsing.controls_parser import ControlsParser

    oids = (SHOW_DELETED, SHOW_RECYCLED, SHOW_DEACTIVATED_LINK)
    root = ET.fromstring(
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:ad="http://schemas.microsoft.com/2008/1/ActiveDirectory"><s:Header>'
        '<ad:controls>' + "".join(
            f'<ad:control type="{oid}" criticality="true"/>' for oid in oids)
        + '</ad:controls></s:Header></s:Envelope>')
    controls = ControlsParser.for_object_read(ControlsParser.to_ldb(root))
    live = f"CN=Administrator,CN=Users,{samdb.get_default_basedn()}"
    assert len(administrator(samdb).search(base=live, scope=0, controls=controls)) == 1


# Whether the object is a recycled object.
def is_recycled(db: Any, dn: str) -> bool:
    found = db.search(base=dn, scope=0, attrs=["isRecycled"],
                      controls=["show_deleted:1", "show_recycled:1"])
    return "isRecycled" in found[0] and str(found[0]["isRecycled"]) == "TRUE"


# The same directory opened as the domain's Administrator, not as system.
def administrator(db: Any) -> Any:
    from samba.auth import (AUTH_SESSION_INFO_AUTHENTICATED,
                            AUTH_SESSION_INFO_DEFAULT_GROUPS,
                            AUTH_SESSION_INFO_SIMPLE_PRIVILEGES, user_session)
    from samba.samdb import SamDB

    flags = (AUTH_SESSION_INFO_DEFAULT_GROUPS | AUTH_SESSION_INFO_AUTHENTICATED
             | AUTH_SESSION_INFO_SIMPLE_PRIVILEGES)
    who = f"CN=Administrator,CN=Users,{db.get_default_basedn()}"
    session = user_session(db, lp_ctx=db.lp, dn=who, session_info_flags=flags)
    return SamDB(url=db.url, lp=db.lp, session_info=session)
