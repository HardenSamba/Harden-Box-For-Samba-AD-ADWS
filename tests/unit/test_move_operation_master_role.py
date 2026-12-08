#!/usr/bin/env python3
"""MoveADOperationMasterRole: transfer first, seize only when asked and needed.

[MS-ADCAP] 3.4.4.6 moves a role to the DC serving the request. A transfer
writes the role's rootDSE operation (becomePdc, becomeRidMaster, ...), which has
Samba fetch the role from its owner; a seizure writes fSMORoleOwner, and only
after a transfer failed and when the request's Seize is true. The response says
which happened in WasSeized. Up to 1.0.6 the handler did neither: it replaced
fSMORoleOwner with the first nTDSDSA object of the forest, whichever DC that was,
ignored Seize and answered an empty body.

The writes mirror `samba-tool fsmo transfer` and `seize`, including the RID Set
a RID master seizure creates. The fakes in fsmo_fakes.py record them; no
directory is needed, and none of this moves a role anywhere.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, Optional

import pytest

from tests.unit.fsmo_fakes import (
    DOMAIN_SID,
    ERR_ENTRY_ALREADY_EXISTS,
    ERR_INSUFFICIENT_ACCESS_RIGHTS,
    ERR_UNAVAILABLE,
    FLAG_MOD_REPLACE,
    OTHER,
    OWN,
    ROLE_DNS,
    FakeSamDB,
    FakeSambaDB,
    LdbError,
    held_by_other,
    over_fake_ldb,
)

CA = "http://schemas.microsoft.com/2008/1/ActiveDirectory/CustomActions"
FAULT_ACTION = "http://schemas.microsoft.com/2008/1/ActiveDirectory/Data/fault"
ACTION = f"{CA}/TopologyManagement/MoveADOperationMasterRole"
S = "{http://www.w3.org/2003/05/soap-envelope}"
WSA = "{http://www.w3.org/2005/08/addressing}"
ROLES = sorted(ROLE_DNS)


# The modules under test, imported once over the fake ldb.
@pytest.fixture(scope="module")
def fsmo() -> Iterator[Dict[str, Any]]:
    names = ("classes.parsing.fsmo_move_request", "classes.directory.fsmo_role_move",
             "classes.directory.fsmo_role_state", "classes.directory.fsmo_role_writer",
             "classes.faults.fsmo_faults", "classes.faults.fsmo_move_error",
             "classes.handlers.move_operation_master_role", "classes.parsing.context")
    with over_fake_ldb(*names) as modules:
        yield dict(zip(("request", "move", "state", "writer", "faults", "error",
                        "handler", "context"), modules, strict=True))


# A request body with the elements given; None leaves an element out.
def body(role: Optional[str] = "RIDMaster", seize: Optional[str] = "false") -> str:
    parts = [f"<OperationMasterRole>{role}</OperationMasterRole>" if role is not None else "",
             f"<Seize>{seize}</Seize>" if seize is not None else ""]
    return (f'<MoveADOperationMasterRoleRequest xmlns="{CA}">'
            f'{"".join(parts)}</MoveADOperationMasterRoleRequest>')


# The whole SOAP request the ActiveDirectory module sends ([MS-ADCAP] 4.2.6).
def request(inner: str, message_id: str = "urn:uuid:fsmo-1") -> str:
    return ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:a="http://www.w3.org/2005/08/addressing">'
            f'<s:Header><a:Action>{ACTION}</a:Action>'
            f'<a:MessageID>{message_id}</a:MessageID>'
            f'<ca:Server xmlns:ca="{CA}">ldap:389</ca:Server></s:Header>'
            f'<s:Body>{inner}</s:Body></s:Envelope>')


# Moves a role over a fake directory and answers WasSeized.
def move(fsmo: Dict[str, Any], samdb: FakeSamDB, role: str, seize: bool) -> bool:
    db = FakeSambaDB(samdb)
    mover = fsmo["move"].FsmoRoleMove(fsmo["state"].FsmoRoleState(db),
                                      fsmo["writer"].FsmoRoleWriter(db))
    return bool(mover.run(role, seize))


# The rootDSE write a transfer of the role makes.
def become(role: str) -> tuple[str, Dict[str, Any]]:
    name = {"PDCEmulator": "becomePdc", "RIDMaster": "becomeRidMaster",
            "InfrastructureMaster": "becomeInfrastructureMaster",
            "SchemaMaster": "becomeSchemaMaster",
            "DomainNamingMaster": "becomeDomainMaster"}[role]
    value = DOMAIN_SID if role == "PDCEmulator" else b"1"
    return "", {name: ([value], FLAG_MOD_REPLACE)}


# The owner write a seizure of the role makes: this DC's own dsServiceName.
def seizure(role: str) -> tuple[str, Dict[str, Any]]:
    return ROLE_DNS[role], {"fSMORoleOwner": ([OWN.encode()], FLAG_MOD_REPLACE)}


# --- The request -------------------------------------------------------------

# Every role of the 2.2.5.3 enumeration is read, with its Seize flag.
@pytest.mark.parametrize("role", ROLES)
def test_each_role_and_its_seize_flag_are_read(fsmo: Dict[str, Any], role: str) -> None:
    parse = fsmo["request"].FsmoMoveRequest.parse
    assert parse(request(body(role, "true"))) == (role, True)
    assert parse(request(body(role, "false"))) == (role, False)


# 3.4.4.6.2.3: no OperationMasterRole means the PDC emulator; no Seize, no seizure.
def test_absent_elements_mean_the_pdc_emulator_and_no_seizure(fsmo: Dict[str, Any]) -> None:
    assert fsmo["request"].FsmoMoveRequest.parse(request(body(None, None))) == (
        "PDCEmulator", False)


# Seize is an xs:boolean: 1 and 0 are its other forms, and case was never checked.
@pytest.mark.parametrize("text, flag", [("1", True), ("0", False), ("True", True),
                                        (" false ", False)])
def test_seize_takes_every_boolean_form(fsmo: Dict[str, Any], text: str, flag: bool) -> None:
    assert fsmo["request"].FsmoMoveRequest.parse(request(body("RIDMaster", text)))[1] is flag


# A value the schema does not allow is a bad parameter naming its element.
@pytest.mark.parametrize("role, seize, element", [
    ("RidMaster", "false", "OperationMasterRole"),
    ("", "false", "OperationMasterRole"),
    ("DomainDnsZonesMaster", "false", "OperationMasterRole"),
    ("RIDMaster", "yes", "Seize"),
])
def test_an_invalid_element_is_a_bad_parameter(fsmo: Dict[str, Any], role: str, seize: str,
                                               element: str) -> None:
    error = fsmo["error"]
    with pytest.raises(error.FsmoMoveError) as raised:
        fsmo["request"].FsmoMoveRequest.parse(request(body(role, seize)))
    assert (raised.value.kind, raised.value.parameter) == (error.ARGUMENT, element)


# A request without its body moves nothing, not even the default role.
def test_a_request_without_its_body_is_a_bad_parameter(fsmo: Dict[str, Any]) -> None:
    error = fsmo["error"]
    with pytest.raises(error.FsmoMoveError) as raised:
        fsmo["request"].FsmoMoveRequest.parse(request(""))
    assert raised.value.kind == error.ARGUMENT


# --- The transfer ------------------------------------------------------------

# A transfer is one rootDSE write, the role's become* operation with the value
# 3.4.4.6.2.3.1 gives it; fSMORoleOwner is left to Samba.
@pytest.mark.parametrize("role", ROLES)
def test_a_transfer_writes_only_the_rootdse_operation(fsmo: Dict[str, Any], role: str) -> None:
    samdb = held_by_other()
    assert move(fsmo, samdb, role, seize=False) is False
    assert samdb.writes() == [become(role)]
    assert samdb.owners[ROLE_DNS[role]] == OWN


# With Seize, a transfer that succeeds is all there is: WasSeized is false.
def test_a_successful_transfer_is_not_a_seizure(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    assert move(fsmo, samdb, "SchemaMaster", seize=True) is False
    assert samdb.writes() == [become("SchemaMaster")]


# A role this DC holds is transferred all the same: Samba answers it without a
# change, and the caller's rights are checked as for any transfer.
def test_a_role_already_held_is_a_transfer_that_changes_nothing(fsmo: Dict[str, Any]) -> None:
    samdb = FakeSamDB({dn: OWN for dn in ROLE_DNS.values()})
    samdb.transfer = "silent"
    assert move(fsmo, samdb, "PDCEmulator", seize=True) is False
    assert samdb.writes() == [become("PDCEmulator")]


# Without Seize, a failed transfer is the failure: nothing is seized.
def test_a_failed_transfer_without_seize_writes_no_owner(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    samdb.transfer = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer: WERR_DS_DRA_INTERNAL_ERROR")
    with pytest.raises(LdbError):
        move(fsmo, samdb, "InfrastructureMaster", seize=False)
    assert samdb.writes() == [become("InfrastructureMaster")]
    assert samdb.owners[ROLE_DNS["InfrastructureMaster"]] == OTHER


# A transfer Samba reports as done while the role object still names the old
# owner is no transfer: without Seize it fails.
def test_a_transfer_that_moved_nothing_fails(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    samdb.transfer = "silent"
    with pytest.raises(fsmo["error"].FsmoMoveError, match="still"):
        move(fsmo, samdb, "DomainNamingMaster", seize=False)


# --- The seizure -------------------------------------------------------------

# With Seize, a failed transfer is followed by the seizure: this DC's own
# dsServiceName, never another nTDSDSA, replaces the owner in a transaction.
@pytest.mark.parametrize("role", [r for r in ROLES if r != "RIDMaster"])
def test_a_failed_transfer_with_seize_seizes(fsmo: Dict[str, Any], role: str) -> None:
    samdb = held_by_other()
    samdb.transfer = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer: WERR_TIMEOUT")
    assert move(fsmo, samdb, role, seize=True) is True
    assert samdb.writes() == [become(role), seizure(role)]
    assert samdb.log[1:] == [("start",), ("modify", *seizure(role)), ("commit",)]
    assert samdb.owners[ROLE_DNS[role]] == OWN


# Seizing the RID master also creates this DC's RID Set, in the same
# transaction, as samba-tool fsmo seize does.
def test_a_rid_master_seizure_creates_the_rid_set(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    samdb.transfer = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer")
    assert move(fsmo, samdb, "RIDMaster", seize=True) is True
    assert samdb.log[1:] == [("start",), ("modify", *seizure("RIDMaster")), ("rid_set",),
                             ("commit",)]


# A DC that has a RID Set already gets the owner alone, in a new transaction.
def test_an_existing_rid_set_leaves_the_owner_write_alone(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    samdb.transfer = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer")
    samdb.rid_set_error = LdbError(ERR_ENTRY_ALREADY_EXISTS, "RID Set exists")
    assert move(fsmo, samdb, "RIDMaster", seize=True) is True
    assert samdb.log[1:] == [
        ("start",), ("modify", *seizure("RIDMaster")), ("rid_set",), ("cancel",),
        ("start",), ("modify", *seizure("RIDMaster")), ("commit",)]
    assert samdb.owners[ROLE_DNS["RIDMaster"]] == OWN


# Any other RID Set failure cancels the seizure whole.
def test_a_failed_rid_set_cancels_the_seizure(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    samdb.transfer = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer")
    samdb.rid_set_error = LdbError(ERR_UNAVAILABLE, "RID pool exhausted")
    with pytest.raises(LdbError, match="RID pool"):
        move(fsmo, samdb, "RIDMaster", seize=True)
    assert samdb.log[-1] == ("cancel",)
    assert samdb.owners[ROLE_DNS["RIDMaster"]] == OTHER


# A role with no owner cannot be transferred: refused without Seize, as
# samba-tool refuses it, and seized with it, without a transfer being tried.
def test_a_role_without_owner_is_refused_or_seized(fsmo: Dict[str, Any]) -> None:
    samdb = FakeSamDB({dn: None for dn in ROLE_DNS.values()})
    with pytest.raises(fsmo["error"].FsmoMoveError, match="Try 'seize'"):
        move(fsmo, samdb, "PDCEmulator", seize=False)
    assert samdb.writes() == []
    assert move(fsmo, samdb, "PDCEmulator", seize=True) is True
    assert samdb.writes() == [seizure("PDCEmulator")]


# A role this DC holds is never re-seized, even when its transfer fails.
def test_a_role_already_held_is_never_seized(fsmo: Dict[str, Any]) -> None:
    samdb = FakeSamDB({dn: OWN for dn in ROLE_DNS.values()})
    samdb.transfer = LdbError(ERR_INSUFFICIENT_ACCESS_RIGHTS, "Denied rootDSE modify")
    with pytest.raises(LdbError):
        move(fsmo, samdb, "PDCEmulator", seize=True)
    assert samdb.writes() == [become("PDCEmulator")]


# A read-only DC holds no role: refused before any write, with the PDC refusal
# of 3.4.4.6.8.2 for the PDC emulator and 3.4.4.6.8.3 for the others.
@pytest.mark.parametrize("role", ROLES)
def test_a_read_only_dc_refuses_before_writing(fsmo: Dict[str, Any], role: str) -> None:
    error = fsmo["error"]
    samdb = held_by_other()
    samdb.rodc = True
    with pytest.raises(error.FsmoMoveError) as raised:
        move(fsmo, samdb, role, seize=True)
    expected = error.PDC_REFUSAL if role == "PDCEmulator" else error.UNWILLING
    assert raised.value.kind == expected
    assert samdb.log == []


# --- The faults --------------------------------------------------------------

# The fault's code, subcode, action, and the detail's non-nil error element.
def fault_parts(answer: str) -> Dict[str, Any]:
    root = ET.fromstring(answer)
    detail = root.find(f".//{{{CA}}}MoveADOperationMasterRoleFault")
    assert detail is not None
    filled = [child for child in detail if child.text or len(child)]
    return {
        "action": root.findtext(f".//{WSA}Action"),
        "relates": root.findtext(f".//{WSA}RelatesTo"),
        "code": root.findtext(f".//{S}Code/{S}Value"),
        "subcode": root.findtext(f".//{S}Subcode/{S}Value"),
        "filled": {child.tag.split("}")[1]: child for child in filled},
        "order": [child.tag.split("}")[1] for child in detail],
    }


# A bad parameter is the sender's fault, with an ArgumentError (3.4.4.6.8.1).
def test_a_bad_parameter_answers_an_argument_error(fsmo: Dict[str, Any]) -> None:
    error = fsmo["error"].FsmoMoveError("'x' is not an operation master role.",
                                        fsmo["error"].ARGUMENT, "OperationMasterRole")
    parts = fault_parts(fsmo["faults"].FsmoFaults.fault_for("urn:uuid:a", error))
    assert (parts["code"], parts["subcode"]) == ("s:Sender", "ca:MoveADOperationMasterRoleFault")
    assert (parts["action"], parts["relates"]) == (FAULT_ACTION, "urn:uuid:a")
    assert parts["order"] == ["ArgumentError", "DirectoryError", "Error", "ShortError"]
    assert list(parts["filled"]) == ["ArgumentError"]
    assert parts["filled"]["ArgumentError"].findtext(f"{{{CA}}}ParameterName") == (
        "OperationMasterRole")


# A directory error carries its LDAP code and the Win32 code of the
# [MS-ADCAP] 2.2.4.7.7 table (3.4.4.6.8.4).
def test_a_directory_error_carries_its_ldap_and_win32_codes(fsmo: Dict[str, Any]) -> None:
    error = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer: WERR_TIMEOUT")
    parts = fault_parts(fsmo["faults"].FsmoFaults.fault_for("urn:uuid:d", error))
    assert parts["code"] == "s:Receiver"
    directory = parts["filled"]["DirectoryError"]
    assert directory.findtext(f"{{{CA}}}ErrorCode") == "52"
    assert directory.findtext(f"{{{CA}}}Win32ErrorCode") == "8207"
    assert directory.findtext(f"{{{CA}}}Message") == "Failed FSMO transfer: WERR_TIMEOUT"


# Missing rights are the authorization fault: Error and ShortError (3.4.4.6.8.5).
def test_missing_rights_answer_the_authorization_fault(fsmo: Dict[str, Any]) -> None:
    error = LdbError(ERR_INSUFFICIENT_ACCESS_RIGHTS, "Denied rootDSE modify for non-administrator")
    parts = fault_parts(fsmo["faults"].FsmoFaults.fault_for("urn:uuid:r", error))
    assert sorted(parts["filled"]) == ["Error", "ShortError"]
    assert parts["subcode"] == "ca:MoveADOperationMasterRoleFault"


# The PDC refusal carries the code 3.4.4.6.8.2 gives; the other roles' refusal
# is the Error and ShortError of 3.4.4.6.8.3.
def test_read_only_refusals_answer_their_own_faults(fsmo: Dict[str, Any]) -> None:
    error = fsmo["error"]
    pdc = fault_parts(fsmo["faults"].FsmoFaults.fault_for(
        "urn:uuid:p", error.FsmoMoveError("no", error.PDC_REFUSAL)))
    assert pdc["filled"]["DirectoryError"].findtext(f"{{{CA}}}ErrorCode") == "-2147016651"
    other = fault_parts(fsmo["faults"].FsmoFaults.fault_for(
        "urn:uuid:u", error.FsmoMoveError("no", error.UNWILLING)))
    assert sorted(other["filled"]) == ["Error", "ShortError"]


# --- The handler -------------------------------------------------------------

# Runs the handler on a request over a fake directory. The handler is built
# without BaseHandler's constructor, whose serializers this action never uses.
def handled(fsmo: Dict[str, Any], samdb: FakeSamDB, xml: str) -> str:
    handler_class = fsmo["handler"].MoveOperationMasterRoleHandler
    handler = handler_class.__new__(handler_class)
    handler.logger = logging.getLogger("tests")
    handler.db = FakeSambaDB(samdb)
    handler.envelope = __import__("classes.soap.soap_envelope",
                                  fromlist=["SoapEnvelope"]).SoapEnvelope
    return str(handler.handle(fsmo["context"].RequestContext.from_xml(xml)))


# The response is the 3.4.4.6.2.5 element with WasSeized, related to the request.
@pytest.mark.parametrize("fails, seized", [(False, "false"), (True, "true")])
def test_the_response_says_whether_the_role_was_seized(
        fsmo: Dict[str, Any], fails: bool, seized: str) -> None:
    samdb = held_by_other()
    if fails:
        samdb.transfer = LdbError(ERR_UNAVAILABLE, "Failed FSMO transfer")
    root = ET.fromstring(handled(fsmo, samdb, request(body("RIDMaster", "true"))))
    assert root.findtext(f".//{WSA}Action") == f"{ACTION}Response"
    assert root.findtext(f".//{WSA}RelatesTo") == "urn:uuid:fsmo-1"
    assert root.findtext(f".//{{{CA}}}MoveADOperationMasterRoleResponse/"
                         f"{{{CA}}}WasSeized") == seized


# A refused request answers its fault and writes nothing.
def test_a_refused_request_answers_a_fault(fsmo: Dict[str, Any]) -> None:
    samdb = held_by_other()
    parts = fault_parts(handled(fsmo, samdb, request(body("Nobody", "true"))))
    assert (parts["code"], parts["relates"]) == ("s:Sender", "urn:uuid:fsmo-1")
    assert samdb.log == []
