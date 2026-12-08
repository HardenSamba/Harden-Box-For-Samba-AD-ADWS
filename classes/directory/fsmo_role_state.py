"""What a FSMO role move decides on, read through the caller's connection."""
from typing import Any, Optional

import ldb
from src.directory.fsmo_roles import FSMO_ROLE_ATTR, FSMO_ROLE_DN_TEMPLATES

from classes.directory.samba_db import SambaDB


# Reads the role objects, their owners, and who this DC is: its own nTDSDSA
# object (dsServiceName) and whether it is read-only.
class FsmoRoleState:

    # Keeps the connection, opened as the caller.
    def __init__(self, db: SambaDB) -> None:
        self.db = db

    # The object whose fSMORoleOwner names the role's holder.
    def role_dn(self, role: str) -> str:
        return FSMO_ROLE_DN_TEMPLATES[role].format(
            domain_dn=self.db.naming_context("defaultNamingContext"),
            config_dn=self.db.naming_context("configurationNamingContext"),
            schema_dn=self.db.naming_context("schemaNamingContext"),
        )

    # The role's owner as the object names it, None when it names none.
    def owner(self, role_dn: str) -> Optional[str]:
        found: Any = self.db.db.search(
            base=role_dn, scope=ldb.SCOPE_BASE, attrs=[FSMO_ROLE_ATTR])
        values: Any = found[0].get(FSMO_ROLE_ATTR) if found else None
        if not values:
            return None
        raw: Any = values[0]
        return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)

    # Whether the DN names this DC's own nTDSDSA object, the DC serving the
    # request, which is the only one a move gives a role to.
    def is_own(self, owner: Optional[str]) -> bool:
        if owner is None:
            return False
        samdb: Any = self.db.db
        return bool(ldb.Dn(samdb, owner) == ldb.Dn(samdb, samdb.get_dsServiceName()))

    # Whether this DC is read-only, which holds no role ([MS-ADCAP] 3.4.4.6.2.3).
    def is_rodc(self) -> bool:
        return bool(self.db.db.am_rodc())
