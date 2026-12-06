import html
from typing import Any

from src.faults.fault_codes import WSEN_INVALID_CONTEXT
from src.soap.namespaces import CUSTOM_ACTIONS, FAULT_NS, WSEN, XSI

from classes.soap.soap_envelope import SoapEnvelope

WSEN_FAULT_ACTION = f"{WSEN}/fault"


# Builds the SOAP faults the handlers answer with, each related to the request
# whose MessageID it is given.
class FaultBuilder:

    SENDER = "s:Sender"
    RECEIVER = "s:Receiver"

    # Builds a receiver fault whose DirectoryAccess detail carries the short
    # error a client branches on and the full message.
    @classmethod
    def directory_error(cls, relates_to: str, message: str, short_error: str = "") -> Any:
        da_ns = "http://schemas.microsoft.com/2006/11/IdentityManagement/DirectoryAccess"
        detail = (
            f'<da:Fault xmlns:da="{da_ns}">'
            f'<da:ShortError>{html.escape(short_error or message)}</da:ShortError>'
            f'<da:LongError>{html.escape(message)}</da:LongError>'
            f'</da:Fault>'
        )
        return SoapEnvelope.fault(relates_to, cls.RECEIVER, message, detail)

    # Builds a bare sender fault for a request the caller may not make.
    @classmethod
    def access_denied(cls, relates_to: str, message: str = "Access denied") -> Any:
        return SoapEnvelope.fault(relates_to, cls.SENDER, message)

    # Builds the fault of a custom action: its own subcode, the AD Data fault
    # action and the four-field detail the ActiveDirectory module reads.
    @classmethod
    def custom_action_fault(cls, relates_to: str, fault_name: str, message: str) -> Any:
        detail = (
            f'<{fault_name} xmlns="{CUSTOM_ACTIONS}" xmlns:xsi="{XSI}">'
            f'<ArgumentError xsi:nil="true"></ArgumentError>'
            f'<DirectoryError xsi:nil="true"></DirectoryError>'
            f'<Error>{html.escape(message)}</Error>'
            f'<ShortError>{html.escape(message)}</ShortError>'
            f'</{fault_name}>'
        )
        return SoapEnvelope.fault(
            relates_to, cls.RECEIVER, message, detail,
            subcode=f"ca:{fault_name}", action=FAULT_NS,
        )

    # Builds the wsen:InvalidEnumerationContext fault of [MS-WSDS] 3.1.4.2.1.2,
    # 3.1.4.3.1.1 and 3.1.4.4.1.1: sender code, that subcode, the WS-Enumeration
    # fault action, and no detail, which the specification allows.
    @classmethod
    def invalid_enumeration_context(cls, relates_to: str, context_id: str) -> Any:
        return SoapEnvelope.fault(
            relates_to, cls.SENDER,
            f"Invalid or expired enumeration context: {context_id}",
            subcode=f"wsen:{WSEN_INVALID_CONTEXT}", action=WSEN_FAULT_ACTION,
        )
