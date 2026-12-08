"""Reads a MoveADOperationMasterRoleRequest ([MS-ADCAP] 3.4.4.6.2.2)."""
from typing import Any, Dict, Optional, Tuple

from src.directory.fsmo_roles import DEFAULT_FSMO_ROLE, FSMO_ROLE_DN_TEMPLATES
from src.soap.namespaces import CUSTOM_ACTIONS

from classes.faults.fsmo_move_error import ARGUMENT, FsmoMoveError
from classes.parsing.body_parser import BodyParser

REQUEST_ELEMENT = "MoveADOperationMasterRoleRequest"
ROLE_ELEMENT = "OperationMasterRole"
SEIZE_ELEMENT = "Seize"

# The xs:boolean lexical forms, read without regard to case as before.
XS_BOOLEAN: Dict[str, bool] = {"true": True, "1": True, "false": False, "0": False}


# The role and the Seize flag a MoveADOperationMasterRole request carries.
class FsmoMoveRequest:

    # Reads both elements. A value the schema does not allow is a bad parameter
    # (3.4.4.6.8.1); a missing body is too, rather than a default move.
    @staticmethod
    def parse(raw_xml: str) -> Tuple[str, bool]:
        body: Any = BodyParser(raw_xml).find_custom_body(REQUEST_ELEMENT)
        if body is None:
            raise FsmoMoveError(
                f"The request carries no {REQUEST_ELEMENT} element.",
                ARGUMENT, REQUEST_ELEMENT)
        role = FsmoMoveRequest._role(FsmoMoveRequest._text(body, ROLE_ELEMENT))
        return role, FsmoMoveRequest._seize(FsmoMoveRequest._text(body, SEIZE_ELEMENT))

    # The text of one child element: None when it is absent, "" when empty.
    @staticmethod
    def _text(body: Any, name: str) -> Optional[str]:
        element: Any = body.find(f"{{{CUSTOM_ACTIONS}}}{name}")
        return None if element is None else str(element.text or "")

    # The role named, PDCEmulator when the element is absent (3.4.4.6.2.3).
    @staticmethod
    def _role(text: Optional[str]) -> str:
        if text is None:
            return DEFAULT_FSMO_ROLE
        if text not in FSMO_ROLE_DN_TEMPLATES:
            raise FsmoMoveError(
                f"'{text}' is not an operation master role.", ARGUMENT, ROLE_ELEMENT)
        return text

    # The Seize flag, false when the element is absent (3.4.4.6.2.4).
    @staticmethod
    def _seize(text: Optional[str]) -> bool:
        if text is None:
            return False
        flag = XS_BOOLEAN.get(text.strip().lower())
        if flag is None:
            raise FsmoMoveError(f"'{text}' is not a boolean.", ARGUMENT, SEIZE_ELEMENT)
        return flag
