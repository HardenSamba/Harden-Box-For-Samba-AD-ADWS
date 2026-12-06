"""[MS-ADTS] 3.1.1.2.2.2: the schema's own description of a syntax, to its [MS-ADDM] name."""
from typing import Dict, Optional, Tuple

from src.serialization.syntax_constants import (
    SYNTAX_NAME_ACCESS_POINT,
    SYNTAX_NAME_BOOLEAN,
    SYNTAX_NAME_CASE,
    SYNTAX_NAME_DN,
    SYNTAX_NAME_DN_BINARY,
    SYNTAX_NAME_DN_STRING,
    SYNTAX_NAME_ENUMERATION,
    SYNTAX_NAME_IA5,
    SYNTAX_NAME_INTEGER,
    SYNTAX_NAME_LARGE_INTEGER,
    SYNTAX_NAME_NTSD,
    SYNTAX_NAME_NUMERIC,
    SYNTAX_NAME_OCTET,
    SYNTAX_NAME_OID,
    SYNTAX_NAME_OR_NAME,
    SYNTAX_NAME_PRESENTATION_ADDRESS,
    SYNTAX_NAME_PRINTABLE,
    SYNTAX_NAME_REPLICA_LINK,
    SYNTAX_NAME_SID,
    SYNTAX_NAME_TELETEX,
    SYNTAX_NAME_TIME,
    SYNTAX_NAME_UNICODE,
    SYNTAX_NAME_UTC_TIME,
)

# (attributeSyntax, oMSyntax) for every syntax the pair alone identifies.
SYNTAX_BY_PAIR: Dict[Tuple[str, int], str] = {
    ("2.5.5.8", 1): SYNTAX_NAME_BOOLEAN,
    ("2.5.5.9", 10): SYNTAX_NAME_ENUMERATION,
    ("2.5.5.9", 2): SYNTAX_NAME_INTEGER,
    ("2.5.5.16", 65): SYNTAX_NAME_LARGE_INTEGER,
    ("2.5.5.1", 127): SYNTAX_NAME_DN,
    ("2.5.5.13", 127): SYNTAX_NAME_PRESENTATION_ADDRESS,
    ("2.5.5.10", 127): SYNTAX_NAME_REPLICA_LINK,
    ("2.5.5.3", 27): SYNTAX_NAME_CASE,
    ("2.5.5.5", 22): SYNTAX_NAME_IA5,
    ("2.5.5.15", 66): SYNTAX_NAME_NTSD,
    ("2.5.5.6", 18): SYNTAX_NAME_NUMERIC,
    ("2.5.5.2", 6): SYNTAX_NAME_OID,
    ("2.5.5.10", 4): SYNTAX_NAME_OCTET,
    ("2.5.5.5", 19): SYNTAX_NAME_PRINTABLE,
    ("2.5.5.17", 4): SYNTAX_NAME_SID,
    ("2.5.5.4", 20): SYNTAX_NAME_TELETEX,
    ("2.5.5.12", 64): SYNTAX_NAME_UNICODE,
    ("2.5.5.11", 23): SYNTAX_NAME_UTC_TIME,
    ("2.5.5.11", 24): SYNTAX_NAME_TIME,
}

# (attributeSyntax, BER-encoded oMObjectClass) for the two attributeSyntax
# values that oMObjectClass splits, oMSyntax being 127 for all four.
SYNTAX_BY_OBJECT_CLASS: Dict[Tuple[str, bytes], str] = {
    ("2.5.5.14", bytes.fromhex("2B0C0287731C00853E")): SYNTAX_NAME_ACCESS_POINT,
    ("2.5.5.14", bytes.fromhex("2A864886F7140101010C")): SYNTAX_NAME_DN_STRING,
    ("2.5.5.7", bytes.fromhex("56060102050B1D")): SYNTAX_NAME_OR_NAME,
    ("2.5.5.7", bytes.fromhex("2A864886F7140101010B")): SYNTAX_NAME_DN_BINARY,
}


# The [MS-ADDM] syntax name of an attributeSchema object, or None when its
# attributeSyntax, oMSyntax and oMObjectClass name no syntax of the table.
def addm_syntax_name(attribute_syntax: str, om_syntax: int,
                     om_object_class: bytes = b"") -> Optional[str]:
    by_class = SYNTAX_BY_OBJECT_CLASS.get((attribute_syntax, om_object_class))
    if by_class is not None and om_syntax == 127:
        return by_class
    return SYNTAX_BY_PAIR.get((attribute_syntax, om_syntax))
