"""An enumeration context ends with its last batch, and a full registry keeps the live ones.

A server process holds at most `EnumerationRegistry.MAX_CONTEXTS` contexts.
Pull used to send `wsen:EndOfSequence` and keep the context, and only Release
dropped one. A client that looks up each piped object with its own base-scope
Enumerate, read to the end and never released (WS-Enumeration 3.2 asks it not
to), therefore filled the registry of the process that also served the outer
search; past 256 lookups the outer context, the oldest, was evicted and its next
Pull failed with `Invalid or expired enumeration context`. That is
`Get-ADUser -Filter * | Set-ADUser ...` stopping at about the 257th user.

The handlers run over stubs where the directory bindings are absent, and the
directory itself is a stand-in, so the suite needs neither Samba nor a domain.
"""
from __future__ import annotations

import importlib
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from types import ModuleType
from typing import Any, Dict, Iterator, List, Optional

import pytest

from classes.enumeration.context_eviction import contexts_to_evict
from classes.enumeration.enumeration_registry import EnumerationRegistry
from classes.parsing.context import RequestContext
from tests.unit.binding_stubs import imported_over_stubs

WSEN = "http://schemas.xmlsoap.org/ws/2004/09/enumeration"
SOAP = "http://www.w3.org/2003/05/soap-envelope"
WSA = "http://www.w3.org/2005/08/addressing"
AD = "http://schemas.microsoft.com/2008/1/ActiveDirectory"
DOMAIN = "DC=samba,DC=local"
# Enough users that the outer search still has batches to read once its
# process has served more lookups than it holds contexts.
USERS = 2 * EnumerationRegistry.MAX_CONTEXTS
LOOKUPS_BEFORE_THE_FIX_BROKE = EnumerationRegistry.MAX_CONTEXTS + 1


# The handler modules, imported over stubs where the bindings are absent; the
# stubs and everything imported over them leave `sys.modules` afterwards.
@pytest.fixture(scope="module")
def handlers() -> Iterator[Dict[str, ModuleType]]:
    with imported_over_stubs("classes.handlers.base"):
        yield {name: importlib.import_module(f"classes.handlers.{name}")
               for name in ("enumerate", "pull", "release", "renew", "get_status")}


class Entry(dict):  # type: ignore[type-arg]
    """A directory entry with nothing but its DN, which is all Pull renders here."""

    def __init__(self, dn: str) -> None:
        super().__init__()
        self.dn = dn


class Directory:
    """Answers a search of the domain with every user, and any other base with itself."""

    def __init__(self, users: int) -> None:
        self.db = self
        self.users = [Entry(user_dn(index)) for index in range(users)]

    def search(self, base: str, **_: Any) -> List[Entry]:
        return list(self.users) if base == DOMAIN else [Entry(base)]


class Client:
    """Sends Enumerate, Pull and Release to the handlers, the way a pipeline does."""

    def __init__(self, handlers: Dict[str, ModuleType], logger: logging.Logger,
                 directory: Directory) -> None:
        self.enumerate = handlers["enumerate"].EnumerateHandler(logger)
        self.enumerate.db = directory
        self.pull_handler = handlers["pull"].PullHandler(logger)
        self.release_handler = handlers["release"].ReleaseHandler(logger)
        self.sent = 0

    def request(self, **values: Any) -> RequestContext:
        self.sent += 1
        return RequestContext(action="test", message_id=f"urn:uuid:{self.sent}", **values)

    def start(self, base_dn: str, scope: str) -> str:
        xml = self.enumerate.handle(self.request(base_dn=base_dn, ldap_scope=scope))
        found = ET.fromstring(xml).find(f".//{{{WSEN}}}EnumerationContext")
        assert found is not None and found.text
        return found.text

    def pull(self, ctx_id: str, max_elements: int = 100) -> ET.Element:
        xml = self.pull_handler.handle(
            self.request(enumeration_context=ctx_id, max_elements=max_elements))
        return ET.fromstring(xml)

    def release(self, ctx_id: str) -> ET.Element:
        return ET.fromstring(
            self.release_handler.handle(self.request(enumeration_context=ctx_id)))


# The DN of the n-th user the stand-in directory holds.
def user_dn(index: int) -> str:
    return f"CN=user{index:04d},CN=Users,{DOMAIN}"


