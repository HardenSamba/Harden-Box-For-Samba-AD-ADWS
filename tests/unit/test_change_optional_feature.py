#!/usr/bin/env python3
"""ChangeOptionalFeature: enable an optional feature through the rootDSE.

[MS-ADCAP] 3.4.4.1 enables a feature on a scope; a directory does it with the
rootDSE modify enableOptionalFeature, "<scope DN>:<feature GUID>" ([MS-ADTS]
3.1.1.3.4.1.27), which checks the right and the functional level. Up to 1.0.7
the handler added the feature to msDS-EnabledFeature of the scope itself, a
system-only attribute, and every controller refused it: the console's
"Enable Recycle Bin" failed with "objectclass_attrs: attribute
'msDS-EnabledFeature' ... can only be modified as system".

The fake directory records the writes; no directory is needed.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest

from tests.unit.fsmo_fakes import CONFIG, FLAG_MOD_REPLACE, FakeSambaDB, LdbError, over_fake_ldb

CA = "http://schemas.microsoft.com/2008/1/ActiveDirectory/CustomActions"
ACTION = f"{CA}/TopologyManagement/ChangeOptionalFeature"
S = "{http://www.w3.org/2003/05/soap-envelope}"
WSA = "{http://www.w3.org/2005/08/addressing}"
PARTITIONS = f"CN=Partitions,{CONFIG}"
RECYCLE_BIN = "766ddcd8-acd0-445e-f3b9-a7f9b6744f2a"
FLAG_MOD_ADD = 1
assert FLAG_MOD_ADD != FLAG_MOD_REPLACE


class RecordingSamDB:
    """Records each modify; raises `error` instead when it is set."""

    def __init__(self) -> None:
        self.writes: List[Tuple[str, Dict[str, Any]]] = []
        self.error: Optional[Exception] = None

    def modify(self, message: Any) -> None:
        if self.error is not None:
            raise self.error
        self.writes.append((str(message.dn), {
            name: (element.values, element.flags) for name, element in message.items()}))


# The handler and request modules, imported once over the fake ldb.
@pytest.fixture(scope="module")
def modules() -> Iterator[Dict[str, Any]]:
    names = ("classes.handlers.change_optional_feature", "classes.parsing.context",
             "classes.soap.soap_envelope", "classes.faults.faults")
    with over_fake_ldb(*names) as loaded:
        yield dict(zip(("handler", "context", "envelope", "faults"), loaded, strict=True))


# The SOAP request the ActiveDirectory module sends for Enable-ADOptionalFeature.
def request(feature: str = RECYCLE_BIN, target: str = PARTITIONS,
            enable: str = "true") -> str:
    return ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:a="http://www.w3.org/2005/08/addressing">'
            f'<s:Header><a:Action>{ACTION}</a:Action>'
            '<a:MessageID>urn:uuid:feature-1</a:MessageID>'
            f'<ca:Server xmlns:ca="{CA}">ldap:389</ca:Server></s:Header>'
            f'<s:Body><ChangeOptionalFeatureRequest xmlns="{CA}">'
            f'<DistinguishedName>{target}</DistinguishedName>'
            f'<Enable>{enable}</Enable><FeatureId>{feature}</FeatureId>'
            '</ChangeOptionalFeatureRequest></s:Body></s:Envelope>')


# Runs the handler over the recording directory and parses its answer.
def answer(modules: Dict[str, Any], samdb: RecordingSamDB, xml: str) -> ET.Element:
    handler_class = modules["handler"].ChangeOptionalFeatureHandler
    handler = handler_class.__new__(handler_class)
    handler.logger = logging.getLogger("tests")
    handler.db = FakeSambaDB(samdb)  # type: ignore[arg-type]
    handler.envelope = modules["envelope"].SoapEnvelope
    handler.faults = modules["faults"].FaultBuilder
    return ET.fromstring(str(handler.handle(modules["context"].RequestContext.from_xml(xml))))


def action_of(reply: ET.Element) -> str:
    return str(reply.findtext(f"{S}Header/{WSA}Action"))


def is_fault(reply: ET.Element) -> bool:
    return reply.find(f"{S}Body/{S}Fault") is not None


# The feature is enabled with one rootDSE modify, scope and GUID joined by a colon.
def test_enable_is_one_rootdse_enableoptionalfeature(modules: Dict[str, Any]) -> None:
    samdb = RecordingSamDB()
    reply = answer(modules, samdb, request())
    assert action_of(reply) == f"{ACTION}Response"
    assert samdb.writes == [("", {"enableOptionalFeature": (
        [f"{PARTITIONS}:{RECYCLE_BIN}".encode()], FLAG_MOD_ADD)})]


# The system-only attribute is never written by the handler itself.
def test_msds_enabledfeature_is_not_written(modules: Dict[str, Any]) -> None:
    samdb = RecordingSamDB()
    answer(modules, samdb, request())
    assert all("msDS-EnabledFeature" not in changes for _, changes in samdb.writes)


# A GUID in braces, as a GUID is often written, names the same feature.
def test_braces_around_the_guid_are_dropped(modules: Dict[str, Any]) -> None:
    samdb = RecordingSamDB()
    answer(modules, samdb, request(feature="{" + RECYCLE_BIN + "}"))
    assert samdb.writes[0][1]["enableOptionalFeature"][0] == [
        f"{PARTITIONS}:{RECYCLE_BIN}".encode()]


# The fault's custom action detail ([MS-ADCAP] 2.2.4.6).
def detail_of(reply: ET.Element) -> ET.Element:
    detail = reply.find(f"{S}Body/{S}Fault/{S}Detail/{{{CA}}}ChangeOptionalFeatureFault")
    assert detail is not None
    return detail


# The subcode the ActiveDirectory module matches the fault on.
def subcode_of(reply: ET.Element) -> str:
    return str(reply.findtext(f"{S}Body/{S}Fault/{S}Code/{S}Subcode/{S}Value"))


# The ParameterName of the fault's ArgumentError (2.2.4.5).
def argument_parameter(reply: ET.Element) -> str:
    return str(detail_of(reply).findtext(f"{{{CA}}}ArgumentError/{{{CA}}}ParameterName"))


# Disabling is refused before anything is written: AD cannot disable it either.
# The refusal is an ArgumentError naming the Enable element.
def test_disable_is_refused_without_a_write(modules: Dict[str, Any]) -> None:
    samdb = RecordingSamDB()
    reply = answer(modules, samdb, request(enable="false"))
    assert is_fault(reply) and samdb.writes == []
    assert "cannot be disabled" in ET.tostring(reply, encoding="unicode")
    assert argument_parameter(reply) == "Enable"
    assert subcode_of(reply) == "ca:ChangeOptionalFeatureFault"


# What the directory refuses (right, level, scope) reaches the client as a fault.
def test_a_directory_refusal_is_a_fault_with_its_message(modules: Dict[str, Any]) -> None:
    samdb = RecordingSamDB()
    samdb.error = LdbError(50, "rootdse: Insufficient rights for enableoptionalfeature")
    reply = answer(modules, samdb, request())
    text = ET.tostring(reply, encoding="unicode")
    assert is_fault(reply) and "Insufficient rights for enableoptionalfeature" in text
    assert reply.findtext(f"{S}Header/{WSA}RelatesTo") == "urn:uuid:feature-1"


# A directory refusal is a DirectoryError (2.2.4.7) carrying the LDAP result
# code and its Win32 translation, as MoveADOperationMasterRole reports it.
@pytest.mark.parametrize("code, win32", [(50, "5"), (53, "8245"), (32, "8240")])
def test_a_directory_refusal_carries_its_error_codes(modules: Dict[str, Any], code: int,
                                                     win32: str) -> None:
    samdb = RecordingSamDB()
    samdb.error = LdbError(code, "rootdse: refused")
    reply = answer(modules, samdb, request())
    directory = detail_of(reply).find(f"{{{CA}}}DirectoryError")
    assert directory is not None
    assert directory.findtext(f"{{{CA}}}ErrorCode") == str(code)
    assert directory.findtext(f"{{{CA}}}Win32ErrorCode") == win32
    assert directory.findtext(f"{{{CA}}}Message") == "rootdse: refused"
    assert subcode_of(reply) == "ca:ChangeOptionalFeatureFault"
    assert reply.findtext(f"{S}Header/{WSA}RelatesTo") == "urn:uuid:feature-1"


# A request missing the scope or the feature is refused without a write, with
# an ArgumentError naming the missing element.
@pytest.mark.parametrize("feature, target, missing", [
    ("", PARTITIONS, "FeatureId"), (RECYCLE_BIN, "", "DistinguishedName")])
def test_a_missing_element_is_refused(modules: Dict[str, Any], feature: str,
                                      target: str, missing: str) -> None:
    samdb = RecordingSamDB()
    reply = answer(modules, samdb, request(feature=feature, target=target))
    assert is_fault(reply) and samdb.writes == []
    assert argument_parameter(reply) == missing
