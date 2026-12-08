"""The two writes that move a FSMO role, made through the caller's connection."""
from typing import Any

import ldb
from src.directory.fsmo_roles import (
    FSMO_BECOME_ATTRS,
    FSMO_ROLE_ATTR,
    PDC_EMULATOR,
    RID_MASTER,
)

from classes.directory.samba_db import SambaDB


# Writes a transfer, the rootDSE operation of [MS-ADCAP] 3.4.4.6.2.3.1, or a
# seizure, the fSMORoleOwner of 3.4.4.6.2.3.2, as samba-tool fsmo does.
class FsmoRoleWriter:

    # Keeps the connection, opened as the caller, whose rights Samba checks.
    def __init__(self, db: SambaDB) -> None:
        self.db = db

    # Writes the role's become* operation on the rootDSE: this DC asks the
    # current owner for the role and holds it once the owner hands it over.
    def transfer(self, role: str) -> None:
        name = FSMO_BECOME_ATTRS[role]
        samdb: Any = self.db.db
        message: Any = ldb.Message(ldb.Dn(samdb, ""))
        message[name] = ldb.MessageElement(
            [self._become_value(role)], ldb.FLAG_MOD_REPLACE, name)
        samdb.modify(message)

    # The value 3.4.4.6.2.3.1 writes: the domain SID, in binary, for becomePdc,
    # and 1 for the other roles.
    def _become_value(self, role: str) -> bytes:
        if role != PDC_EMULATOR:
            return b"1"
        found: Any = self.db.db.search(
            base=self.db.naming_context("defaultNamingContext"),
            scope=ldb.SCOPE_BASE, attrs=["objectSid"])
        return bytes(found[0]["objectSid"][0])

    # Names this DC's nTDSDSA object as the role's owner. For the RID master it
    # also creates this DC's RID Set, and writes the owner alone when one exists.
    def seize(self, role: str, role_dn: str) -> None:
        samdb: Any = self.db.db
        message: Any = ldb.Message(ldb.Dn(samdb, role_dn))
        message[FSMO_ROLE_ATTR] = ldb.MessageElement(
            [samdb.get_dsServiceName().encode("utf-8")],
            ldb.FLAG_MOD_REPLACE, FSMO_ROLE_ATTR)
        try:
            self._write(message, role == RID_MASTER)
        except ldb.LdbError as error:
            if role != RID_MASTER or error.args[0] != ldb.ERR_ENTRY_ALREADY_EXISTS:
                raise
            self._write(message, False)

    # Writes the owner and, if asked, this DC's own RID Set in one transaction,
    # cancelled whole when either fails.
    def _write(self, message: Any, rid_set: bool) -> None:
        samdb: Any = self.db.db
        samdb.transaction_start()
        try:
            samdb.modify(message)
            if rid_set:
                samdb.create_own_rid_set()
        except BaseException:
            samdb.transaction_cancel()
            raise
        samdb.transaction_commit()
