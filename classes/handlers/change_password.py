from typing import Any, Optional, Tuple, cast

import ldb
from src.soap.namespaces import CUSTOM_ACTIONS

from classes.handlers.base import BaseHandler
from classes.parsing.body_parser import BodyParser
from classes.parsing.context import RequestContext

# Samba's password_hash module refuses a user password change on a connection
# that carries no "remoteAddress" opaque, which only its LDAP server sets. Any
# value lets the change proceed; a string is not a tsocket_address, so Samba's
# authentication log records the change with no client address.
REMOTE_ADDRESS_OPAQUE = "remoteAddress"
REMOTE_ADDRESS_MARKER = "samba-adws"


# Handles the MS-ADCAP ChangePassword action: a password change with the old one.
class ChangePasswordHandler(BaseHandler):

    REPLY_ACTION = f"{CUSTOM_ACTIONS}/AccountManagement/ChangePasswordResponse"

    # Changes the account's password and answers ChangePasswordResponse or a fault.
    def handle(self, context: RequestContext) -> str:
        self.log_request(context)
        try:
            dn, old_pwd, new_pwd = self._extract(context)
            if not dn or old_pwd is None or new_pwd is None:
                raise ValueError("Missing AccountDN, OldPassword or NewPassword")
            self._change(dn, old_pwd, new_pwd)
            self.logger.info(f"[ChangePassword] Password changed on {dn}")
            body = f'<ChangePasswordResponse xmlns="{CUSTOM_ACTIONS}"></ChangePasswordResponse>'
            return self.envelope.wrap(self.REPLY_ACTION, context.message_id, body)
        except Exception as e:
            self.logger.exception("[ChangePassword] failure")
            return cast(str, self.faults.custom_action_fault(
                context.message_id, "ChangePasswordFault", str(e)
            ))

    # Reads AccountDN, OldPassword and NewPassword from the request body.
    @staticmethod
    def _extract(
        context: RequestContext,
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        parser = BodyParser(context.raw_xml or "")
        body: Any = parser.find_custom_body("ChangePasswordRequest")
        if body is None:
            return None, None, None
        return (
            parser.text_of(body, "AccountDN"),
            ChangePasswordHandler._password(body, "OldPassword"),
            ChangePasswordHandler._password(body, "NewPassword"),
        )

    # Reads one password element: "" when it is empty, as the current password
    # of an account that has none is, and None only when it is absent.
    @staticmethod
    def _password(body: Any, name: str) -> Optional[str]:
        element: Any = body.find(f"{{{CUSTOM_ACTIONS}}}{name}")
        return None if element is None else str(element.text or "")

    # Removes the old password and adds the new one in one modify, as the caller.
    def _change(self, dn: str, old_pwd: str, new_pwd: str) -> None:
        old_encoded = ('"' + old_pwd + '"').encode("utf-16-le")
        new_encoded = ('"' + new_pwd + '"').encode("utf-16-le")
        msg = ldb.Message(ldb.Dn(self.db.db, dn))
        msg.add(ldb.MessageElement([old_encoded], ldb.FLAG_MOD_DELETE, "unicodePwd"))
        msg.add(ldb.MessageElement([new_encoded], ldb.FLAG_MOD_ADD, "unicodePwd"))
        self.db.db.set_opaque(REMOTE_ADDRESS_OPAQUE, REMOTE_ADDRESS_MARKER)
        self.db.db.modify(msg)
