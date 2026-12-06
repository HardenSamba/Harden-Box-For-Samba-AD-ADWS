"""The Samba AD domain the service is attached to."""

from dataclasses import dataclass
from typing import Optional


# The administrator account and the realm of the domain, when given.
@dataclass
class SambaConfig:
    admin_user: Optional[str] = None
    admin_password: Optional[str] = None
    realm: Optional[str] = None