# The DNs a PullResponse carries, in order.
def pulled_dns(response: ET.Element) -> List[str]:
    return [value.text or "" for value in
            response.iterfind(f".//{{{WSEN}}}Items/*/{{{AD}}}distinguishedName/{{{AD}}}value")]


# True when a PullResponse says the sequence is over.
def ended(response: ET.Element) -> bool:
    return response.find(f".//{{{WSEN}}}EndOfSequence") is not None


# The reason text of a SOAP fault, None when the response is not one.
def fault_reason(response: ET.Element) -> Optional[str]:
    text = response.find(f".//{{{SOAP}}}Fault/{{{SOAP}}}Reason/{{{SOAP}}}Text")
    return None if text is None else text.text


# Checks that a response is the invalid-context fault of [MS-WSDS] 3.1.4.2.1.2
# (sender code, wsen:InvalidEnumerationContext subcode, WS-Enumeration fault
# action) and returns its reason. The subcode is a QName, so its prefix has to
# be declared: ElementTree drops declarations, hence the look at the raw text.
def invalid_context_reason(raw: str) -> Optional[str]:
    root = ET.fromstring(raw)
    fault = root.find(f"./{{{SOAP}}}Body/{{{SOAP}}}Fault")
    assert fault is not None, raw
    assert root.findtext(f"./{{{SOAP}}}Header/{{{WSA}}}Action") == f"{WSEN}/fault"
    assert fault.findtext(f"./{{{SOAP}}}Code/{{{SOAP}}}Value") == "s:Sender"
    subcode = fault.findtext(f"./{{{SOAP}}}Code/{{{SOAP}}}Subcode/{{{SOAP}}}Value")
    assert subcode == "wsen:InvalidEnumerationContext"
    assert f'xmlns:wsen="{WSEN}"' in raw
    return fault_reason(root)


# A registry of its own for each test, standing in for the per-process one.
@pytest.fixture
def registry(handlers: Dict[str, ModuleType], logger: logging.Logger,
             monkeypatch: pytest.MonkeyPatch) -> EnumerationRegistry:
    fresh = EnumerationRegistry(logger)
    monkeypatch.setattr(importlib.import_module("src.enumeration.enumeration"),
                        "_INSTANCE", fresh)
    return fresh


# A client talking to a directory of USERS users through the handlers.
@pytest.fixture
def client(handlers: Dict[str, ModuleType], logger: logging.Logger,
           registry: EnumerationRegistry) -> Client:
    return Client(handlers, logger, Directory(USERS))


# A context created in the registry directly, for the eviction tests.
def stored(registry: EnumerationRegistry) -> str:
    return registry.create_context(DOMAIN, "(objectClass=*)")


def test_a_pipeline_outlives_more_lookups_than_one_process_holds_contexts(
        client: Client, registry: EnumerationRegistry) -> None:
    outer = client.start(DOMAIN, "Subtree")
    seen: List[str] = []
    lookups = 0
    while True:
        response = client.pull(outer)
        assert fault_reason(response) is None, f"outer search lost after {lookups} lookups"
        for dn in pulled_dns(response):
            seen.append(dn)
            lookup = client.pull(client.start(dn, "Base"))
            assert pulled_dns(lookup) == [dn] and ended(lookup)
            lookups += 1
        if ended(response):
            break
    assert lookups >= LOOKUPS_BEFORE_THE_FIX_BROKE
    assert seen == [user_dn(index) for index in range(USERS)]
    assert registry.get_context(outer) is None


def test_the_batch_that_ends_the_sequence_releases_its_context(
        client: Client, registry: EnumerationRegistry) -> None:
    ctx_id = client.start(DOMAIN, "Subtree")
    first = client.pull(ctx_id, max_elements=USERS - 1)
    assert not ended(first) and registry.get_context(ctx_id) is not None
    last = client.pull(ctx_id, max_elements=USERS - 1)
    assert pulled_dns(last) == [user_dn(USERS - 1)] and ended(last)
    assert registry.get_context(ctx_id) is None


def test_a_search_that_finds_nothing_ends_on_its_first_pull(
        client: Client, registry: EnumerationRegistry) -> None:
    client.enumerate.db = Directory(0)
    ctx_id = client.start(DOMAIN, "Subtree")
    response = client.pull(ctx_id)
    assert pulled_dns(response) == [] and ended(response)
    assert registry.get_context(ctx_id) is None


