# Protocol details

This document describes what actually travels over port `9389/tcp`. Useful for debugging a failed connection, writing a new handler, or making sense of a `tcpdump` trace.

## Protocol stack

```
┌─────────────────────────────────────────────────┐
│  Application: ADWS / WS-* / Active Directory    │  ← MS-ADDM
├─────────────────────────────────────────────────┤
│  SOAP 1.2 + WS-Addressing                       │
├─────────────────────────────────────────────────┤
│  WCF binary XML (dictionary compression)        │  ← MS-NBFX, MS-NBFS
├─────────────────────────────────────────────────┤
│  GSSAPI (Kerberos AES256, msg sealing)          │  ← RFC 4121
├─────────────────────────────────────────────────┤
│  Net.tcp framing (MS-NMF)                       │  ← MS-NMF
├─────────────────────────────────────────────────┤
│  TCP / 9389                                     │
└─────────────────────────────────────────────────┘
```

Reference Microsoft specifications:

- **MS-NMF**: .NET Message Framing Protocol
- **MS-NBFX**: .NET Binary Format: XML Data Structure
- **MS-NBFS**: .NET Binary Format: SOAP Extension
- **MS-ADDM**: Active Directory Web Services: Data Model and Common Elements

## Phase 1: NMF preamble

The client sends a **fixed sequence of records** with no prior negotiation:

| Byte | Record | Content |
|---|---|---|
| `0x00 0x01 0x00 0x01` | `VersionRecord` | major=1, minor=0 |
| `0x02 0x02` | `ModeRecord` | mode=DUPLEX (2) |
| `0x03 …` | `ViaRecord` | Target URL: `net.tcp://samba.local:9389/ActiveDirectoryWebServices/Windows/Resource` |
| `0x04 0x03` | `KnownEncodingRecord` | encoding=BINARY_WITH_DICT (3) |
| `0x09 …` | `UpgradeRequestRecord` | type = `application/negotiate` (triggers GSSAPI) |

The server answers nothing until it has received `UpgradeRequestRecord`: it just accumulates. If the sequence is invalid, it closes the connection without a reply.

In the code: `src/nettcp/nmf.py` (parsing) + `classes/server/protocol.py` (state machine), which hands this phase to `classes/server/preamble_phase.py`.

## Phase 2: GSSAPI negotiation

Once `UpgradeRequestRecord` has been received, the server **compares the upgrade it names** and only then replies with `UpgradeResponseRecord`; both sides then exchange **raw GSSAPI tokens** (each prefixed with a little-endian `int32` length).

### Which upgrade is accepted, and what a refusal looks like

`application/negotiate`, compared exactly: no trimming, no case folding. The .NET client sends the literal lowercase string and compares it ordinally, so an exact match is the behaviour a real client expects and the one that cannot be widened by accident.

[MC-NMF] section 3.1.4.7 settles what a server does with anything else:

> If the upgrade is not supported, a Fault Record MAY be sent, and the session MUST be closed.

So closing is obligatory and the fault is optional. **This server sends the fault, then closes.** The reasoning: without it a misconfigured client sees the connection drop with nothing to go on, and the failure looks identical to a network fault; with it, WCF surfaces the fault string. The string is fixed and reflects nothing the peer sent, so answering an unauthenticated peer gives it no information it did not already have.

The fault name is the one [MC-NMF] section 2.2.3.8 defines for exactly this case — "the requested upgrade is not supported by the remote endpoint":

```
0x08 <varint length> http://schemas.microsoft.com/ws/2006/05/framing/faults/UpgradeInvalid
```

In the code: `classes/server/upgrade_check.py`, called from `handle_security` between the record-code check and the `UpgradeResponseRecord` write, so nothing is granted before the value has been accepted. A refusal writes one WARNING line naming the client and the requested value; the value is truncated and passed through `repr()`, because its length prefix is read before any credential has been presented.

Note the specification is designated **[MC-NMF]**, not [MS-NMF]; both names appear in this repository's documentation and only the first resolves on Microsoft Learn.

```
client ──── token #1 (AP-REQ Kerberos) ──── ► server
client ◄─── token #2 (AP-REP)         ──── server
[possibly several round trips]
client ◄─── PreambleEndRecord (0x0c) ───── server   (= security OK)
```

