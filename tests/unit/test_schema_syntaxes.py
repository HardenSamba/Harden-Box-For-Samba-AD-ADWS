#!/usr/bin/env python3
"""Each attribute's LdapSyntax comes from the schema, not from a list of names.

[MS-ADDM] 2.3.4 names the syntax of an attribute after its schema
definition, which [MS-ADTS] 3.1.1.2.2.2 identifies by attributeSyntax,
oMSyntax and, for four syntaxes, oMObjectClass. A fixed list left every
Boolean it did not name (isCriticalSystemObject, ...) a UnicodeString.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from io import BytesIO, StringIO
from types import ModuleType
from typing import Any, Dict, Iterator, List

import pytest
from classes.serialization.syntaxes import SyntaxRegistry
from classes.serialization.value_codec import ValueCodec
from classes.serialization.xml_renderer import AttributeRenderer
from src.serialization.schema_syntax_table import addm_syntax_name
from src.serialization.syntax_constants import XSD_BASE64, XSD_STRING
from src.wcf.records import Record, dump_records, print_records
from src.wcf.xml2records import XMLParser
from tests.unit.binding_stubs import imported_over_stubs

NAMESPACES = ('xmlns:addata="urn:addata" xmlns:ad="urn:ad" '
              'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"')

DS_DN = bytes.fromhex("2B0C0287731C00854A")
DN_BINARY = bytes.fromhex("2A864886F7140101010B")
DN_STRING = bytes.fromhex("2A864886F7140101010C")
ACCESS_POINT = bytes.fromhex("2B0C0287731C00853E")
OR_NAME = bytes.fromhex("56060102050B1D")
PRESENTATION = bytes.fromhex("2B0C0287731C00855C")
REPLICA = bytes.fromhex("2A864886F71401010106")

# [MS-ADTS] 3.1.1.2.2.2, row by row, with the [MS-ADDM] 2.3.4 LDAPSYN.
ADTS_TABLE = [
    ("2.5.5.8", 1, b"", "Boolean"),
    ("2.5.5.9", 10, b"", "Enumeration"),
    ("2.5.5.9", 2, b"", "Integer"),
    ("2.5.5.16", 65, b"", "LargeInteger"),
    ("2.5.5.14", 127, ACCESS_POINT, "AccessPoint"),
    ("2.5.5.14", 127, DN_STRING, "DNString"),
    ("2.5.5.7", 127, OR_NAME, "ORName"),
    ("2.5.5.7", 127, DN_BINARY, "DNBinary"),
    ("2.5.5.1", 127, DS_DN, "DSDNString"),
    ("2.5.5.13", 127, PRESENTATION, "PresentationAddress"),
    ("2.5.5.10", 127, REPLICA, "ReplicaLink"),
    ("2.5.5.3", 27, b"", "CaseString"),
    ("2.5.5.5", 22, b"", "IA5String"),
    ("2.5.5.15", 66, b"", "NTSecurityDescriptor"),
    ("2.5.5.6", 18, b"", "NumericString"),
    ("2.5.5.2", 6, b"", "ObjectIdentifier"),
    ("2.5.5.10", 4, b"", "OctetString"),
    ("2.5.5.5", 19, b"", "PrintableString"),
    ("2.5.5.17", 4, b"", "SidString"),
    ("2.5.5.4", 20, b"", "TeletexString"),
    ("2.5.5.12", 64, b"", "UnicodeString"),
    ("2.5.5.11", 23, b"", "UTCTimeString"),
    ("2.5.5.11", 24, b"", "GeneralizedTimeString"),
]


def schema_entry(name: str, syntax: str, om_syntax: int,
                 om_class: bytes = b"") -> Dict[str, List[bytes]]:
    """One attributeSchema object as a search returns it."""
    entry = {"lDAPDisplayName": [name.encode()], "attributeSyntax": [syntax.encode()],
             "oMSyntax": [str(om_syntax).encode()]}
    if om_class:
        entry["oMObjectClass"] = [om_class]
    return entry


# A schema with what the tests ask about, as Samba 4.22 defines it.
SCHEMA = [
    schema_entry("isCriticalSystemObject", "2.5.5.8", 1),
    schema_entry("msDS-ExpirePasswordsOnSmartCardOnlyAccounts", "2.5.5.8", 1),
    schema_entry("description", "2.5.5.12", 64),
    schema_entry("objectClassCategory", "2.5.5.9", 10),
    schema_entry("wellKnownObjects", "2.5.5.7", 127, DN_BINARY),
    schema_entry("thumbnailPhoto", "2.5.5.10", 4),
    schema_entry("repsFrom", "2.5.5.10", 127, REPLICA),
    schema_entry("objectSid", "2.5.5.10", 4),
    schema_entry("objectClass", "2.5.5.12", 64),
    schema_entry("whenCreated", "2.5.5.11", 24),
    {"lDAPDisplayName": [b"brokenEntry"], "attributeSyntax": [b"2.5.5.12"]},
    schema_entry("unknownSyntax", "2.5.5.99", 64),
]


class FakeSamDB:
    """Answers the schema search and counts it."""

    def __init__(self, entries: List[Dict[str, List[bytes]]]) -> None:
        self.entries = entries
        self.searches = 0

    def get_schema_basedn(self) -> str:
        return "CN=Schema,CN=Configuration,DC=example,DC=net"

    def search(self, **kwargs: Any) -> List[Dict[str, List[bytes]]]:
        self.searches += 1
        assert kwargs["expression"] == "(objectClass=attributeSchema)"
        return self.entries


class FakeDirectory:
    """Stands in for SambaDB: opens its SamDB only when `.db` is read."""

    def __init__(self, samdb: Any) -> None:
        self.samdb = samdb
        self.opened = 0

    @property
    def db(self) -> Any:
        self.opened += 1
        if isinstance(self.samdb, Exception):
            raise self.samdb
        return self.samdb


@pytest.fixture(scope="module")
def schema_syntaxes_module() -> Iterator[ModuleType]:
    with imported_over_stubs("classes.serialization.schema_syntaxes") as module:
        yield module


@pytest.fixture
def logger() -> logging.Logger:
    log = logging.getLogger("tests.schema_syntaxes")
    log.addHandler(logging.NullHandler())
    return log


def registry(module: ModuleType, logger: logging.Logger,
             directory: FakeDirectory) -> SyntaxRegistry:
    return SyntaxRegistry(module.SchemaSyntaxes(logger), directory)


@pytest.mark.parametrize("attribute_syntax, om_syntax, om_class, name", ADTS_TABLE)
def test_every_syntax_of_the_adts_table_gets_its_addm_name(
        attribute_syntax: str, om_syntax: int, om_class: bytes, name: str) -> None:
    assert addm_syntax_name(attribute_syntax, om_syntax, om_class) == name


@pytest.mark.parametrize("attribute_syntax, om_syntax, om_class", [
    ("2.5.5.7", 127, b""), ("2.5.5.14", 127, DN_BINARY), ("2.5.5.8", 2, b""),
    ("2.5.5.99", 1, b""), ("2.5.5.14", 64, DN_STRING),
])
def test_a_combination_outside_the_table_has_no_name(
        attribute_syntax: str, om_syntax: int, om_class: bytes) -> None:
    assert addm_syntax_name(attribute_syntax, om_syntax, om_class) is None


@pytest.mark.parametrize("attribute", [
    "isCriticalSystemObject", "msDS-ExpirePasswordsOnSmartCardOnlyAccounts",
    "iscriticalsystemobject",
])
def test_a_boolean_the_lists_never_named_is_a_boolean(
        schema_syntaxes_module: ModuleType, logger: logging.Logger, attribute: str) -> None:
    syntaxes = registry(schema_syntaxes_module, logger, FakeDirectory(FakeSamDB(SCHEMA)))
    assert syntaxes.ldap_syntax_name_for(attribute) == "Boolean"


@pytest.mark.parametrize("attribute, name", [
    ("objectClassCategory", "Enumeration"), ("wellKnownObjects", "DNBinary"),
    ("repsFrom", "ReplicaLink"), ("whenCreated", "GeneralizedTimeString"),
    ("description", "UnicodeString"),
])
def test_the_schema_names_every_other_syntax(
        schema_syntaxes_module: ModuleType, logger: logging.Logger,
        attribute: str, name: str) -> None:
    syntaxes = registry(schema_syntaxes_module, logger, FakeDirectory(FakeSamDB(SCHEMA)))
    assert syntaxes.ldap_syntax_name_for(attribute) == name


@pytest.mark.parametrize("attribute, name", [
    ("objectSid", "SidString"), ("objectClass", "ObjectIdentifier"),
    ("supportedControl", "ObjectIdentifier"), ("nTSecurityDescriptor", "NTSecurityDescriptor"),
])
def test_the_overrides_win_over_the_schema(
        schema_syntaxes_module: ModuleType, logger: logging.Logger,
        attribute: str, name: str) -> None:
    syntaxes = registry(schema_syntaxes_module, logger, FakeDirectory(FakeSamDB(SCHEMA)))
    assert syntaxes.ldap_syntax_name_for(attribute) == name


@pytest.mark.parametrize("attribute, name", [
    ("supportedLDAPVersion", "Integer"), ("currentTime", "GeneralizedTimeString"),
    ("defaultNamingContext", "DSDNString"), ("brokenEntry", "UnicodeString"),
    ("unknownSyntax", "UnicodeString"), ("notInTheSchemaAtAll", "UnicodeString"),
])
def test_a_name_the_schema_does_not_hold_falls_back_to_the_lists(
        schema_syntaxes_module: ModuleType, logger: logging.Logger,
        attribute: str, name: str) -> None:
    """The rootDSE attributes have no schema definition ([MS-ADDM] 2.3.4)."""
    syntaxes = registry(schema_syntaxes_module, logger, FakeDirectory(FakeSamDB(SCHEMA)))
    assert syntaxes.ldap_syntax_name_for(attribute) == name


def test_nothing_is_opened_until_a_syntax_is_asked_for(
        schema_syntaxes_module: ModuleType, logger: logging.Logger) -> None:
    """CLAUDE.md 5: the SamDB opens lazily, in the process that uses it."""
    directory = FakeDirectory(FakeSamDB(SCHEMA))
    registry(schema_syntaxes_module, logger, directory)
    assert directory.opened == 0


def test_the_schema_is_read_once_for_every_handler_of_the_process(
        schema_syntaxes_module: ModuleType, logger: logging.Logger) -> None:
    """Handlers share one SchemaSyntaxes; the first one to ask reads it."""
    shared = schema_syntaxes_module.SchemaSyntaxes(logger)
    samdb = FakeSamDB(SCHEMA)
    first = SyntaxRegistry(shared, FakeDirectory(samdb))
    second = SyntaxRegistry(shared, FakeDirectory(samdb))
    for attribute in ("isCriticalSystemObject", "description", "objectClassCategory"):
        first.ldap_syntax_name_for(attribute)
        second.ldap_syntax_name_for(attribute)
    assert samdb.searches == 1


def test_an_unreadable_schema_falls_back_and_is_not_retried_at_once(
        schema_syntaxes_module: ModuleType, logger: logging.Logger) -> None:
    directory = FakeDirectory(RuntimeError("no session"))
    syntaxes = registry(schema_syntaxes_module, logger, directory)
    assert syntaxes.ldap_syntax_name_for("isSingleValued") == "Boolean"
    assert syntaxes.ldap_syntax_name_for("isCriticalSystemObject") == "Boolean"
    assert syntaxes.ldap_syntax_name_for("description") == "UnicodeString"
    assert directory.opened == 1


def test_the_schema_is_read_again_once_the_ttl_runs_out(
        schema_syntaxes_module: ModuleType, logger: logging.Logger) -> None:
    samdb = FakeSamDB(SCHEMA)
    shared = schema_syntaxes_module.SchemaSyntaxes(logger, ttl_seconds=-1)
    syntaxes = SyntaxRegistry(shared, FakeDirectory(samdb))
    syntaxes.ldap_syntax_name_for("description")
    syntaxes.ldap_syntax_name_for("description")
    assert samdb.searches == 2


def renderer_for(module: ModuleType, logger: logging.Logger) -> AttributeRenderer:
    syntaxes = registry(module, logger, FakeDirectory(FakeSamDB(SCHEMA)))
    return AttributeRenderer(syntaxes, ValueCodec(syntaxes))


@pytest.mark.parametrize("raw, wire", [
    (b"TRUE", "TRUE"), (b"FALSE", "FALSE"), (b"true", "TRUE"),
])
def test_a_boolean_is_rendered_with_its_syntax_and_upper_case_value(
        schema_syntaxes_module: ModuleType, logger: logging.Logger,
        raw: bytes, wire: str) -> None:
    xml = renderer_for(schema_syntaxes_module, logger).render_attributes(
        {"isCriticalSystemObject": [raw]})
    assert xml == (
        '<addata:isCriticalSystemObject LdapSyntax="Boolean">'
        f'<ad:value xsi:type="{XSD_STRING}">{wire}</ad:value>'
        "</addata:isCriticalSystemObject>")


def test_a_boolean_reaches_the_client_as_written_through_the_wcf_encoder(
        schema_syntaxes_module: ModuleType, logger: logging.Logger) -> None:
    """Both defects at once: the syntax said UnicodeString, the encoder said true."""
    rendered = renderer_for(schema_syntaxes_module, logger).render_attributes(
        {"isCriticalSystemObject": [b"TRUE"]})
    encoded = dump_records(XMLParser.parse(f"<addata:top {NAMESPACES}>{rendered}</addata:top>"))
    out = StringIO()
    print_records(Record.parse(BytesIO(encoded)), fp=out)
    attribute = ET.fromstring(out.getvalue()).find("{urn:addata}isCriticalSystemObject")
    assert attribute is not None and attribute.get("LdapSyntax") == "Boolean"
    assert [value.text for value in attribute] == ["TRUE"]


@pytest.mark.parametrize("attribute, raw, xsi", [
    ("thumbnailPhoto", b"\x89PNG", XSD_BASE64), ("repsFrom", b"\x01\x00", XSD_BASE64),
    ("objectSid", b"\x01\x05", XSD_BASE64), ("objectClassCategory", b"1", XSD_STRING),
    ("wellKnownObjects", b"B:32:AA:CN=Users,DC=x", XSD_STRING),
])
def test_the_xsi_type_follows_the_addm_syntax(
        schema_syntaxes_module: ModuleType, logger: logging.Logger,
        attribute: str, raw: bytes, xsi: str) -> None:
    syntaxes = registry(schema_syntaxes_module, logger, FakeDirectory(FakeSamDB(SCHEMA)))
    assert ValueCodec(syntaxes).encode_to_xsd(attribute, raw)[0] == xsi


def test_without_a_schema_the_registry_keeps_the_lists(logger: logging.Logger) -> None:
    """What test_value_codec and every caller without a directory still get."""
    syntaxes = SyntaxRegistry()
    assert syntaxes.ldap_syntax_name_for("isSingleValued") == "Boolean"
    assert syntaxes.ldap_syntax_name_for("objectSid") == "SidString"
    assert syntaxes.ldap_syntax_name_for("msDS-KeyVersionNumber") == "Integer"
    assert syntaxes.ldap_syntax_name_for("description") == "UnicodeString"
