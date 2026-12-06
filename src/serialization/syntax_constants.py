from typing import Dict, FrozenSet, Tuple

XSD_STRING: str = "xsd:string"
XSD_BASE64: str = "xsd:base64Binary"

# The LDAPSYN tokens of [MS-ADDM] 2.3.4: the LdapSyntax XML attribute carries
# one of these, NEVER an OID. Windows converts it to an enumeration, so a
# token outside this list would make the real PowerShell client reject the
# response.
SYNTAX_NAME_BOOLEAN: str = "Boolean"
SYNTAX_NAME_ENUMERATION: str = "Enumeration"
SYNTAX_NAME_INTEGER: str = "Integer"
SYNTAX_NAME_LARGE_INTEGER: str = "LargeInteger"
SYNTAX_NAME_ACCESS_POINT: str = "AccessPoint"
SYNTAX_NAME_DN_STRING: str = "DNString"
SYNTAX_NAME_OR_NAME: str = "ORName"
SYNTAX_NAME_DN_BINARY: str = "DNBinary"
SYNTAX_NAME_DN: str = "DSDNString"
SYNTAX_NAME_PRESENTATION_ADDRESS: str = "PresentationAddress"
SYNTAX_NAME_REPLICA_LINK: str = "ReplicaLink"
SYNTAX_NAME_CASE: str = "CaseString"
SYNTAX_NAME_IA5: str = "IA5String"
SYNTAX_NAME_NTSD: str = "NTSecurityDescriptor"
SYNTAX_NAME_NUMERIC: str = "NumericString"
SYNTAX_NAME_OID: str = "ObjectIdentifier"
SYNTAX_NAME_OCTET: str = "OctetString"
SYNTAX_NAME_PRINTABLE: str = "PrintableString"
SYNTAX_NAME_SID: str = "SidString"
SYNTAX_NAME_TELETEX: str = "TeletexString"
SYNTAX_NAME_UNICODE: str = "UnicodeString"
SYNTAX_NAME_UTC_TIME: str = "UTCTimeString"
SYNTAX_NAME_TIME: str = "GeneralizedTimeString"

# [MS-ADDM] 2.3.4 gives these four the XML syntax xsd:base64Binary and every
# other one xsd:string.
BASE64_SYNTAXES: FrozenSet[str] = frozenset((
    SYNTAX_NAME_OCTET, SYNTAX_NAME_SID, SYNTAX_NAME_NTSD, SYNTAX_NAME_REPLICA_LINK,
))
INTEGER_SYNTAXES: FrozenSet[str] = frozenset((
    SYNTAX_NAME_INTEGER, SYNTAX_NAME_LARGE_INTEGER, SYNTAX_NAME_ENUMERATION,
))
TIME_SYNTAXES: FrozenSet[str] = frozenset((SYNTAX_NAME_TIME, SYNTAX_NAME_UTC_TIME))

# The fallback for names the schema does not hold: the rootDSE attributes,
# which [MS-ADDM] 2.3.4 leaves implementation specific, and every attribute
# while the schema could not be read.
INTEGER_ATTRIBUTES: Tuple[str, ...] = (
    "samaccounttype", "useraccountcontrol", "badpwdcount", "logoncount",
    "primarygroupid", "instancetype", "systemflags", "grouptype", "admincount",
    "countrycode", "codepage", "lockoutthreshold", "minpwdlength",
    "msds-user-account-control-computed", "primarygrouptoken",
    "searchflags", "rangelower", "rangeupper", "linkid", "omsyntax",
    "domainreplica", "msds-behavior-version", "msds-keyversionnumber",
    # RootDSE operational attributes and their syntaxes ([MS-ADDM])
    "supportedldapversion", "domainfunctionality", "forestfunctionality",
    "domaincontrollerfunctionality", "msds-portldap", "msds-portssl",
)

BOOLEAN_ATTRIBUTES: Tuple[str, ...] = (
    "issinglevalued", "systemonly", "showinadvancedviewonly",
    "isdeleted", "isrecycled", "ismemberofpartialattributeset",
    "isdefunct", "iscriticalsystemobject",
    "issynchronized", "isglobalcatalogready",
)

DN_ATTRIBUTES: Tuple[str, ...] = (
    "member", "memberof", "manager", "directreports", "managedby",
    "managedobjects", "fsmoroleowner", "ncname", "subrefs",
    "objectcategory", "subschemasubentry",
    # RootDSE naming contexts / service DNs (DSDNString)
    "configurationnamingcontext", "defaultnamingcontext",
    "rootdomainnamingcontext", "schemanamingcontext", "namingcontexts",
    "dsservicename", "servername", "validfsmos",
)

DN_BINARY_ATTRIBUTES: Tuple[str, ...] = ("wellknownobjects", "otherwellknownobjects")

LARGE_INTEGER_ATTRIBUTES: Tuple[str, ...] = (
    "pwdlastset", "lockouttime", "lastlogon", "lastlogoff", "accountexpires",
    "badpasswordtime", "lastlogontimestamp", "creationtime", "ridavailablepool",
    "usnchanged", "usncreated",
    "msds-userpasswordexpirytimecomputed", "highestcommittedusn",
)

BINARY_ATTRIBUTES: Tuple[str, ...] = (
    "objectguid", "schemaidguid", "attributesecurityguid",
    "thumbnailphoto", "userpassword",
    "unicodepwd", "dnsrecord", "logonhours", "parentguid",
    "ms-ds-consistencyguid",
)

GENERALIZED_TIME_ATTRIBUTES: Tuple[str, ...] = (
    "whencreated", "whenchanged", "dscorepropagationdata",
    "createtimestamp", "modifytimestamp", "currenttime",
)

# Each fallback list with the [MS-ADDM] syntax its attributes have.
FALLBACK_LISTS: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (INTEGER_ATTRIBUTES, SYNTAX_NAME_INTEGER),
    (LARGE_INTEGER_ATTRIBUTES, SYNTAX_NAME_LARGE_INTEGER),
    (BINARY_ATTRIBUTES, SYNTAX_NAME_OCTET),
    (GENERALIZED_TIME_ATTRIBUTES, SYNTAX_NAME_TIME),
    (BOOLEAN_ATTRIBUTES, SYNTAX_NAME_BOOLEAN),
    (DN_ATTRIBUTES, SYNTAX_NAME_DN),
    (DN_BINARY_ATTRIBUTES, SYNTAX_NAME_DN_BINARY),
)

# Syntaxes fixed here, which win over the schema: the SIDs and the security
# descriptors, and the rootDSE OID lists the schema does not hold.
NAME_OVERRIDES: Dict[str, str] = {
    "objectsid": SYNTAX_NAME_SID,
    "sidhistory": SYNTAX_NAME_SID,
    "tokengroups": SYNTAX_NAME_SID,
    "tokengroupsglobalanduniversal": SYNTAX_NAME_SID,
    "tokengroupsnogcacceptable": SYNTAX_NAME_SID,
    "ms-ds-creatorsid": SYNTAX_NAME_SID,
    "ntsecuritydescriptor": SYNTAX_NAME_NTSD,
    "msds-allowedtoactonbehalfofotheridentity": SYNTAX_NAME_NTSD,
    "objectclass": SYNTAX_NAME_OID,
    "supportedcontrol": SYNTAX_NAME_OID,
    "supportedcapabilities": SYNTAX_NAME_OID,
    "supportedextension": SYNTAX_NAME_OID,
}

# The fallback lists as one map; a name in two lists takes the later one.
FALLBACK_SYNTAXES: Dict[str, str] = {
    name: syntax for names, syntax in FALLBACK_LISTS for name in names
}