The server uses `samba.gensec` through the server-side class in
`src/nettcp/stream/gssapi.py`, so the keytab is **automatically** the Samba one
(`/var/lib/samba/private/secrets.tdb`). The Linux client uses the initiator in
the same module and the caller's Kerberos credential cache. Samba imports are
lazy and occur only when the server acceptor is constructed. No separate client
keytab is needed.

From that point on, **every message is sealed**: `gss.wrap(payload)` when sending, `gss.unwrap(...)` when receiving. This is invisible to the layers above.

> **Common error:** `STATUS_NO_SUCH_USER` (NTSTATUS `0xC0000064`) on the server side means that the SPN requested by the client is not in AD. See [06-depannage.md](06-depannage.md).

## Phase 3: application messages

Message format:

```
┌──────────────┬──────────────┬───────────────────────────────┐
│ 0x06 (Sized) │ varint length│  GSSAPI-wrapped( WCF binary ) │
└──────────────┴──────────────┴───────────────────────────────┘
```

The `varint` follows the MS-NMF encoding (continuation bit). Once unsealed, the payload is **WCF binary XML**.

### WCF binary XML (MS-NBFX)

Instead of `<a>b</a>`, there is a sequence of typed **records**. Simplified example:

| Record (byte) | Meaning |
|---|---|
| `0x40 0x01 'a'` | `<a` (element with a short name) |
| `0x06 'b'` | short text "b" |
| `0x01` | `>` then an implicit `</a>` (EndElement) |

Text is carried by **text records** ([MS-NBFX] 2.2.3; Microsoft now publishes the
specification as [MC-NBFX], same section numbers). A typed text record
stands for fixed characters, not for a value: `TrueText` is the characters
`true`, `Int16Text` the canonical decimal of its value, `UuidText` a GUID in
lowercase hex, `DateTimeText` a date written the way 2.2.3.12 prescribes. A
reader rebuilds those characters, and only those. The encoder
(`src/nbfx/typed_text.py`) therefore uses a typed record **only when the
characters it stands for are exactly the text**, and a character record
otherwise, so that no text changes on its way to the client:

