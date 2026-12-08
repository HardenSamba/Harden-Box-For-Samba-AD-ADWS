"""How one FSMO role reaches the DC serving the request ([MS-ADCAP] 3.4.4.6)."""
from typing import Any, Optional

from src.directory.fsmo_roles import PDC_EMULATOR

from classes.faults.fsmo_move_error import DIRECTORY, PDC_REFUSAL, UNWILLING, FsmoMoveError


# Moves a role to this DC: a transfer first, then, only when the request
# allows it and the transfer failed, a seizure, as samba-tool fsmo seize does.
class FsmoRoleMove:

    # Takes the reader of the role objects and the writer that moves them.
    def __init__(self, state: Any, writer: Any) -> None:
        self.state = state
        self.writer = writer

    # Moves the role and answers whether it was seized. A role this DC already
    # holds is transferred all the same, which Samba answers without a change.
    def run(self, role: str, seize: bool) -> bool:
        self._refuse_on_rodc(role)
        role_dn: str = self.state.role_dn(role)
        owner: Optional[str] = self.state.owner(role_dn)
        failure = self._transfer(role, role_dn, owner)
        if failure is None:
            return False
        if not seize or self.state.is_own(owner):
            raise failure
        self.writer.seize(role, role_dn)
        return True

    # Refuses before any write on a read-only DC, which holds no role.
    def _refuse_on_rodc(self, role: str) -> None:
        if not self.state.is_rodc():
            return
        kind = PDC_REFUSAL if role == PDC_EMULATOR else UNWILLING
        raise FsmoMoveError(
            f"A read-only domain controller cannot hold the {role} role.", kind)

    # Has this DC take the role from its owner. Answers None once this DC holds
    # it, otherwise why the transfer failed; with no owner, it is not tried.
    def _transfer(self, role: str, role_dn: str, owner: Optional[str]) -> Optional[Exception]:
        if owner is None:
            return FsmoMoveError(
                f"Cannot transfer, no DC assigned to the {role} role. "
                "Try 'seize' instead.", DIRECTORY)
        try:
            self.writer.transfer(role)
        except Exception as error:
            return error
        return self._confirmed(role, role_dn)

    # Answers None when the role object names this DC after the transfer,
    # otherwise the failure of a transfer that changed nothing.
    def _confirmed(self, role: str, role_dn: str) -> Optional[Exception]:
        owner: Optional[str] = self.state.owner(role_dn)
        if self.state.is_own(owner):
            return None
        return FsmoMoveError(
            f"The transfer of the {role} role reported success, but its owner "
            f"is still {owner}.", DIRECTORY)
