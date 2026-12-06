"""Reads each attribute's [MS-ADDM] syntax name from the schema naming context."""
from typing import Any, Dict, List, Optional, Tuple

import ldb

from src.serialization.schema_syntax_table import addm_syntax_name

SCHEMA_ATTRS: List[str] = ["lDAPDisplayName", "attributeSyntax", "oMSyntax", "oMObjectClass"]


# Maps the lowercased lDAPDisplayName of every attributeSchema object to the
# syntax name its attributeSyntax, oMSyntax and oMObjectClass give it.
def read_schema_syntaxes(samdb: Any) -> Dict[str, str]:
    results: Any = samdb.search(
        base=samdb.get_schema_basedn(), scope=ldb.SCOPE_ONELEVEL,
        expression="(objectClass=attributeSchema)", attrs=SCHEMA_ATTRS)
    syntaxes: Dict[str, str] = {}
    for message in results:
        named = _syntax_of(message)
        if named is not None:
            syntaxes[named[0].lower()] = named[1]
    return syntaxes


# The (lDAPDisplayName, syntax name) of one attributeSchema object, or None
# when a value is missing or the combination is not in [MS-ADTS]'s table.
def _syntax_of(message: Any) -> Optional[Tuple[str, str]]:
    name = _first(message, "lDAPDisplayName").decode("utf-8", "replace")
    om_syntax = _first(message, "oMSyntax")
    if not name or not om_syntax.isdigit():
        return None
    syntax = addm_syntax_name(_first(message, "attributeSyntax").decode("ascii", "replace"),
                              int(om_syntax), _first(message, "oMObjectClass"))
    return (name, syntax) if syntax is not None else None


# The first raw value of an attribute, or no bytes when it has none.
def _first(message: Any, attr: str) -> bytes:
    if attr not in message or len(message[attr]) == 0:
        return b""
    return bytes(message[attr][0])