| Text | Record | Stays characters |
|---|---|---|
| `0`, `1`, `true`, `false` | `ZeroText`, `OneText`, `TrueText`, `FalseText` | `TRUE`, `False` |
| a canonical integer: `512`, `-1` | `Int8/16/32/64Text`, `UInt64Text` (the smallest that holds it) | `01234`, `+5`, `-0`, out of 64-bit range |
| `urn:uuid:` and a lowercase GUID; a lowercase GUID | `UniqueIdText`; `UuidText` | uppercase, braces |
| padded base64 that re-encodes identically | `Bytes8/16/32Text` | `ab==` (it re-encodes `aQ==`) |
| `yyyy-MM-dd`, or a time with no trailing zero in its fraction, optionally `Z` | `DateTimeText`, TZ 0 or 1 | `…T00:00:00Z` (it stands for the bare date), `….000Z`, any explicit offset (TZ 2 stands for the reader's own offset) |
| a static dictionary string; a lowercase letter, `:` and a dictionary string | `DictionaryText`; `QNameDictionaryText` | an uppercase prefix |
| anything else | `UnicodeChars8/16/32Text` | |

No `FloatText`, `DoubleText` or `DecimalText` is written: 2.2.3.10 asks for
"the least number of digits that exactly reproduces the IEEE representation",
yet its own example renders `2.7182818284590451`, which is not that, so the
characters a reader rebuilds from a double are not settled by the
specification (our reading). A number with a fraction travels as characters.

Whitespace standing alone between elements is not content and is not written.
Every other text, and every attribute value, is written exactly, leading and
trailing spaces included.

In samba-adws 1.0.5 and earlier the encoder chose a record from what a text looked
like, and the values changed on the way to every client, the Windows module
included: `TRUE` arrived `true`, `01234` `1234`, `1.50` `1.5`, an uppercase GUID
in lowercase, `ab==` as `aQ==`, and a text such as `INFOS` failed the whole
response. See [06-depannage.md](06-depannage.md#14-a-value-reads-back-altered).

The **dictionary** shortens things further: the well-known Microsoft strings (`MessageID`, `Action`, `s:Body`, …) are encoded on 1 byte through the static table (`src/wcf/dictionary.py`). The per-session negotiated dynamic dictionary (MS-NBFSE) is not implemented: only the static table is used.

In the code:

- **Encode** (XML → records): `src/wcf/xml2records.py` + `src/wcf/html_parser.py` (SAX parser feeding the records).
- **Decode** (records → XML): `src/wcf/records/` (one module per record category) + `src/wcf/datatypes.py`.
  `DateTimeText` decodes as 2.2.3.12 says (`src/nbfx/datetime_text.py`): `Z` for
  TZ 1, the local offset for TZ 2, a bare date at midnight, no trailing zero in
  the fraction. It used to drop the zone and keep six fraction digits.

## SOAP envelope

Once the XML has been reconstructed, it is standard SOAP 1.2 with WS-Addressing headers:

```xml
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
            xmlns:a="http://www.w3.org/2005/08/addressing">
  <s:Header>
    <a:Action s:mustUnderstand="1">
      http://schemas.xmlsoap.org/ws/2004/09/transfer/Get
    </a:Action>
    <a:MessageID>urn:uuid:ece4c158-…</a:MessageID>
    <a:ReplyTo><a:Address>http://www.w3.org/2005/08/addressing/anonymous</a:Address></a:ReplyTo>
    <a:To s:mustUnderstand="1">net.tcp://samba.local:9389/.../Resource</a:To>
    <wsa:ResourceReference xmlns:wsa="…">
      <wsa:InstanceId>11111111-1111-1111-1111-111111111111</wsa:InstanceId>
      <wsa:ObjectReferenceProperty>CN=Administrator,CN=Users,DC=samba,DC=local</wsa:ObjectReferenceProperty>
    </wsa:ResourceReference>
  </s:Header>
  <s:Body>…</s:Body>
</s:Envelope>
```

`Action` determines the handler (see [04-handlers.md](04-handlers.md)). `MessageID` must be echoed back **verbatim** in the `<a:RelatesTo>` of the response; without it PowerShell ignores the reply.

## Get modes: WS-Transfer vs IMDA

The PowerShell `ActiveDirectory` module uses **two distinct layouts** to retrieve an object, depending on the context (cmdlet, version, requested attributes).

### WS-Transfer (whole object)

```xml
<s:Body>
  <addata:user xmlns:addata="…ActiveDirectory/Data"
               xmlns:ad="…ActiveDirectory">
    <ad:objectReferenceProperty><ad:value xsi:type="xsd:string">f6aac55f-…</ad:value></ad:objectReferenceProperty>
    <addata:cn LdapSyntax="UnicodeString"><ad:value xsi:type="xsd:string">Administrator</ad:value></addata:cn>
    <addata:objectGUID LdapSyntax="OctetString"><ad:value xsi:type="xsd:base64Binary">…</ad:value></addata:objectGUID>
    <addata:objectSid LdapSyntax="SidString"><ad:value xsi:type="xsd:base64Binary">…</ad:value></addata:objectSid>
    …
    <ad:relativeDistinguishedName><ad:value xsi:type="xsd:string">CN=Administrator</ad:value></ad:relativeDistinguishedName>
    <ad:distinguishedName><ad:value xsi:type="xsd:string">CN=…</ad:value></ad:distinguishedName>
  </addata:user>
</s:Body>
```

A single wrapper named after the structural objectClass. `objectReferenceProperty`
(the EPR **GUID**, not the CN) comes first; the synthetic `distinguishedName` /
`relativeDistinguishedName`, in the `ad:` namespace, come last. The value of
`LdapSyntax` is a directory syntax enumeration name defined by the specification.
The items of `Pull` (WS-Enumeration) use exactly this form.

### IMDA: Identity Management Directory Access

Two sub-forms, depending on whether the `<da:BaseObjectSearchRequest>` request lists
any `<da:AttributeType>` (the discriminator defined by [MS-WSTIM]).

**Form a, at least one attribute requested**: one `<da:PartialAttribute>` per
attribute, with `distinguishedName` always emitted (synthetic `ad:`):

```xml
<s:Body>
  <da:BaseObjectSearchResponse xmlns:da="…DirectoryAccess">
    <da:PartialAttribute>
      <addata:cn LdapSyntax="UnicodeString"><ad:value xsi:type="xsd:string">Administrator</ad:value></addata:cn>
    </da:PartialAttribute>
    <da:PartialAttribute>
      <addata:objectSid LdapSyntax="SidString"><ad:value xsi:type="xsd:base64Binary">…</ad:value></addata:objectSid>
    </da:PartialAttribute>
    <da:PartialAttribute>
      <ad:distinguishedName><ad:value xsi:type="xsd:string">CN=…</ad:value></ad:distinguishedName>
    </da:PartialAttribute>
  </da:BaseObjectSearchResponse>
</s:Body>
```

**Form b, no attribute requested**: the whole object (the WS-Transfer form
above) inside **a single** `<da:PartialAttribute>`.

> `distinguishedName` is a **synthetic** attribute: `<ad:distinguishedName>` in the
> `ad:` namespace, **without** `LdapSyntax`, never `<addata:distinguishedName>`.

### Detection

`classes/parsing/context.py`: `is_imda` is true if the request contains
`<da:IdentityManagementOperation>` **or** `<da:BaseObjectSearchRequest>`;
false for a bare `<wxf:Get>` (WS-Transfer). Form a versus form b is then decided
from `context.requested_attributes`.

The handlers that render objects (`get.py`, `pull.py`) delegate to
`object_projector.ObjectProjector` (`whole_object` / `imda_projection`).

> **Typical bug**: sending the WS-Transfer form in response to an IMDA request gives, on the Windows side:
> `Élément de fin '…' attendu, trouvé 'ad:distinguishedName'` (verbatim message from a French-locale client;
> in English: "expected end element '…', found 'ad:distinguishedName'"). See [06-depannage.md](06-depannage.md).

## Paged enumeration (WS-Enumeration)

A cmdlet such as `Get-ADUser -Filter *` does not fit in a single response. The flow is:

```
client → Enumerate {Filter, BaseDN, Scope}            ─► server
server ◄ EnumerateResponse {EnumerationContext=UUID, Expires=...}

client → Pull {EnumerationContext=UUID, MaxElements=N} ─► server
server ◄ PullResponse {Items=[...], EnumerationContext OR EndOfSequence}

[repeat Pull until EndOfSequence]

[only when the client stops before EndOfSequence:]
client → Release {EnumerationContext=UUID}             ─► server
server ◄ ReleaseResponse
```

The enumeration context is stored in `src/enumeration/enumeration.py` (in memory, keyed by UUID). Since the server runs in forking mode, **each process keeps its own cache**: session stickiness on the Windows side means that every Pull for the same Enumerate lands on the same process (the TCP connection is reused). A context therefore lasts at most as long as its connection, which the server closes after 5 minutes without a request (see [Why `ForkingTCPServer`?](01-architecture.md#why-forkingtcpserver)); a Pull that comes later, on a new connection, gets `Invalid or expired enumeration context`.

`Renew` lets the client extend the expiry; `GetStatus` lets it check the state.

### Lifetime of an enumeration context

A context ends in one of four ways:

| Event | What the server does | Code |
|---|---|---|
| The `Pull` that returns the last batch | answers with `wsen:EndOfSequence` and releases the context in the same step | [`pull.py`](../classes/handlers/pull.py) |
| `Release` | drops the context | [`release.py`](../classes/handlers/release.py) |
| Expiry, 3600 s after `Enumerate` or the last `Renew` | drops it at the next `Pull`, `Renew` or `GetStatus` that names it, or at the next `Enumerate` served by that process | [`enumeration_registry.py`](../classes/enumeration/enumeration_registry.py), [`context_eviction.py`](../classes/enumeration/context_eviction.py) |
| End of the connection | the forked process exits with all its contexts | see above |

Only a `Pull` ends a sequence. In the WS-Enumeration version that [MS-WSDS] builds on
(namespace `2004/09`), an `EnumerateResponse` carries `wsen:Expires` and
`wsen:EnumerationContext` and nothing else: no items and no `wsen:EndOfSequence`
(WS-Enumeration § 3.1 and the schema in its Appendix I). A search that finds nothing
still returns a context, and the first `Pull` on it answers
`<wsen:Items/><wsen:EndOfSequence/>`.

What the server answers on a context that ended with `EndOfSequence` follows
WS-Enumeration § 3.2:

- **`Pull`**: once `EndOfSequence` has been returned the context is invalid; a later `Pull`
  SHOULD get a `wsen:InvalidEnumerationContext` fault and MUST NOT get a `PullResponse`. It
  gets the fault an unknown context gets: code `s:Sender`, subcode
  `wsen:InvalidEnumerationContext`, reason `Invalid or expired enumeration context`
  ([MS-WSDS] § 3.1.4.2.1.2).
- **`Release`**: the client SHOULD NOT send one after `EndOfSequence`, and for an invalid
  context the server MAY ignore the request or MAY fault. [MS-WSDS] § 3.1.4.5 defines no
  invalid-context fault for `Release`. samba-adws answers an ordinary `ReleaseResponse`,
  as it does for any context it does not hold (see
  [04-handlers.md](04-handlers.md#an-enumeration-context-a-handler-cannot-use-is-answered-with-a-fault)).

One process holds at most `MAX_CONTEXTS` = 256 contexts. Before it stores a new one, the
registry drops every expired context; at the limit it then evicts the live context that
has gone longest without a `Pull`, `Renew` or `GetStatus`, with a `WARNING` in the log.
The registry is kept in order of use for that. A context that reached `EndOfSequence`
never holds a slot, since the `Pull` that ended it released it. Evicting is allowed:
WS-Enumeration § 3 lets a data source invalidate a context at any time. The Microsoft
service refuses the `Enumerate` instead, with the `ad:EnumerationContextLimitExceeded`
fault ([MS-WSDS] § 3.1.4.1.3.1); its defaults are 5 contexts per session and 100 in total
(`MaxEnumCtxsPerSession`, `MaxEnumCtxsTotal`, [MS-WSDS] product behavior note 11).
samba-adws keeps serving a client that leaves contexts open, at the cost of the one that
client left alone the longest.

Up to samba-adws 1.0.4, `Pull` sent `EndOfSequence` but kept the context, only `Release`
dropped one, and a full registry evicted the context created first, expired or not.
A client that resolves each piped object with its own base-scope `Enumerate`, reads it to
the end and, as WS-Enumeration asks, sends no `Release`, therefore filled the process that
also served the outer search. The SambaAD PowerShell module does that over one pooled
connection per controller. Past 256 lookups the outer context, the oldest, was evicted:
`Get-ADUser -Filter * | Set-ADUser …` over more than 256 users stopped at about the 257th
with `Invalid or expired enumeration context`. This is deduced from the code and
reproduced by
[`test_enumeration_context_lifetime.py`](../tests/unit/test_enumeration_context_lifetime.py),
not against a controller.

## SOAP Faults

Every server-side exception is translated into:

```xml
<s:Envelope …>
  <s:Header>
    <a:Action>http://schemas.xmlsoap.org/ws/2004/08/addressing/fault</a:Action>
    <a:RelatesTo>{message_id_of_the_request}</a:RelatesTo>
  </s:Header>
  <s:Body>
    <s:Fault>
      <s:Code><s:Value>s:Receiver</s:Value></s:Code>
      <s:Reason><s:Text xml:lang="en">message</s:Text></s:Reason>
    </s:Fault>
  </s:Body>
</s:Envelope>
```

**Without the `<a:RelatesTo>`**, PowerShell assumes the message is an unsolicited response and drops it → the cmdlet blocks until the timeout. That is why `_fault()` in `classes/handlers/dispatcher.py` captures `context.message_id` even when the error occurs before the handler is called.

Typed fault codes (`src/faults/fault_codes.py`):

| Code | Meaning |
|---|---|
| `DirectoryError` | Generic LDB error |
| `InsufficientAccessRights` | Missing rights |
| `ConstraintViolation` | Constraint violation (password too short, required attribute missing, …) |
| `ObjectClassViolation` | Invalid object class |
| `EntryAlreadyExists` | DN already in use |
| `NoSuchObject` | Target DN not found |

## Capture tools

To observe a real exchange:

```bash
# On the DC, on the loopback interface:
sudo tcpdump -i any -w /tmp/adws.pcap port 9389
```

The content will be **encrypted** after the GSSAPI negotiation. To see it in the clear, log through `proxy.py`:

```python
# In tools/work/proxy.py (debugging only):
RECORD_LOG = "/tmp/adws-records.log"
```

To decode a binary payload by hand:
```bash
python3 -c "from src.wcf.records import dump_records; \
            data=open('/tmp/payload.bin','rb').read(); \
            print(dump_records(data))"
```
