"""The typed text records a text could be written as, before checking they keep it."""
import base64
import binascii
import re
from typing import Any, Dict, Optional, Pattern, Tuple

from src.wcf.dictionary import inverted_dict
from src.wcf.records.text import (
    Bytes8TextRecord,
    Bytes16TextRecord,
    Bytes32TextRecord,
    DictionaryTextRecord,
    FalseTextRecord,
    Int8TextRecord,
    Int16TextRecord,
    Int32TextRecord,
    Int64TextRecord,
    OneTextRecord,
    QNameDictionaryTextRecord,
    TrueTextRecord,
    UInt64TextRecord,
    UniqueIdTextRecord,
    UuidTextRecord,
    ZeroTextRecord,
)

INTEGER_PATTERN: Pattern[str] = re.compile(r"-?[0-9]+")
BASE64_PATTERN: Pattern[str] = re.compile(
    r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")
UUID_PATTERN: Pattern[str] = re.compile(
    r"(urn:uuid:)?[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
QNAME_PATTERN: Pattern[str] = re.compile(r"([a-z]):(.+)", re.DOTALL)

# The records with no payload, by the exact characters each stands for.
CONSTANT_RECORDS: Dict[str, Any] = {
    "0": ZeroTextRecord, "1": OneTextRecord,
    "false": FalseTextRecord, "true": TrueTextRecord,
}

# Each integer record with the half-open range of values it can hold.
INTEGER_RECORDS: Tuple[Tuple[Any, int, int], ...] = (
    (Int8TextRecord, -2**7, 2**7), (Int16TextRecord, -2**15, 2**15),
    (Int32TextRecord, -2**31, 2**31), (Int64TextRecord, -2**63, 2**63),
    (UInt64TextRecord, 2**63, 2**64),
)

# Each bytes record with the length past which it can no longer hold the data.
BYTES_RECORDS: Tuple[Tuple[Any, int], ...] = (
    (Bytes8TextRecord, 2**8), (Bytes16TextRecord, 2**16), (Bytes32TextRecord, 2**32),
)


# The payload-free record for "0", "1", "false" or "true", spelled exactly so.
def constant_record(text: str) -> Any:
    record_class: Any = CONSTANT_RECORDS.get(text)
    return record_class() if record_class is not None else None


# The smallest integer record that holds the number the text spells, if any.
def integer_record(text: str) -> Any:
    if INTEGER_PATTERN.fullmatch(text) is None:
        return None
    value = int(text)
    for record_class, lowest, beyond in INTEGER_RECORDS:
        if lowest <= value < beyond:
            return record_class(value)
    return None


# The UniqueId record for an urn:uuid text, the Uuid record for a bare GUID.
def uuid_record(text: str) -> Any:
    match = UUID_PATTERN.fullmatch(text)
    if match is None:
        return None
    return UniqueIdTextRecord(text) if match.group(1) else UuidTextRecord(text)


# The smallest bytes record for a text that is padded base64.
def bytes_record(text: str) -> Any:
    if BASE64_PATTERN.fullmatch(text) is None:
        return None
    try:
        data = base64.b64decode(text, validate=True)
    except binascii.Error:
        return None
    for record_class, beyond in BYTES_RECORDS:
        if len(data) < beyond:
            return record_class(data)
    return None


# The static-dictionary record for a dictionary string, or for a QName whose
# prefix is one lowercase letter and whose local name is in the dictionary.
def dictionary_record(text: str) -> Any:
    if text in inverted_dict:
        return DictionaryTextRecord(inverted_dict[text])
    match = QNAME_PATTERN.fullmatch(text)
    if match is None or match.group(2) not in inverted_dict:
        return None
    return QNameDictionaryTextRecord(match.group(1), inverted_dict[match.group(2)])
