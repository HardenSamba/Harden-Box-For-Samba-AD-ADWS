#!/usr/bin/env python3
"""The WCF encoder carries every text unchanged ([MC-NBFX] 2.2.3).

A typed text record stands for fixed characters: TrueText for "true",
Int16Text for the canonical decimal, UuidText for lowercase hex. The encoder
used to pick a record from what a text looked like, so "TRUE" came back
"true", "01234" came back "1234", and "INFOS" failed the whole response. Each
case here goes through the encoder and back through the project's own record
parser, which is what a client sees.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from io import BytesIO, StringIO
from typing import Any

import pytest
from src.nbfx.datetime_text import datetime_text
from src.nbfx.typed_text import text_record
from src.wcf.records import Record, dump_records, print_records
from src.wcf.records.text import (
    Bytes8TextRecord,
    DatetimeTextRecord,
    DictionaryTextRecord,
    DoubleTextRecord,
    FalseTextRecord,
    Int8TextRecord,
    Int16TextRecord,
    Int64TextRecord,
    OneTextRecord,
    TrueTextRecord,
    UInt64TextRecord,
    UnicodeChars8TextRecord,
    UniqueIdTextRecord,
    UuidTextRecord,
    ZeroTextRecord,
)
from src.wcf.xml2records import XMLParser

SIMPLE = '<Envelope xmlns="urn:test"><Body><Value a="{0}">{0}</Value></Body></Envelope>'


def escaped(value: str) -> str:
    """The value as XML text, attribute-safe."""
    return (value.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def decoded(document: str) -> ET.Element:
    """Encodes a document to records and bytes, then parses it back."""
    encoded = dump_records(XMLParser.parse(document))
    out = StringIO()
    print_records(Record.parse(BytesIO(encoded)), fp=out)
    value = ET.fromstring(out.getvalue()).find(".//{urn:test}Value")
    assert value is not None
    return value


def round_trip(value: str) -> tuple[str, str]:
    """What the element text and the attribute value come back as."""
    element = decoded(SIMPLE.format(escaped(value)))
    return element.text or "", element.get("a") or ""


# The values observed altered against samba-adws 1.0.5, on a user's description.
OBSERVED = [
    "TRUE", "False", "01234", "1.50",
    "21E83F9B-FB59-4B37-B2AE-3D349AE48417", "ab==", "INFOS",
]

# Texts that look like a typed value but are not its canonical characters.
LOOKALIKES = [
    "True", "FALSE", "tRUE", "+5", "007", "-0", "00", "1.0", "1.5", "1E+20", "INF",
    "-INF", "NaN", "NAN", "-9223372036854775809", "18446744073709551616x",
    "urn:uuid:21E83F9B-FB59-4B37-B2AE-3D349AE48417",
    "{21e83f9b-fb59-4b37-b2ae-3d349ae48417}",
    "21e83f9bfb594b37b2ae3d349ae48417",
    "aQ", "aQ=", "ab=c",
    "2026-12-06T11:00:00.000Z", "2026-12-06T00:00:00Z", "2026-12-06T00:00:00",
    "2026-12-06T10:00:00+01:00", "2026-12-06T10:00:00.12345678Z",
    "2026-13-45T00:00:00Z", "0000-01-01", "2026-12-06Zabc", "2026-12-06T10:00Z",
    "B:Envelope", "b:", "bb:Envelope", " leading", "trailing ", " both ",
]

# Protocol values that must keep their compact typed record.
TYPED = [
    ("0", ZeroTextRecord), ("1", OneTextRecord),
    ("true", TrueTextRecord), ("false", FalseTextRecord),
    ("-128", Int8TextRecord), ("512", Int16TextRecord),
    ("9223372036854775807", Int64TextRecord),
    ("9223372036854775808", UInt64TextRecord),
    ("18446744073709551615", UInt64TextRecord),
    ("urn:uuid:21e83f9b-fb59-4b37-b2ae-3d349ae48417", UniqueIdTextRecord),
    ("21e83f9b-fb59-4b37-b2ae-3d349ae48417", UuidTextRecord),
    ("AQID", Bytes8TextRecord), ("/w==", Bytes8TextRecord),
    ("2026-12-06T11:00:00.123456Z", DatetimeTextRecord),
    ("2026-12-06T11:00:00Z", DatetimeTextRecord),
    ("2026-12-06", DatetimeTextRecord),
    ("Envelope", DictionaryTextRecord),
]


@pytest.mark.parametrize("value", OBSERVED)
def test_the_values_seen_altered_come_back_unchanged(value: str) -> None:
    """Element text and attribute value alike."""
    assert round_trip(value) == (value, value)


@pytest.mark.parametrize("value", LOOKALIKES)
def test_a_text_that_only_looks_typed_comes_back_unchanged(value: str) -> None:
    assert round_trip(value) == (value, value)


@pytest.mark.parametrize("value, altering_class", [
    ("TRUE", TrueTextRecord), ("False", FalseTextRecord), ("01234", Int16TextRecord),
    ("1.50", DoubleTextRecord), ("21E83F9B-FB59-4B37-B2AE-3D349AE48417", UuidTextRecord),
    ("ab==", Bytes8TextRecord), ("INFOS", DoubleTextRecord),
])
def test_the_record_that_altered_each_value_is_no_longer_chosen(
        value: str, altering_class: Any) -> None:
    assert not isinstance(text_record(value), altering_class)


@pytest.mark.parametrize("value", ["/w==\n", "line\nbreak", "tab\there", "\n lead"])
def test_whitespace_inside_a_value_comes_back(value: str) -> None:
    """Element text only: XML normalizes whitespace in attribute values."""
    assert round_trip(value)[0] == value


@pytest.mark.parametrize("value, record_class", TYPED)
def test_a_protocol_value_keeps_its_typed_record(value: str, record_class: Any) -> None:
    assert type(text_record(value)) is record_class


@pytest.mark.parametrize("value, _record_class", TYPED)
def test_a_protocol_value_comes_back_unchanged(value: str, _record_class: Any) -> None:
    assert round_trip(value) == (value, value)


def test_a_message_id_and_its_relates_to_survive_a_whole_envelope() -> None:
    """The urn:uuid travels as a UniqueId record and reads back identical."""
    message_id = "urn:uuid:0f8fad5b-d9cb-469f-a165-70867728950e"
    document = (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://www.w3.org/2005/08/addressing"><s:Header>'
        f'<a:RelatesTo>{message_id}</a:RelatesTo></s:Header>'
        '<s:Body><Value xmlns="urn:test">x</Value></s:Body></s:Envelope>')
    encoded = dump_records(XMLParser.parse(document))
    assert bytes(UniqueIdTextRecord(message_id).to_bytes())[1:] in encoded
    out = StringIO()
    print_records(Record.parse(BytesIO(encoded)), fp=out)
    relates = ET.fromstring(out.getvalue()).find(
        ".//{http://www.w3.org/2005/08/addressing}RelatesTo")
    assert relates is not None and relates.text == message_id


@pytest.mark.parametrize("value", [
    "INFOS", "INFINITY", "NaNa", "-INFO", "2026-12-06Zabc", "2026-02-30T00:00:00Z",
    "9999-12-31T23:59:59.9999999Z", "B:Envelope", "\x00\x01", "é" * 300, "x" * 70000,
    "=", "==", "====", "urn:uuid:", "-", "-" * 5, "0" * 400,
])
def test_no_text_makes_the_encoder_raise(value: str) -> None:
    """The fault 'could not convert string to float' came from here."""
    record = text_record(value)
    assert bytes(record.to_bytes())


def test_a_lone_surrogate_is_encoded() -> None:
    """A .NET string may hold one; the UTF-16 record carries it as it is."""
    assert bytes(text_record("a\ud800b").to_bytes()) == b"\xb6\x06a\x00\x00\xd8b\x00"


def test_whitespace_between_elements_is_still_not_content() -> None:
    """Only whitespace standing alone is dropped; it never was a value."""
    spaced = dump_records(XMLParser.parse('<a xmlns="urn:test"> <b/>\n </a>'))
    tight = dump_records(XMLParser.parse('<a xmlns="urn:test"><b/></a>'))
    assert spaced == tight


@pytest.mark.parametrize("ticks, tz, text", [
    (0, 0, "0001-01-01"),
    (621355968000000000, 0, "1970-01-01"),
    (621355968000000000, 1, "1970-01-01Z"),
    (639216936000000000, 1, "2026-08-07T10:00:00Z"),
    (639216936005000000, 1, "2026-08-07T10:00:00.5Z"),
    (639216936000000001, 0, "2026-08-07T10:00:00.0000001"),
    (3155378975999999999, 0, "9999-12-31T23:59:59.9999999"),
])
def test_a_datetime_record_stands_for_the_characters_the_spec_gives(
        ticks: int, tz: int, text: str) -> None:
    """[MC-NBFX] 2.2.3.12: bare date at midnight, no trailing zero, Z for UTC."""
    assert datetime_text(ticks, tz) == text
    assert str(DatetimeTextRecord(ticks, tz)) == text


def test_a_local_datetime_record_carries_an_offset() -> None:
    """TZ 2 stands for the decoder's offset, so the encoder never writes it."""
    text = str(DatetimeTextRecord(639216936000000000, 2))
    assert text[:19] == "2026-08-07T10:00:00"
    assert text[19] in "+-" and text[22] == ":" and len(text) == 25


@pytest.mark.parametrize("record, text", [
    (Bytes8TextRecord(bytes([1, 2, 3])), "AQID"),
    (Bytes8TextRecord(bytes([0xFF])), "/w=="),
    (Int8TextRecord(-128), "-128"),
    (UInt64TextRecord(0xFFFFFFFFFFFFFFFF), "18446744073709551615"),
    (UniqueIdTextRecord("urn:uuid:33221100-5544-7766-8899-AABBCCDDEEFF"),
     "urn:uuid:33221100-5544-7766-8899-aabbccddeeff"),
    (UuidTextRecord("33221100-5544-7766-8899-AABBCCDDEEFF"),
     "33221100-5544-7766-8899-aabbccddeeff"),
])
def test_the_records_decode_to_the_spec_examples(record: Any, text: str) -> None:
    """The comparison the encoder relies on is only as good as these."""
    assert str(record) == text
