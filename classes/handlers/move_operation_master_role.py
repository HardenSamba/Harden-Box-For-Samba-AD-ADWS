from src.soap.namespaces import CUSTOM_ACTIONS

from classes.directory.fsmo_role_move import FsmoRoleMove
from classes.directory.fsmo_role_state import FsmoRoleState
from classes.directory.fsmo_role_writer import FsmoRoleWriter
from classes.faults.fsmo_faults import FsmoFaults
from classes.handlers.base import BaseHandler
from classes.parsing.context import RequestContext
from classes.parsing.fsmo_move_request import FsmoMoveRequest


# Handles the MS-ADCAP MoveADOperationMasterRole action (3.4.4.6): moves a FSMO
# role to the DC serving the request, as the caller, and says if it was seized.
class MoveOperationMasterRoleHandler(BaseHandler):

    REPLY_ACTION = f"{CUSTOM_ACTIONS}/TopologyManagement/MoveADOperationMasterRoleResponse"

    # Transfers the role, seizes it when the request allows and the transfer
    # failed, and answers WasSeized, or the 3.4.4.6.8 fault for the failure.
    def handle(self, context: RequestContext) -> str:
        self.log_request(context)
        try:
            role, seize = FsmoMoveRequest.parse(context.raw_xml or "")
            mover = FsmoRoleMove(FsmoRoleState(self.db), FsmoRoleWriter(self.db))
            was_seized = mover.run(role, seize)
        except Exception as error:
            self.logger.exception("[MoveFSMO] failure")
            return FsmoFaults.fault_for(context.message_id, error)
        self.logger.info(f"[MoveFSMO] {role} held by this DC (seize={seize}, "
                         f"was_seized={was_seized})")
        return self.envelope.wrap(
            self.REPLY_ACTION, context.message_id, self._response(was_seized))

    # The MoveADOperationMasterRoleResponse body (3.4.4.6.2.5).
    @staticmethod
    def _response(was_seized: bool) -> str:
        flag = "true" if was_seized else "false"
        return (
            f'<MoveADOperationMasterRoleResponse xmlns="{CUSTOM_ACTIONS}">'
            f'<WasSeized>{flag}</WasSeized></MoveADOperationMasterRoleResponse>'
        )