# WS-Enumeration 3.2: once EndOfSequence is returned, a Pull on the context
# SHOULD fault with InvalidEnumerationContext and MUST NOT get a PullResponse.
def test_a_pull_after_the_end_of_sequence_is_refused(client: Client) -> None:
    ctx_id = client.start(user_dn(0), "Base")
    assert ended(client.pull(ctx_id))
    raw = client.pull_handler.handle(client.request(enumeration_context=ctx_id))
    response = ET.fromstring(raw)
    assert response.find(f".//{{{WSEN}}}PullResponse") is None
    assert invalid_context_reason(raw) == f"Invalid or expired enumeration context: {ctx_id}"
    assert response.findtext(f".//{{{WSA}}}RelatesTo") == f"urn:uuid:{client.sent}"


# [MS-WSDS] gives Pull, Renew and GetStatus the same fault for a context the
# server does not hold (3.1.4.2.1.2, 3.1.4.3.1.1, 3.1.4.4.1.1); Release uses it
# only for a request that names no context at all.
@pytest.mark.parametrize("module, handler, ctx_id, named", [
    ("pull", "PullHandler", "gone", "gone"),
    ("renew", "RenewHandler", "gone", "gone"),
    ("get_status", "GetStatusHandler", "gone", "gone"),
    ("release", "ReleaseHandler", None, "(missing)"),
])
def test_an_unusable_context_gets_the_wsds_invalid_context_fault(
        handlers: Dict[str, ModuleType], logger: logging.Logger,
        registry: EnumerationRegistry, module: str, handler: str,
        ctx_id: Optional[str], named: str) -> None:
    answering = getattr(handlers[module], handler)(logger)
    raw = answering.handle(RequestContext(action="test", message_id="urn:uuid:unusable",
                                          enumeration_context=ctx_id))
    assert invalid_context_reason(raw) == f"Invalid or expired enumeration context: {named}"
    assert ET.fromstring(raw).findtext(f".//{{{WSA}}}RelatesTo") == "urn:uuid:unusable"


# WS-Enumeration 3.2 leaves a Release on an ended context to the server, which
# MAY ignore it, and [MS-WSDS] 3.1.4.5 defines no fault for it: a client that
# releases anyway still gets its ReleaseResponse.
def test_a_release_after_the_end_of_sequence_is_still_answered(client: Client) -> None:
    ctx_id = client.start(user_dn(0), "Base")
    assert ended(client.pull(ctx_id))
    response = client.release(ctx_id)
    assert fault_reason(response) is None
    assert response.findtext(f".//{{{WSA}}}Action") == f"{WSEN}/ReleaseResponse"


def test_expired_contexts_make_way_before_any_live_one(
        registry: EnumerationRegistry) -> None:
    contexts = [stored(registry) for _ in range(registry.MAX_CONTEXTS)]
    expired = registry.get_context(contexts[-1])
    assert expired is not None
    expired.expires_at = datetime.utcnow() - timedelta(seconds=1)
    newest = stored(registry)
    assert all(registry.get_context(ctx_id) for ctx_id in contexts[:-1])
    assert registry.get_context(newest) is not None
    assert registry.get_context(contexts[-1]) is None


def test_a_full_registry_evicts_the_live_context_left_alone_the_longest(
        registry: EnumerationRegistry) -> None:
    contexts = [stored(registry) for _ in range(registry.MAX_CONTEXTS)]
    assert registry.get_context(contexts[0]) is not None
    stored(registry)
    assert registry.get_context(contexts[1]) is None
    assert registry.get_context(contexts[0]) is not None
    assert all(registry.get_context(ctx_id) for ctx_id in contexts[2:])


def test_expired_contexts_go_even_below_the_limit(registry: EnumerationRegistry) -> None:
    old, kept = stored(registry), stored(registry)
    context = registry.get_context(old)
    assert context is not None
    context.expires_at = datetime.utcnow() - timedelta(seconds=1)
    stored(registry)
    assert old not in registry._cache
    assert registry.get_context(kept) is not None
    assert contexts_to_evict({old: context}, registry.MAX_CONTEXTS) == [old]
