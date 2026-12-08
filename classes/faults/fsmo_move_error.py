"""A FSMO role move this server refuses, and the fault the refusal calls for."""
from classes.faults.exceptions import ADWSException

# Bad Parameter Error, [MS-ADCAP] 3.4.4.6.8.1: a request element is invalid.
ARGUMENT = "argument"
# Could Not Transfer PDC FSMO Error, 3.4.4.6.8.2: this DC cannot hold the PDC role.
PDC_REFUSAL = "pdc"
# Unwilling to Perform Error, 3.4.4.6.8.3: this DC cannot hold another role.
UNWILLING = "unwilling"
# Directory Error, 3.4.4.6.8.4: the move failed for an implementation reason.
DIRECTORY = "directory"


# A role move refused by this server rather than by the directory: its fault
# kind and, for a bad parameter, the request element at fault.
class FsmoMoveError(ADWSException):

    # Records the message, the fault kind and the request element at fault.
    def __init__(self, message: str, kind: str, parameter: str = "") -> None:
        super().__init__(message)
        self.kind = kind
        self.parameter = parameter
