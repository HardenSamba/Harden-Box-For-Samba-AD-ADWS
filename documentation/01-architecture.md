# Architecture

## Why this project exists

Samba AD provides a domain controller compatible with Active Directory at the **LDAP, Kerberos, SMB and DNS** level, but **does not expose** ADWS (port 9389/tcp). Without ADWS, the Microsoft PowerShell tools fail on the very first cmdlet:

```
Get-ADUser : Unable to find a default server with Active Directory Web Services running
```

This project implements **the same protocol** on the Linux side as `Microsoft.ActiveDirectory.WebServices.exe`, so that the `ActiveDirectory` PowerShell module, ADAC, and any tool built on the `Microsoft.ActiveDirectory.Management` namespace work **without modification**.

## The 10 km view

```
PowerShell / ADAC (Windows)                                Samba DC (Linux)
─────────────────────────────                              ────────────────
Get-ADUser administrator                                   python3 -m src.main
        │                                                          │
        │  net.tcp://samba.local:9389                              │
        │  ┌──────────────────────────────────┐                    │
        └──┤  1. Préambule (NMF)              ├──── src/nettcp/ ────►  │
           │  2. Négociation GSSAPI/Kerberos  │                    │
           │  3. Trame SOAP binaire (WCF)     │                    │
           └──────────────────────────────────┘                    │
                          │                                        │
                          ▼                                        ▼
                   src/wcf/xml2records.py ◄──── XML lisible ──  classes/handlers/
                          │                                   dispatcher
                          ▼                                        │
                  classes/handlers/                               │
                  (Get, Pull, CRUD, …)                             │
                          │                                        │
                          └─────► samba.samdb (python3-samba)──────┘
                                          │
                                          ▼
                                    sam.ldb (Samba)
```

## Server layers

The code is organised **by responsibility**, not by business feature. Each layer only knows the one directly below it.

### 1. `src/nettcp/` — Net.tcp framing

Implements [MS-NMF] (.NET Message Framing Protocol).

| File | Role |
|---|---|
| `nmf.py` | Preamble records (Version, Mode, Via, Encoding, UpgradeRequest, EndRecord, …) |
| `protocol2xml.py` | Binary record to XML fragment conversion |
| `tools/work/proxy.py` | Capture / replay tool for debugging (outside the runtime, moved to `tools/work/`) |
| `stream/socket.py` | Buffered wrapper around the TCP socket |
| `stream/gssapi.py` | GSSAPI initiator plus the server GENSEC acceptor; Samba imports stay lazy and server-only |

This is the layer that speaks "the wire". Above it, payloads are XML.

### 2. `src/wcf/` — WCF binary encoding

Implements [MS-NBFX] (.NET Binary Format: XML Data Structure).

| File | Role |
|---|---|
| `xml2records.py` | XML text → sequence of binary records (outbound); the record for each text comes from `src/nbfx/` |
| `records/` | Binary records → XML text (inbound) |
| `dictionary.py` | Static Microsoft dictionary (prefixes known strings on 1 byte) |
| `datatypes.py` | WCF primitive types (Int32TextRecord, DatetimeTextRecord, GuidTextRecord, …) |
| `html_parser.py` / `html_parse_error.py` | SAX-like parser used to build the records from the application XML |

Everything that leaves the dispatcher is **plain SOAP XML**; this layer compresses it into WCF binary before sending.

