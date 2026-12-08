"""The detail of a custom action fault with its argument or directory error."""
import html
from typing import Tuple

from src.soap.namespaces import CUSTOM_ACTIONS, XSI

NIL_ARGUMENT = '<ArgumentError xsi:nil="true"></ArgumentError>'
NIL_DIRECTORY = '<DirectoryError xsi:nil="true"></DirectoryError>'
NIL_ERRORS = '<Error xsi:nil="true"></Error><ShortError xsi:nil="true"></ShortError>'


# Builds the detail of [MS-ADCAP] 2.2.4.6 CustomActionFault with its
# ArgumentError (2.2.4.5) or its DirectoryError (2.2.4.7) filled, the rest nil.
class CustomActionDetails:

    # The detail naming the request element that was wrong.
    @staticmethod
    def argument_error(fault_name: str, message: str, parameter: str) -> str:
        text = html.escape(message)
        argument = (
            f'<ArgumentError><Message>{text}</Message>'
            f'<ParameterName>{html.escape(parameter)}</ParameterName>'
            f'<ShortMessage>{text}</ShortMessage></ArgumentError>'
        )
        return CustomActionDetails._wrap(fault_name, argument + NIL_DIRECTORY)

    # The detail carrying a directory error: its ErrorCode and Win32ErrorCode.
    @staticmethod
    def directory_error(fault_name: str, message: str, codes: Tuple[str, str]) -> str:
        text = html.escape(message)
        directory = (
            f'<DirectoryError><ErrorCode>{html.escape(codes[0])}</ErrorCode>'
            '<ExtendedErrorMessage xsi:nil="true"></ExtendedErrorMessage>'
            '<MatchedDN xsi:nil="true"></MatchedDN>'
            f'<Message>{text}</Message>'
            '<Referral xsi:nil="true"></Referral>'
            f'<ShortMessage>{text}</ShortMessage>'
            f'<Win32ErrorCode>{html.escape(codes[1])}</Win32ErrorCode></DirectoryError>'
        )
        return CustomActionDetails._wrap(fault_name, NIL_ARGUMENT + directory)

    # The fault's own element around the four fields, in their schema order.
    @staticmethod
    def _wrap(fault_name: str, errors: str) -> str:
        return (
            f'<{fault_name} xmlns="{CUSTOM_ACTIONS}" xmlns:xsi="{XSI}">'
            f'{errors}{NIL_ERRORS}</{fault_name}>'
        )
