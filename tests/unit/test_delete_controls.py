#!/usr/bin/env python3
"""DeleteHandler: the controls a WS-Transfer Delete reaches the directory with.

Remove-ADObject -IncludeDeletedObjects empties the Recycle Bin: deleting a
deleted object makes it a recycled object. The directory only finds a deleted
object under show_deleted, so the handler passes the client's visibility
controls on, as Get does; tree_delete stays for -Recursive. The fake directory
records the delete.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest

from tests.unit.fsmo_fakes import DOMAIN, FakeSambaDB, over_fake_ldb

WST = "http://schemas.xmlsoap.org/ws/2004/09/transfer"
S = "{http://www.w3.org/2003/05/soap-envelope}"
WSA = "{http://www.w3.org/2005/08/addressing}"
DELETED = f"CN=Ann\\0ADEL:1234,CN=Deleted Objects,{DOMAIN}"
SHOW_DELETED = "1.2.840.113556.1.4.417"
SHOW_RECYCLED = "1.2.840.113556.1.4.2064"
SHOW_DEACTIVATED_LINK = "1.2.840.113556.1.4.2065"
TREE_DELETE = "1.2.840.113556.1.4.805"
PAGED_RESULTS = "1.2.840.113556.1.4.319"


class RecordingSamDB:
    """Records each delete with its controls."""

    def __init__(self) -> None:
        self.deletes: List[Tuple[str, Optional[List[str]]]] = []

    def delete(self, dn: Any, controls: Optional[List[str]] = None) -> None:
        self.deletes.append((str(dn), controls))


# The handler and request modules, imported once over the fake ldb.
@pytest.fixture(scope="module")
def modules() -> Iterator[Dict[str, Any]]:
    names = ("classes.handlers.delete", "classes.parsing.context",
             "classes.soap.soap_envelope", "classes.faults.faults")
    with over_fake_ldb(*names) as loaded:
        yield dict(zip(("handler", "context", "envelope", "faults"), loaded, strict=True))


# The Delete request Remove-ADObject sends, with one critical control per OID.
def request(*oids: str) -> str:
    controls = "".join(f'<ad:control type="{oid}" criticality="true"/>' for oid in oids)
    return ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:a="http://www.w3.org/2005/08/addressing" '
            'xmlns:ad="http://schemas.microsoft.com/2008/1/ActiveDirectory">'
            f'<s:Header><a:Action>{WST}/Delete</a:Action>'
            '<a:MessageID>urn:uuid:delete-1</a:MessageID>'
            f'<ad:objectReferenceProperty>{DELETED}</ad:objectReferenceProperty>'
            '<ad:instance>ldap:389</ad:instance>'
            f'<ad:controls>{controls}</ad:controls></s:Header>'
            '<s:Body/></s:Envelope>')


# Runs the handler over the recording directory; returns the reply and the deletes.
def run(modules: Dict[str, Any], xml: str) -> Tuple[ET.Element, RecordingSamDB]:
    handler_class = modules["handler"].DeleteHandler
    handler = handler_class.__new__(handler_class)
    handler.logger = logging.getLogger("tests")
    samdb = RecordingSamDB()
    handler.db = FakeSambaDB(samdb)  # type: ignore[arg-type]
    handler.envelope = modules["envelope"].SoapEnvelope
    handler.faults = modules["faults"].FaultBuilder
    context = modules["context"].RequestContext.from_xml(xml)
    return ET.fromstring(str(handler.handle(context))), samdb


# A deleted object is deleted under the visibility controls the client sent;
# 2065 is non-critical, other controls are not passed on.
def test_remove_include_deleted_objects_forwards_visibility_controls(
        modules: Dict[str, Any]) -> None:
    reply, samdb = run(modules, request(
        SHOW_DELETED, SHOW_RECYCLED, SHOW_DEACTIVATED_LINK, PAGED_RESULTS))
    assert reply.findtext(f"{S}Header/{WSA}Action") == f"{WST}/DeleteResponse"
    assert samdb.deletes == [(DELETED, [
        "show_deleted:1", "show_recycled:1", "show_deactivated_link:0"])]


# -Recursive keeps its tree delete, alongside the visibility controls.
def test_tree_delete_is_kept_with_the_visibility_controls(modules: Dict[str, Any]) -> None:
    _, samdb = run(modules, request(TREE_DELETE, SHOW_DELETED))
    assert samdb.deletes[0][1] == ["tree_delete:1", "show_deleted:1"]


# A plain Remove-ADObject sends no control and none is added.
def test_a_plain_delete_has_no_control(modules: Dict[str, Any]) -> None:
    _, samdb = run(modules, request())
    assert samdb.deletes[0][1] == []
