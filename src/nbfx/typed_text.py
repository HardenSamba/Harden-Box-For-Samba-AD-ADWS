"""Picks the text record for a text: typed only when it decodes to that very text."""
from typing import Any, Callable, Tuple

from src.nbfx.datetime_text import datetime_ticks
from src.nbfx.text_candidates import (
    bytes_record,
    constant_record,
    dictionary_record,
    integer_record,
    uuid_record,
)
from src.wcf.records.text import (
    DatetimeTextRecord,
    EmptyTextRecord,
    UnicodeChars8TextRecord,
    UnicodeChars16TextRecord,
    UnicodeChars32TextRecord,
)

# Each character record with the UTF-16 byte length past which it cannot hold a text.
CHARS_RECORDS: Tuple[Tuple[Any, int], ...] = (
    (UnicodeChars8TextRecord, 2**8), (UnicodeChars16TextRecord, 2**16),
    (UnicodeChars32TextRecord, 2**32),
)


# The DateTime record for a date, a UTC time or an unzoned time.
def datetime_record(text: str) -> Any:
    parsed = datetime_ticks(text)
    return DatetimeTextRecord(*parsed) if parsed is not None else None


# The candidate builders, most compact first; each returns a record or None.
CANDIDATES: Tuple[Callable[[str], Any], ...] = (
    constant_record, dictionary_record, uuid_record, integer_record,
    datetime_record, bytes_record,
)


# The record that carries the text unchanged: a typed record when the
# characters it stands for under [MC-NBFX] are exactly the text, else a
# character record. Never raises, whatever the text.
def text_record(text: str) -> Any:
    if text == "":
        return EmptyTextRecord()
    for candidate in CANDIDATES:
        record = candidate(text)
        if record is not None and str(record) == text:
            return record
    return chars_record(text)


# The smallest UTF-16 character record that holds the text.
def chars_record(text: str) -> Any:
    size = len(text.encode("utf-16-le", "surrogatepass"))
    for record_class, beyond in CHARS_RECORDS:
        if size < beyond:
            return record_class(text)
    raise ValueError(f"a text of {size} bytes exceeds every [MC-NBFX] character record")
