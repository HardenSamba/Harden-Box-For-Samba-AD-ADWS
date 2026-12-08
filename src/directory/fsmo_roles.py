from typing import Dict

PDC_EMULATOR: str = "PDCEmulator"
RID_MASTER: str = "RIDMaster"

# The role a request moves when it names none ([MS-ADCAP] 3.4.4.6.2.3).
DEFAULT_FSMO_ROLE: str = PDC_EMULATOR

# The object whose fSMORoleOwner names each role's holder: what a seizure
# writes ([MS-ADCAP] 3.4.4.6.2.3.2), and the paths samba-tool fsmo uses.
FSMO_ROLE_DN_TEMPLATES: Dict[str, str] = {
    PDC_EMULATOR: "{domain_dn}",
    RID_MASTER: "CN=RID Manager$,CN=System,{domain_dn}",
    "InfrastructureMaster": "CN=Infrastructure,{domain_dn}",
    "SchemaMaster": "{schema_dn}",
    "DomainNamingMaster": "CN=Partitions,{config_dn}",
}

# The rootDSE operation that has the DC it is written on take each role from
# its current owner: what a transfer writes ([MS-ADCAP] 3.4.4.6.2.3.1,
# [MS-ADTS] 3.1.1.3.3).
FSMO_BECOME_ATTRS: Dict[str, str] = {
    PDC_EMULATOR: "becomePdc",
    RID_MASTER: "becomeRidMaster",
    "InfrastructureMaster": "becomeInfrastructureMaster",
    "SchemaMaster": "becomeSchemaMaster",
    "DomainNamingMaster": "becomeDomainMaster",
}

FSMO_ROLE_ATTR: str = "fSMORoleOwner"
