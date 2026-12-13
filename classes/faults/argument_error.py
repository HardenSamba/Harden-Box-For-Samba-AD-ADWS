"""A custom action request this server refuses because of one of its elements."""
from classes.faults.exceptions import ADWSException


# A refused custom action request and the request element at fault, which the
# fault names in its ArgumentError ([MS-ADCAP] 2.2.4.5).
class CustomActionArgumentError(ADWSException):

    # Records the message and the request element at fault.
    def __init__(self, message: str, parameter: str) -> None:
        super().__init__(message)
        self.parameter = parameter
