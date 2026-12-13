"""The ChangeOptionalFeature faults: a bad request element or a directory error."""
import ldb
from src.faults.ldap_win32 import win32_error
from src.soap.namespaces import FAULT_NS

from classes.faults.argument_error import CustomActionArgumentError
from classes.faults.custom_action_details import CustomActionDetails
from classes.faults.faults import FaultBuilder
from classes.faults.fsmo_faults import BAD_PARAMETER_REASON, DIRECTORY_REASON
from classes.soap.soap_envelope import SoapEnvelope

FAULT_NAME = "ChangeOptionalFeatureFault"


# Answers a failed ChangeOptionalFeature with the CustomActionFault detail
# ([MS-ADCAP] 2.2.4.6) its cause fills: ArgumentError or DirectoryError.
class OptionalFeatureFaults:

    # A request element at fault is an ArgumentError (2.2.4.5), a directory
    # refusal a DirectoryError (2.2.4.7); anything else keeps the plain fault.
    @classmethod
    def fault_for(cls, relates_to: str, error: Exception) -> str:
        if isinstance(error, CustomActionArgumentError):
            detail = CustomActionDetails.argument_error(
                FAULT_NAME, error.message, error.parameter)
            return cls._fault(relates_to, FaultBuilder.SENDER, BAD_PARAMETER_REASON, detail)
        if isinstance(error, ldb.LdbError):
            return cls._directory(relates_to, int(error.args[0]), str(error.args[-1]))
        return str(FaultBuilder.custom_action_fault(relates_to, FAULT_NAME, str(error)))

    # The directory's LDAP result code and its Win32 translation (2.2.4.7.7).
    @classmethod
    def _directory(cls, relates_to: str, code: int, message: str) -> str:
        codes = (str(code), str(win32_error(code)))
        detail = CustomActionDetails.directory_error(FAULT_NAME, message, codes)
        return cls._fault(relates_to, FaultBuilder.RECEIVER, DIRECTORY_REASON, detail)

    # The fault itself: this action's subcode and the AD Data fault action.
    @staticmethod
    def _fault(relates_to: str, code: str, reason: str, detail: str) -> str:
        return SoapEnvelope.fault(
            relates_to, code, reason, detail, subcode=f"ca:{FAULT_NAME}", action=FAULT_NS)
