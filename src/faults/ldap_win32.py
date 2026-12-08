"""LDAP result codes and the Win32 errors [MS-ADCAP] 2.2.4.7.7 reports them as."""
from typing import Dict

LDAP_INSUFFICIENT_ACCESS_RIGHTS: int = 0x32
LDAP_UNWILLING_TO_PERFORM: int = 0x35

# The Win32 error ([MS-ERREF] 2.2) of each LDAP result code, from the
# translation table of [MS-ADCAP] product behavior note 12.
LDAP_TO_WIN32: Dict[int, int] = {
    0x00: 0, 0x01: 8224, 0x02: 8225, 0x03: 8226, 0x04: 8227, 0x05: 8229,
    0x06: 8230, 0x07: 8231, 0x08: 8232, 0x09: 299, 0x0A: 8235, 0x0B: 8228,
    0x0C: 8236, 0x0D: 8237, 0x0E: 590610, 0x10: 8202, 0x11: 8204, 0x12: 8238,
    0x13: 8239, 0x14: 8205, 0x15: 8203, 0x20: 8240, 0x21: 8241, 0x22: 8242,
    0x23: 8243, 0x24: 8244, 0x30: 8233, 0x31: 1326, 0x32: 5, 0x33: 8206,
    0x34: 8207, 0x35: 8245, 0x36: 8246, 0x3C: 8261, 0x3D: 8262, 0x40: 8247,
    0x41: 8212, 0x42: 8213, 0x43: 8214, 0x44: 5010, 0x45: 8215, 0x46: 8248,
    0x47: 8249, 0x4C: 8341, 0x50: 31, 0x51: 8250, 0x52: 8251, 0x53: 8252,
    0x54: 8253, 0x55: 1460, 0x56: 8234, 0x57: 8254, 0x58: 1223, 0x59: 8255,
    0x5A: 8, 0x5B: 1225, 0x5C: 8256, 0x5D: 8258, 0x5E: 8257, 0x5F: 234,
    0x60: 8259, 0x61: 8260,
}


# The Win32 error of an LDAP result code. A code the table does not list is
# reported unchanged, as 2.2.4.7.7 asks for a code that is not an LDAP one.
def win32_error(ldap_code: int) -> int:
    return LDAP_TO_WIN32.get(ldap_code, ldap_code)