`src/nbfx/` is ours, not vendored, and is held to the §6.1 norms: it picks the text
record for each text. A typed record (`TrueText`, `Int16Text`, `UuidText`,
`DateTimeText`, …) is used only when the characters it stands for under [MS-NBFX]
2.2.3 are exactly the text; any other text travels as characters. See
[03-protocole.md](03-protocole.md#wcf-binary-xml-ms-nbfx).

### 3. ADWS logic — `classes/<phase>/` + `src/<phase>/`

The in-house application core, organised **by protocol phase** (see
[03-protocole.md](03-protocole.md)). Each phase has a folder of the same name in
**two mirror trees**: `classes/<phase>/` holds the **classes** (one file = one
class), `src/<phase>/` holds the **class-free code** of the same phase
(constants, functions, routing tables, singletons). `src/nettcp/`
(NMF framing + GSSAPI) and `src/wcf/` (WCF binary encoding) are vendored
third-party code, integrated under `src/` but excluded from the §6.1 norms (see `pyproject.toml`).

| Phase (folder) | `classes/<phase>/` (one class per file) | `src/<phase>/` (non-classes) |
|---|---|---|
| `server` | `config`, `server`, `connection`, `protocol`, `service_context` | — |
| `soap` | `soap_envelope` | `namespaces` |
| `parsing` | `context`, `body_parser`, `attribute_parser`, `controls_parser`, `filter_parser`, `fsmo_move_request` | — |
| `serialization` | `object_projector`, `xml_renderer`, `value_codec`, `ldb_value`, `ca_elements`, `constructed_attrs`, `dc/domain/group_serializer`, `name_formats`, `syntaxes`, `schema_syntaxes` | `value_special`, `name_filters`, `name_renderers`, `syntax_constants`, `schema_syntax_table` |
| `handlers` | `dispatcher`, `handler_registry`, `base` + one file per action | `handler_routing` |
| `enumeration` | `enumeration_registry`, `enumeration_context`, `subscription_cache` | `enumeration`, `subscription_id`, `subscription_registry` |
| `directory` | `samba_db`, `ldap_attr_builder`, `ldap_session_pool`, `schema_cache`, `domain_loader`, `principal_loader`, `instance_index`, `quota_ledger`, `reservation_lease`, `fsmo_role_state`, `fsmo_role_writer`, `fsmo_role_move` | `fsmo_roles`, `schema_syntax_reader` |
| `faults` | `exceptions`, `faults`, `typed_faults`, `custom_action_details`, `fsmo_faults`, `fsmo_move_error` | `fault_codes`, `ldap_win32` |

`dispatcher` receives a `Record`, parses it into a `RequestContext`, routes it to
the right handler and encodes the response; `parsing/` splits the XML fragments;
`serialization/` renders AD objects according to their LDAP syntax, which it
takes from the schema (see [04-handlers.md](04-handlers.md#ldapsyntax-attribute--enumeration-name-never-an-oid)). SDDL
scrubbing (`nTSecurityDescriptor`) is not wired up yet.

### 4. `classes/handlers/` — One action = one file

One file per SOAP action. They all inherit from `BaseHandler` and expose `handle(context: RequestContext) → str` (the response XML).

See [04-handlers.md](04-handlers.md) for the complete list.

### 5. `classes/server/server.py` + `classes/server/connection.py` + `classes/server/protocol.py`

| File | Role |
|---|---|
| `server.py` | `socketserver.ForkingTCPServer` listening on 9389/tcp |
| `connection.py` | For each connection: preamble → GSSAPI upgrade → **identity** → message loop |
| `deadline_socket.py` | The connection's read timeouts: per read and handshake deadline, then the idle timeout |
| `config.py`, `server_config.py` | Settings read at start from the configuration file, validated there |
| `identity.py` | The authenticated session, or a refusal. Never a fallback |
| `protocol.py` | State machine for the NMF protocol phases: each phase logs its header and hands over |
| `preamble_phase.py`, `security_phase.py`, `message_phase.py` | One phase each: the preamble records, the upgrade check and the GSSAPI negotiation, the request loop |
| `phase_guard.py` | Turns an error inside a phase into a refused connection, letting an over-limit length through to be logged as such |

> **Important:** every request runs as the principal that authenticated it. `SambaDB` is opened with that session and with no other; there is no default and no fallback. The one place that hands a SYSTEM session to a caller is `classes/directory/maintenance.py`, and its callers are the DC diagnostic in `tools/` and the test fixtures — none of them a remote request. `tests/unit/test_system_session_is_local_only.py` holds that shape: it fails if any file under `classes/` or `src/` outside a declared allowlist so much as names `system_session`. That allowlist has two entries. The second is `classes/server/server.py`, whose start-up backend check calls `system_session()` directly to prove the Samba modules load; it discards the result, opens no directory, and runs once before the listener accepts anything. Running as the caller is not the same as full ACL enforcement: **writes** are evaluated against that principal by Samba's local `acl` module, but **reads are not attribute-filtered**, because `acl_read` runs in Samba's LDAP frontend and not on a directly opened local `SamDB`. See [#17](https://github.com/HardenSamba/Harden-Box-For-Samba-AD-ADWS/issues/17).

> **Important:** `ForkingTCPServer` means that **each connection is a separate process**. Any resource (the `SamDB` cache, the WCF dictionaries) must be opened **inside the handler**, not at module level, otherwise it is shared between forks and the locks break.

## Flow of a request

Example: `Get-ADUser Administrator`.

1. **On the Windows side** — The `ActiveDirectory` module opens a `net.tcp` connection to `samba.local:9389`.
2. **Preamble (Phase 1)** — `VersionRecord`, `ModeRecord`, `ViaRecord`, `KnownEncodingRecord`, `UpgradeRequestRecord` are sent in sequence. The server reads them in `classes/server/preamble_phase.py`, which logs each one and checks only that it is a preamble record.
3. **Security (Phase 2)** — The client switches to a TLS-like mode through GSSAPI. Several `update()` round trips take place until a Kerberos context is obtained. From that point on, every message is sealed (`wrap` / `unwrap`).
4. **Identity** — `classes/server/identity.py` reads the authenticated session off the negotiated context (`GENSECStream.session_info()`, i.e. `gensec.Security.session_info()`), which is the only place the caller exists once the handshake is over: the stream carries bytes from then on, and no request repeats who sent it. A negotiation that produced no session ends the connection here. Nothing is dispatched without one.
5. **SOAP message** — The client sends a WCF binary payload.
6. **Decoding** — `nettcp` reads the record and extracts the encrypted payload, GSSAPI decrypts it, and `src/wcf/xml2records.py` turns it into XML text.
7. **Routing** — `RequestContext.from_xml(xml)` extracts the action (`http://schemas.xmlsoap.org/ws/2004/09/transfer/Get`), the message ID and the target DN. `HandlerRegistry.resolve()` returns `GetHandler`.
8. **Execution** — `GetHandler.handle()` calls `samba.samdb.search()` and formats the result depending on whether the request is in **WS-Transfer** mode (a single `<addata:user>...</addata:user>`) or **IMDA** mode (each attribute in its own `<da:PartialAttribute>`).
9. **Response encoding** — SOAP XML → WCF records → GSSAPI-sealed bytes → Net.tcp frame.
10. **On the Windows side** — `Get-ADUser` receives the object, deserialises it and displays it.

Every server-side error is converted into a **SOAP fault** by the dispatcher (with `<a:Action>` and `<a:RelatesTo>` referring back to the original `MessageID`; without them, PowerShell ignores the response).

## Design decisions

### Why `ForkingTCPServer`?

Samba's `python3-samba` is **not thread-safe** (its internal C structures do not support concurrent access). Forking gives complete isolation per request. The cost is one fork per connection, which is acceptable because PowerShell clients reuse the connection across several cmdlets.

A connection therefore lives as long as its client keeps it busy, within three limits, all in `classes/server/connection.py` and `classes/server/deadline_socket.py`.

- **Each read of the handshake: 10 seconds** (`HANDSHAKE_TIMEOUT`), so that a peer which connects and goes silent frees its process soon.
- **The handshake as a whole: 30 seconds from the connection** (`HANDSHAKE_DEADLINE`), for the preamble and the security negotiation together. `DeadlineSocket` gives each read the 10 seconds or what is left of the 30, whichever is shorter, and the read that reaches the deadline ends the connection with `the client did not authenticate within 30 seconds` in the log. Up to 1.0.4 only the per-read limit existed, so a peer that sent a byte every few seconds kept its process indefinitely (deduced from the code, then reproduced over a socket pair: `tests/unit/test_handshake_deadline.py` fails without the deadline). 30 seconds is the default of WCF's [`ChannelInitializationTimeout`](https://learn.microsoft.com/en-us/dotnet/api/system.servicemodel.channels.connectionorientedtransportbindingelement.channelinitializationtimeout), the time a net.tcp connection has to authenticate; a Windows client authenticates in well under a second.
- **An authenticated session's silence: 5 minutes by default** (`ADWS_IDLE_TIMEOUT` in the configuration file, `ServerConfig.timeout`, 1 to 86400 seconds). Authentication lifts the deadline; then the server sends an NMF End record once the client has been silent that long, closes, and the child exits with the enumeration contexts it held. A WCF service ends an idle session the same way, after its binding's [`receiveTimeout`](https://learn.microsoft.com/en-us/dotnet/api/system.servicemodel.channels.binding.receivetimeout), 10 minutes by default; 5 minutes here bounds what idle sessions cost, about 35 MB of memory each on a lab controller (measured).

The server runs at most `ADWS_MAX_CONNECTIONS` children at once, 40 by default (1 to 1000; `ForkingMixIn.max_children`, set from `ServerConfig.max_connections`). While that many connections are open, idle or not, it accepts no new one until one of them ends: an unauthenticated one within 30 seconds, an authenticated one at the latest `ADWS_IDLE_TIMEOUT` after its last request (deduced from the code, not reproduced; see [troubleshooting § 12](06-depannage.md#12-new-connections-hang-while-other-sessions-are-open)). Up to 1.0.4 the cap was the `socketserver` default of 40 and could not be changed, and the `max_connections` setting of 128 was read by nothing; the default stays 40 so that an installation that sets nothing forks no more than before. A value of either variable outside its range stops the service at start, with the variable named in the error.

Up to 1.0.3 the 10 seconds applied to the whole connection. Observed with the SambaAD PowerShell module, which keeps its connection between cmdlets: a cmdlet run more than 10 seconds after the previous one failed with `Broken pipe`, and a search whose next page was asked for more than 10 seconds later failed with `Invalid or expired enumeration context`.

### Why parse SOAP XML rather than generate and parse WCF records directly?

Textual SOAP stays **readable and debuggable**. The `src/wcf/` layer is a reversible encoder/decoder: everything can be logged as XML. The CPU cost of the round trip is negligible compared to network and LDB time.

### Why one file = one handler?

Readability, isolation, and a project rule: **5 functions max per file, one class max per file**. Adding a new SOAP action then becomes mechanical (see [04-handlers.md](04-handlers.md)).

### Why separate IMDA and WS-Transfer modes?

The `ActiveDirectory` PowerShell module sends Get requests in **two forms depending on the version**:

- **WS-Transfer**: the envelope is `<addata:user>` containing all the attributes (compact response).
- **IMDA** (Identity Management Directory Access): the envelope is `<da:BaseObjectSearchResponse>` with one `<da:PartialAttribute>` per attribute.

The detection lives in `classes/parsing/context.py` (`is_imda`), and each handler picks the matching rendering.

## Password change with the old password

`Set-ADAccountPassword` with the old and the new password reaches
`ChangePassword` ([`change_password.py`](../classes/handlers/change_password.py)), which removes
the old `unicodePwd` and adds the new one in one modify, on the caller's own connection, so
Samba's `acl` module checks the caller's *User-Change-Password* right and `password_hash` checks
the old password, the history, the complexity and the minimum age.

On that path (a user change, not a reset, with no password-change control from SAMR),
`password_hash` writes an authentication-log entry for the change, with the client address it
reads from the connection's `remoteAddress` opaque. Samba's LDAP server sets that opaque on its
own connections; a local `SamDB` has none, and up to 1.0.2 every change failed with
`Failed to obtain remote address for the LDAP client while changing the password`.

The handler therefore sets `remoteAddress` to a string before the modify. Python cannot build the
`tsocket_address` Samba expects, and a string is not one: Samba 4.22 reads the opaque with
`talloc_get_type()`, which returns NULL for it, so the change proceeds and the authentication log
records it with no client address (`NULL` in the text log, `null` in the JSON one). Every other
reader of that opaque in Samba 4.22 (`audit_log`, `group_audit_log`, `rootdse`) uses
`talloc_get_type()` as well and treats it as absent. This reading of Samba's sources is ours, not
a documented interface: check it again when moving to another Samba release.

## Known limitations

- **Inter-domain and inter-forest trusts** are not supported (the code assumes a single local domain).
- **Binary attributes** are partially supported (the most common ones, `objectGUID`, `objectSid` and `nTSecurityDescriptor`, work; custom binary attributes from schema extensions are rendered as raw base64).
- **Extended LDAP pagination**: client-side `PagedResults` controls are accepted, but the server performs a single full `search()` and paginates in the handler.
- **Exotic LDAP filters**: extended operators such as `1.2.840.113556.1.4.804` (LDAP_MATCHING_RULE_BIT_OR) are supported; undocumented ones may not be (see `classes/parsing/filter_parser.py`).

## Further reading

- [02-installation.md](02-installation.md) — how to deploy
- [03-protocole.md](03-protocole.md) — NMF / WCF / SOAP details
- [04-handlers.md](04-handlers.md) — how to add an action
