# ADWS handlers

One handler = one file in [classes/handlers/](../classes/handlers/). It processes **a single SOAP action**.

## Catalogue

### WS-Transfer (single object)

| SOAP action | Handler | Typical PowerShell cmdlet |
|---|---|---|
| `…/transfer/Get` | [`get.py`](../classes/handlers/get.py) — `GetHandler` | `Get-ADUser`, `Get-ADRootDSE`, `Get-ADObject` |
| `…/transfer/Put` | [`transfer.py`](../classes/handlers/transfer.py) — `TransferHandler` | `Set-ADUser` (DN-based form), `Rename-ADObject`, `Move-ADObject`, `Restore-ADObject` |
| `…/transfer/Delete` | [`transfer.py`](../classes/handlers/transfer.py) | `Remove-ADUser` |
| `…/transfer/Create` | [`crud.py`](../classes/handlers/crud.py) — `CRUDHandler` | `New-ADUser`, `New-ADGroup` |

> **Group membership writes go through `Put`, not through an action of their own.**
> `IActiveDirectoryAccountManagement` declares six operations and none of them
> adds or removes a member, so `Add-ADGroupMember` and `Remove-ADGroupMember`
> both arrive as `…/transfer/Put` on the *group* DN, carrying
> `<da:ModifyRequest><da:Change Operation="add">` (or `"delete"`) on the
> `member` attribute. Routing is
> [`transfer.py`](../classes/handlers/transfer.py) → `ModifyHandler._modify_attrs`
> ([`modify.py`](../classes/handlers/modify.py)) → `LdapAttrBuilder._flag_for`
> ([`ldap_attr_builder.py`](../classes/directory/ldap_attr_builder.py)), which
> maps `add` → `FLAG_MOD_ADD` and `delete`/`remove` → `FLAG_MOD_DELETE`.
> Covered by `tests/unit/test_group_membership_write_path.py` (parse and
> routing, offline) and `tests/dc/test_member_write_flags.py` (LDB flags).
> A `GroupHandler` registered under the key `Groups` used to sit beside this
> path; it was unreachable by any real client and has been removed
> (see [samba-adws#4](https://github.com/HardenSamba/Harden-Box-For-Samba-AD-ADWS/issues/4)).

### WS-Enumeration (paginated search)

| SOAP action | Handler | Description |
|---|---|---|
| `…/enumeration/Enumerate` | [`enumerate.py`](../classes/handlers/enumerate.py) — `EnumerateHandler` | Starts an enumeration session, runs `samdb.search()`, stores the results under a UUID |
| `…/enumeration/Pull` | [`pull.py`](../classes/handlers/pull.py) — `PullHandler` | Pulls a batch of objects from the UUID context; re-runs the search first when the first Pull brings visibility controls (`show_deleted`, `show_recycled`, `show_deactivated_link`) the Enumerate did not carry, since [MS-WSPELD] puts enumeration controls on Pull |
| `…/enumeration/Release` | [`release.py`](../classes/handlers/release.py) — `ReleaseHandler` | Releases the context on the server side |
| `…/enumeration/Renew` | [`renew.py`](../classes/handlers/renew.py) — `RenewHandler` | Extends the context expiration |
| `…/enumeration/GetStatus` | [`get_status.py`](../classes/handlers/get_status.py) — `GetStatusHandler` | Context status and expiration |

#### The attribute projection depends on the search scope

`EnumerateHandler` resolves a request into one search through
[`enumerate_query.py`](../classes/enumeration/enumerate_query.py), and the
attribute list it hands to LDB depends on that search's scope:

- **Base**: the selection is expanded with every constructed attribute, exactly as
  before. The WS-Transfer Get path ([`get.py`](../classes/handlers/get.py)) is a
  base search too, so `Get-ADUser -Properties tokenGroups` is unaffected.
- **OneLevel and Subtree**: nothing is auto-expanded, and the three attributes a
  directory only serves on a base search are removed even when the client names
  them — `tokenGroups`, `tokenGroupsGlobalAndUniversal`,
  `tokenGroupsNoGCAcceptable`, listed as `BASE_ONLY_ATTRIBUTES` in
  [`constructed_attrs.py`](../classes/serialization/constructed_attrs.py).

Without this, an Enumerate selecting no attribute at all — what a console listing
a container sends, and what `ADWSSearchClient` sends for an empty `--properties`
— asked a subtree search for `tokenGroups`, and Samba failed the whole query
rather than omitting the one attribute:

```
operational_search_post_process failed for attribute 'tokenGroups' -
Cannot provide tokenGroups attribute, this is not a BASE search
(1, 'Indexed and full searches both failed!')
```

The base-scope requirement itself is documented: "Retrieving Token Groups is an
expensive operation on the domain controllers, requiring a BASE scope LDAP query
to return the attribute values for a given security principal object" (AD Schema,
Token-Groups). What no specification settles is what a server does when a wider
search asks for it anyway: [MS-ADTS] section 3.1.1.4.5.19 defines the value and
says nothing about the scope. **Deduction from observed behaviour** (`CLAUDE.md`
section 2): a Windows DC answers with the objects and simply no such attribute,
so a client naming one of the three on a OneLevel or Subtree search now receives
the objects without it instead of a fault.

Every projection also carries `objectClass`, added by `ConstructedAttrs.for_scope`
when the selection omits it, because each Pull item reports its structural class
from that attribute.

The scope word decides the projection *before* anything maps it onto an ldb
constant — only the exact word `Base` is a base search, on both sides. That is
why `enumerate_query.py` sits outside `classes/handlers/`: importing that package
pulls in the directory bindings, and the defect of issue #32 was the wiring, not
the rule, so it has to be pinned by a test that runs anywhere.
[`test_enumerate_query.py`](../tests/unit/test_enumerate_query.py) pins the
wiring, [`test_constructed_attrs.py`](../tests/unit/test_constructed_attrs.py)
the rule.

#### An enumeration context a handler cannot use is answered with a fault

`Pull` answers a request that carries no `wsen:EnumerationContext`, or one the
registry no longer holds, with the same `Invalid or expired enumeration context`
fault that `Renew` and `GetStatus` already return. That includes a context whose
sequence has ended: the `Pull` that answered with `wsen:EndOfSequence` released it,
as WS-Enumeration § 3.2 makes it invalid from then on (see
[03-protocole.md](03-protocole.md#lifetime-of-an-enumeration-context)).

That fault is the one [MS-WSDS] specifies for `Pull`, `Renew` and `GetStatus`
(§ 3.1.4.2.1.2, 3.1.4.3.1.1 and 3.1.4.4.1.1): code `s:Sender`, subcode
`wsen:InvalidEnumerationContext`, action
`http://schemas.xmlsoap.org/ws/2004/09/enumeration/fault`, built by
`FaultBuilder.invalid_enumeration_context`
([`faults.py`](../classes/faults/faults.py)). Its detail is empty, which the
specification allows; the Microsoft service puts an `ad:FaultDetail` there. Up to
samba-adws 1.0.4 the fault had no subcode and the generic WS-Addressing fault
action, so a client could tell it apart only by its reason text.

`Release` faults only on the missing identifier. A context the registry does not
hold — released already, ended by the `Pull` that returned `EndOfSequence`, evicted,
or expired and dropped by the registry — is answered
with an ordinary `ReleaseResponse`, because releasing it is what the client asked
for and it is already done; `release_context`
([`enumeration_registry.py`](../classes/enumeration/enumeration_registry.py))
returns `False` there and the handler does not treat that as an error. `Pull`
cannot be idempotent in the same way: it has nothing to return.

These handlers used to raise instead: over the wire the dispatcher turned that
into an equivalent fault, but a handler driven directly — as
[`tests/dc/test_handlers.py`](../tests/dc/test_handlers.py) does — saw only the
exception. [`05-tests.md`](05-tests.md) states the contract: a handler that needs
a richer request than a bare envelope answers with a fault, and a fault has to
relate to its request too.

### ADWS-specific actions

| Action (URL suffix) | Handler | Associated cmdlet |
|---|---|---|
| `Search` | [`search.py`](../classes/handlers/search.py) | arbitrary IMDA searches |
| `Schema` | [`schema.py`](../classes/handlers/schema.py) | class and attribute introspection |
| `GetADGroupMember` | [`get_ad_group_member.py`](../classes/handlers/get_ad_group_member.py) | `Get-ADGroupMember` |
| `GetADPrincipalGroupMembership` | [`get_ad_principal_group_membership.py`](../classes/handlers/get_ad_principal_group_membership.py) | `Get-ADPrincipalGroupMembership` |
| `GetADPrincipalAuthorizationGroup` | [`get_ad_principal_authorization_group.py`](../classes/handlers/get_ad_principal_authorization_group.py) | `Get-ADPrincipalAuthorizationGroup` (recursive token groups) |
| `SetPassword` | [`set_password.py`](../classes/handlers/set_password.py) | `Set-ADAccountPassword -Reset` |
| `ChangePassword` | [`change_password.py`](../classes/handlers/change_password.py) | `Set-ADAccountPassword` (with the old password) |
| `TranslateName` | [`translate_name.py`](../classes/handlers/translate_name.py) | DN ↔ NT4 ↔ UPN ↔ canonical conversion |
| `GetADDomain` | [`get_ad_domain.py`](../classes/handlers/get_ad_domain.py) | `Get-ADDomain` |
| `GetADDomainController` | [`get_ad_domain_controller.py`](../classes/handlers/get_ad_domain_controller.py) | `Get-ADDomainController` |
| `GetADForest` | [`get_ad_forest.py`](../classes/handlers/get_ad_forest.py) | `Get-ADForest` |
| `GetVersion` | [`get_version.py`](../classes/handlers/get_version.py) | ADWS version number |
| `MoveADOperationMasterRole` | [`move_operation_master_role.py`](../classes/handlers/move_operation_master_role.py) | `Move-ADDirectoryServerOperationMasterRole` (FSMO transfer/seize) |
| `ChangeOptionalFeature` | [`change_optional_feature.py`](../classes/handlers/change_optional_feature.py) | `Enable-ADOptionalFeature` (and the console's *Enable Recycle Bin*): a rootDSE `enableOptionalFeature` modify, `<scope DN>:<feature GUID>`, as the requester; `Disable-ADOptionalFeature` is refused with a fault, since AD cannot disable the Recycle Bin either. Faults ([`optional_feature_faults.py`](../classes/faults/optional_feature_faults.py)): a missing request element or the disable refusal is an `ArgumentError` naming the element (`FeatureId`, `DistinguishedName`, `Enable`); a refusal by the directory is a `DirectoryError` with the LDAP result code as `ErrorCode` and its Win32 translation as `Win32ErrorCode` ([MS-ADCAP] 2.2.4.7), as `MoveADOperationMasterRole` reports it |

#### `MoveADOperationMasterRole` transfers first and seizes only when asked

[MS-ADCAP] 3.4.4.6 moves one FSMO role to the DC that serves the request. The
handler does what `samba-tool fsmo transfer` and `samba-tool fsmo seize` do, as
the caller, so Samba checks the caller's rights on each write:

1. **Request.** `OperationMasterRole` defaults to `PDCEmulator` when absent
   (3.4.4.6.2.3), and `Seize` to false. A value outside the 2.2.5.3 enumeration,
   an empty role, a `Seize` that is not an `xs:boolean`, or a missing request
   body is a Bad Parameter fault, and nothing is read or written.
2. **Read-only DC.** An RODC holds no role. The PDC emulator is refused with the
   3.4.4.6.8.2 fault, any other role with the 3.4.4.6.8.3 one, before any write.
3. **Transfer.** The handler writes the role's rootDSE operation (`becomePdc`
   with the domain SID in binary, otherwise `becomeRidMaster`,
   `becomeInfrastructureMaster`, `becomeSchemaMaster` or `becomeDomainMaster`
   with `1`; 3.4.4.6.2.3.1, [MS-ADTS] 3.1.1.3.3). Samba's rootdse module requires
   an administrator, then has its replication service fetch the role from the
   current owner with a DRS extended operation. Once the write returns, the
   handler reads `fSMORoleOwner` again; it must name this DC's own
   `dsServiceName`, or the transfer counts as failed. A role this DC already
   holds goes through the same write, which Samba answers without a change.
4. **No owner.** A role object that names no owner cannot be transferred.
   Without `Seize` this is refused with samba-tool's message; with it, the role
   is seized at once.
5. **Seizure.** Only when `Seize` is true, the transfer failed, and this DC does
   not already hold the role, the handler replaces `fSMORoleOwner` with its own
   `dsServiceName` in one transaction (3.4.4.6.2.3.2). For the RID master the same
   transaction creates this DC's RID Set; when one exists already, the owner is
   written alone in a new transaction, as samba-tool does.
6. **Response.** `MoveADOperationMasterRoleResponse/WasSeized` is `false` after a
   transfer and `true` after a seizure (3.4.4.6.2.5).

Faults follow 3.4.4.6.8 through
[`fsmo_faults.py`](../classes/faults/fsmo_faults.py): a Bad Parameter is a sender
fault with an `ArgumentError` naming the element; an LDB error is a receiver
fault whose `DirectoryError` carries the LDAP code and its Win32 translation
from the [MS-ADCAP] 2.2.4.7.7 table, except missing rights, which answer the
authorization fault's `Error` and `ShortError`. A failed transfer surfaces as
Samba reports it, usually LDAP 52 (`unavailable`, Win32 8207) with the text
"Failed FSMO transfer: …".

Up to 1.0.6 the handler replaced `fSMORoleOwner` with whichever `nTDSDSA` object
of the forest a subtree search returned first, ignored `Seize` and answered an
empty body. With two DCs, the role could go to the wrong one.

The `Server` header is not checked: the service serves one DC, and the other
custom actions do not check it either.

### Internal CRUD

| File | Role |
|---|---|
| [`create.py`](../classes/handlers/create.py) — `CreateHandler` | Creation logic used by `CRUDHandler` |
| [`modify.py`](../classes/handlers/modify.py) — `ModifyHandler` | Modification logic used by `TransferHandler` (Put). A Put removing `isDeleted` is a restore and goes to [`undelete_request.py`](../classes/directory/undelete_request.py) — `UndeleteRequest` (one modify: `isDeleted` removed, `distinguishedName` replaced, under `show_deleted`). The new parent must be a live object, checked first by a base search without visibility controls ([`live_parent.py`](../classes/directory/live_parent.py)); otherwise the restore is refused with `ERROR_DS_NO_PARENT_OBJECT` (`00002089`), as AD refuses it |
| [`delete.py`](../classes/handlers/delete.py) — `DeleteHandler` | Deletion logic used by `TransferHandler` (Delete): `tree_delete` for `-Recursive`, and the client's `show_deleted` / `show_recycled` / `show_deactivated_link`, so that `Remove-ADObject -IncludeDeletedObjects` deletes a deleted object (which makes it a recycled object) |

## Routing

Action → handler map in [`src/handlers/handler_routing.py`](../src/handlers/handler_routing.py):

```python
ACTION_HANDLER_KEYS = {
    "http://schemas.xmlsoap.org/ws/2004/09/transfer/get":    "Get",
    "http://schemas.xmlsoap.org/ws/2004/09/transfer/create": "Create",
    …
}

HANDLER_FACTORIES = (
    ("Get",         GetHandler),
    ("Enumerate",   EnumerateHandler),
    …
)
```

`HandlerRegistry.resolve(action)`:

1. First looks for an **exact**, case-insensitive match in `ACTION_HANDLER_KEYS`.
2. Failing that, takes the **last segment** of the URL (`http://…/Foo/Bar` → `Bar`) and looks it up in `HANDLER_FACTORIES`.

This is what lets the ADWS-specific actions (Microsoft proprietary URLs) reach the right handler through a simple naming convention.

> **The suffix rule has no allowlist in front of it.** `ADWSDispatcher._invoke`
> hands `context.action` straight to `resolve()`, so *any* action URI whose last
> segment matches a registration key reaches that handler, whatever host or path
> precedes it. A registration key is therefore a public entry point for every
> authenticated caller, not merely a label for the URL Microsoft happens to send.
> Register a key only for a handler you are willing to have reached that way.

## Handler contract

They all inherit from [`BaseHandler`](../classes/handlers/base.py):

```python
class BaseHandler:
    def __init__(self, logger, session_info=None):
        self.logger = logger
        self.session_info = session_info

    def log_request(self, context: RequestContext) -> None: ...

    def handle(self, context: RequestContext) -> str:
        raise NotImplementedError
```

`handle()` must:

1. Read `context.action`, `context.message_id`, `context.base_dn`, `context.ldap_filter`, `context.is_imda`, and so on.
2. Perform the LDB operation through `samba.samdb`.
3. Return a **complete SOAP XML string** (envelope + headers + body).

The dispatcher takes care of:
- serializing XML → WCF records,
- prefixing with `\x00` (the WCF framing byte, **do not forget it**),
- converting exceptions into SOAP faults carrying `<a:RelatesTo>`.

## Adding a new handler

Example: implementing `GetADReplicationFailure`.

### 1. Create the file

`classes/handlers/get_ad_replication_failure.py`:

```python
from .base import BaseHandler
from classes.parsing.context import RequestContext


class GetADReplicationFailureHandler(BaseHandler):
    def handle(self, context: RequestContext) -> str:
        self.log_request(context)
        body = self._build_body(context)
        return self.envelope.wrap(
            context.action + "Response", context.message_id, body)

    def _build_body(self, context: RequestContext) -> str:
        return "<adws:GetADReplicationFailureResponse xmlns:adws='…'/>"
```

> Follow the project rules: **5 functions max, 20 lines max per function, no comments**.

### 2. Export it

In [`classes/handlers/__init__.py`](../classes/handlers/__init__.py):

```python
from .get_ad_replication_failure import GetADReplicationFailureHandler
__all__ = [..., "GetADReplicationFailureHandler"]
```

### 3. Register it

In [`src/handlers/handler_routing.py`](../src/handlers/handler_routing.py):

```python
from classes.handlers import (..., GetADReplicationFailureHandler)

HANDLER_FACTORIES = (
    …
    ("GetADReplicationFailure", GetADReplicationFailureHandler),
)
```

Last-URL-segment routing does the rest: if PowerShell sends `Action=…/GetADReplicationFailure`, the handler is found.

### 4. Test

```powershell
Get-ADReplicationFailure -Server samba.local
```

And watch the logs on the DC:
```bash
sudo journalctl -u samba-adws -f | grep ReplicationFailure
```

## Frequently used helpers

In `classes/` and `src/` (organised by phase):

| Module | When to use it |
|---|---|
| `object_projector.ObjectProjector` | serializes a whole object (`whole_object` = WS-Transfer form / IMDA form b) or the IMDA form a projection (`imda_projection`). Shared by `get.py` and `pull.py` |
| `xml_renderer.AttributeRenderer` | renders a dict of LDB attributes into `<addata:{name} LdapSyntax="…">` (the `wrap_partial` option wraps each attribute in `<da:PartialAttribute>`) |
| `value_codec.ValueCodec` | per-syntax **value** encoding: `TRUE`/`FALSE` for Boolean, decimal text for Integer / LargeInteger / Enumeration, the directory's text for the two time syntaxes, `xsd:base64Binary` for OctetString / SidString / NTSecurityDescriptor / ReplicaLink, text for the rest |
| `syntaxes.SyntaxRegistry` | `ldap_syntax_name_for(attr)`: the [MS-ADDM] 2.3.4 syntax name, which is both the `LdapSyntax` attribute and what drives the value encoding. Each handler's registry reads the schema through `ServiceContext.schema_syntaxes` |
| reading `nTSecurityDescriptor` | comes back as raw `base64Binary`, like the real ADWS; the SDDL codec on the write side is not wired up yet |
| `filter_parser.LdapFilterParser` | RFC 4515 LDAP parser (used mainly in `enumerate.py` and `search.py`) |
| `ldap_attr_builder.LdapAttributeBuilder` | builds LDB objects for Create/Modify |
| `domain_loader.DomainLoader` | cached domain information (DN, NetBIOS, GUID, …) |
| `principal_loader.PrincipalLoader` | `sAMAccountName` ↔ DN ↔ SID resolution |
| `instance_index.InstanceIndex` | AD `wsa:InstanceId` identifiers (`11111111-1111-1111-1111-111111111111`, …) |
| `typed_faults` + `fault_codes` | raise a typed `ADWSException` so that it surfaces with a standard MS code |

## Best practices

- **Always** raise an `ADWSException` (or one of its typed subclasses) rather than a bare `Exception`. The dispatcher will then know how to translate it into a correct SOAP fault.
- **Always** check `context.is_imda` before rendering objects: the wrong wrapper breaks the XML parser on the Windows side and the cmdlet returns `Site distant a fermé le flux`.
- **Always** add `distinguishedName` as an explicit attribute when rendering an object in IMDA (PowerShell requires it as the identity key).
- **Do not open** `SamDB` at module level: the server forks on every connection. Open it inside `handle()` or use `ldap_session_pool`, which handles this.
- For long operations (large enumerations), honour the Pull `MaxElements` limit and store the remainder in `enumeration.EnumerationContext`.

## Serialization wire format

All object serialization goes through `ObjectProjector`. The rules
below reproduce the format expected by the Windows client, as
defined by [MS-ADDM] and confirmed by the observed behaviour of the cmdlets.

### `LdapSyntax` attribute = enumeration name, never an OID

The `LdapSyntax` attribute carries the **LDAPSYN name** [MS-ADDM] 2.3.4 gives
the attribute's syntax: `Boolean`, `Enumeration`, `Integer`, `LargeInteger`,
`AccessPoint`, `DNString`, `ORName`, `DNBinary`, `DSDNString`,
`PresentationAddress`, `ReplicaLink`, `CaseString`, `IA5String`,
`NTSecurityDescriptor`, `NumericString`, `ObjectIdentifier`, `OctetString`,
`PrintableString`, `SidString`, `TeletexString`, `UnicodeString`,
`UTCTimeString`, `GeneralizedTimeString`. Emitting an OID (`2.5.4.3`, …) makes
the conversion to the enumeration fail on the client side: PowerShell **rejects**
the response.
→ `SyntaxRegistry.ldap_syntax_name_for(attr)`, which answers, in this order:

1. **The overrides** (`NAME_OVERRIDES` in `src/serialization/syntax_constants.py`):
   `SidString` for `objectSid`, `sIDHistory`, the `tokenGroups*` and
   `mS-DS-CreatorSID`, `NTSecurityDescriptor` for `nTSecurityDescriptor` and
   `msDS-AllowedToActOnBehalfOfOtherIdentity`, `ObjectIdentifier` for
   `objectClass` and the rootDSE `supported*` lists.
2. **The schema.** [MS-ADTS] 3.1.1.2.2.2 identifies each syntax by the
   `attributeSyntax`, `oMSyntax` and, for `2.5.5.7` and `2.5.5.14`,
   `oMObjectClass` of the `attributeSchema` object;
   `src/serialization/schema_syntax_table.py` holds that table with the
   [MS-ADDM] name of each row. So every Boolean is `Boolean`, the ones no list
   ever named included (`isCriticalSystemObject`,
   `msDS-ExpirePasswordsOnSmartCardOnlyAccounts`, …).
3. **The fallback lists** (`FALLBACK_SYNTAXES`), for names the schema does not
   hold: the rootDSE attributes, and every attribute while the schema cannot
   be read.
4. `UnicodeString`.

The schema is read once per server process, that is once per connection, by
`SchemaSyntaxes` (`classes/serialization/schema_syntaxes.py`), held by
`ServiceContext`: one one-level search of the `attributeSchema` objects under
the schema naming context (`src/directory/schema_syntax_reader.py`), kept for an
hour. It holds no connection of its own: it reads through the `SambaDB` of the
handler that first needs a syntax, which opens lazily in this process (§5 of
`CLAUDE.md`), as the caller. If the read fails, the server logs
`[SCHEMA] attribute syntaxes unreadable, using the fixed lists: …` and keeps
answering from the fallback lists until the hour is up.

In samba-adws 1.0.5 and earlier the syntax came from the fixed lists alone, so
a Boolean they did not name was sent as `UnicodeString` and its value read as a
string, and `objectClassCategory` (an Enumeration) was sent as a Boolean. See
[06-depannage.md](06-depannage.md#15-a-boolean-attribute-reads-as-a-string).

### The value's `xsi:type` = type of the data carried

[MS-ADDM] 2.3.4 gives the XML syntax of each LDAP syntax: `xsd:base64Binary`
for **OctetString, SidString, ReplicaLink and NTSecurityDescriptor**,
`xsd:string` for every other one. `objectSid`, `objectGUID`,
`nTSecurityDescriptor`, `tokenGroups`, `repsFrom`, and so on therefore come out
as `base64Binary` holding **raw** binary (never an SDDL string or a textual
GUID). → `ValueCodec._encode_binary`. A value of a string syntax that is not
UTF-8, or holds a control character XML cannot carry, is sent as
`base64Binary` all the same (`ValueCodec._encode_string`).

> `objectReferenceProperty` is the EPR (a global identifier) → `xsd:string` in
> canonical form. Not to be confused with the `objectGUID` attribute (base64).

### Synthetic attributes in the `ad:` namespace, without `LdapSyntax`

`distinguishedName`, `relativeDistinguishedName`, `objectReferenceProperty`,
`containerHierarchyParent` are rendered as `<ad:{name}><ad:value
xsi:type="xsd:string">…</ad:value></ad:{name}>`: the `ad:` namespace, **without**
`LdapSyntax`. They are filtered out of the normal attribute stream to avoid a
duplicate `<addata:distinguishedName>`. → `ObjectProjector.SYNTHETIC_KEYS`.

### IMDA Get: two forms, depending on the requested `AttributeType` elements

Discriminator: `context.is_imda and context.requested_attributes`
(see [MS-WSTIM], `BaseObjectSearchRequest` operation).

- **Form a** (at least one `AttributeType` requested), `imda_projection`: one
  `<da:PartialAttribute>` **per requested attribute**; `distinguishedName`
  always emitted (synthetic `ad:`). No `<addata:{class}>` wrapper.
- **Form b** (no `AttributeType`): the whole object inside **a single**
  `<da:PartialAttribute>` (`_wrap_imda_object` around `whole_object`).

### WS-Transfer Get and WS-Enumeration Pull items = whole object

`whole_object` produces `<addata:{structuralClass}>` =
`objectReferenceProperty` (when the GUID is known) + attributes + `relativeDistinguishedName`
+ `distinguishedName`. `Pull` items use **exactly** this
form (and not `PartialAttribute` elements). The Pull envelope must declare
`xsd` (the values carry `xsi:type="xsd:…"`).

### RootDSE

`Get-ADRootDSE` goes through WS-Transfer Get → `<addata:top>` +
`objectReferenceProperty = 11111111-1111-1111-1111-111111111111`. The
operational attributes have their own syntaxes (`namingContexts` and the like =
`DSDNString`, `supportedControl` = `ObjectIdentifier`, `currentTime` =
`GeneralizedTimeString`, `highestCommittedUSN` = `LargeInteger`,
`isSynchronized` = `Boolean`, …). [MS-ADDM] 2.3.4 leaves the rootDSE syntaxes
to the implementation, and the schema does not hold them: they come from the
fallback lists in `syntax_constants.py`.
