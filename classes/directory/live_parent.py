"""The parent a restored object comes back under must be a live object."""
from typing import Any

import ldb

from classes.faults.exceptions import ADWSObjectNotFoundException

# ERROR_DS_NO_PARENT_OBJECT ([MS-ERREF] 2.2), what AD refuses such a restore with.
ERROR_DS_NO_PARENT_OBJECT = 0x2089
NO_PARENT_TEXT = (
    "The operation could not be performed because the object's parent is "
    "either uninstantiated or deleted"
)


# Refuses a restore whose new parent is missing or deleted: a base search
# without visibility controls finds live objects only.
def require_live_parent(samdb: Any, target: str) -> None:
    parent = ldb.Dn(samdb, target).parent()
    try:
        found: Any = samdb.search(base=parent, scope=ldb.SCOPE_BASE, attrs=["objectClass"])
    except ldb.LdbError as error:
        if error.args[0] != ldb.ERR_NO_SUCH_OBJECT:
            raise
        found = []
    if len(found) != 1:
        raise ADWSObjectNotFoundException(
            f"{ERROR_DS_NO_PARENT_OBJECT:08X}: {NO_PARENT_TEXT}: {parent}",
            code=ERROR_DS_NO_PARENT_OBJECT,
        )
