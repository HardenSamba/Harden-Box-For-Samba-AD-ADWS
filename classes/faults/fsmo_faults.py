"""The MoveADOperationMasterRole faults of [MS-ADCAP] 3.4.4.6.8."""
from typing import Tuple

import ldb
from src.faults.ldap_win32 import (
    LDAP_INSUFFICIENT_ACCESS_RIGHTS,
    LDAP_UNWILLING_TO_PERFORM,
    win32_error,
)
from src.soap.namespaces import FAULT_NS

from classes.faults.custom_action_details import CustomActionDetails
from classes.faults.faults import FaultBuilder
from classes.faults.fsmo_move_error import ARGUMENT, PDC_REFUSAL, UNWILLING, FsmoMoveError
from classes.soap.soap_envelope import SoapEnvelope

FAULT_NAME = "MoveADOperationMasterRoleFault"
BAD_PARAMETER_REASON = "The operation failed because of a bad parameter."
DIRECTORY_REASON = "Active Directory returned an error processing the operation."
# ERROR_DS_UNWILLING_TO_PERFORM as an HRESULT, the code 3.4.4.6.8.2 reports.
PDC_CODES: Tuple[str, str] = ("-2147016651", "-2147016651")


# Answers a failed role move with the fault 3.4.4.6.8 defines for its cause.
class FsmoFaults:

    # Picks the fault for this server's own refusals, for the directory's
    # errors, and for anything else, which keeps the plain custom action fault.
    @classmethod
    def fault_for(cls, relates_to: str, error: Exception) -> str:
        if isinstance(error, FsmoMoveError):
            return cls._refusal(relates_to, error)
        if isinstance(error, ldb.LdbError):
            return cls._directory(relates_to, int(error.args[0]), str(error.args[-1]))
        return str(FaultBuilder.custom_action_fault(relates_to, FAULT_NAME, str(error)))

    # Bad parameter (3.4.4.6.8.1), PDC role on a read-only DC (.2), another
    # role there (.3), or a move this server could not complete (.4).
    @classmethod
    def _refusal(cls, relates_to: str, error: FsmoMoveError) -> str:
        if error.kind == ARGUMENT:
            detail = CustomActionDetails.argument_error(
                FAULT_NAME, error.message, error.parameter)
            return cls._fault(relates_to, FaultBuilder.SENDER, BAD_PARAMETER_REASON, detail)
        if error.kind == UNWILLING:
            return str(FaultBuilder.custom_action_fault(relates_to, FAULT_NAME, error.message))
        code = LDAP_UNWILLING_TO_PERFORM
        codes = PDC_CODES if error.kind == PDC_REFUSAL else (str(code), str(win32_error(code)))
        detail = CustomActionDetails.directory_error(FAULT_NAME, error.message, codes)
        return cls._fault(relates_to, FaultBuilder.RECEIVER, DIRECTORY_REASON, detail)

    # A directory error: missing rights are the authorization fault (.5), any
    # other code is reported with its Win32 translation (.4).
    @classmethod
    def _directory(cls, relates_to: str, code: int, message: str) -> str:
        if code == LDAP_INSUFFICIENT_ACCESS_RIGHTS:
            return str(FaultBuilder.custom_action_fault(relates_to, FAULT_NAME, message))
        codes = (str(code), str(win32_error(code)))
        detail = CustomActionDetails.directory_error(FAULT_NAME, message, codes)
        return cls._fault(relates_to, FaultBuilder.RECEIVER, DIRECTORY_REASON, detail)

    # The fault itself: this action's subcode and the AD Data fault action.
    @staticmethod
    def _fault(relates_to: str, code: str, reason: str, detail: str) -> str:
        return SoapEnvelope.fault(
            relates_to, code, reason, detail, subcode=f"ca:{FAULT_NAME}", action=FAULT_NS)
