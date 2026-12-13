from typing import List

import ldb
from src.soap.namespaces import WST

from classes.enumeration.pull_controls import visibility_controls
from classes.handlers.base import BaseHandler
from classes.parsing.context import RequestContext

# LDAP_SERVER_TREE_DELETE_OID — sent by Remove-AD* -Recursive to drop subtrees.
_TREE_DELETE_OID = "1.2.840.113556.1.4.805"


# Handles the WS-Transfer Delete action, including recursive subtree deletes
# and deletes of deleted objects (Remove-ADObject -IncludeDeletedObjects).
class DeleteHandler(BaseHandler):

    REPLY_ACTION = f"{WST}/DeleteResponse"

    # Deletes the target object under the tree-delete and visibility controls
    # the request carries.
    def handle(self, context: RequestContext) -> str:
        self.log_request(context)
        dn = context.object_reference
        if not dn:
            return str(
                self.faults.directory_error(
                    context.message_id, "Missing target DN", "InvalidRequest"
                )
            )
        try:
            controls = self._controls(context)
            self.db.db.delete(ldb.Dn(self.db.db, dn), controls)
            self.logger.info(f"[DELETE] Deleted {dn} (controls={controls})")
            return str(self.envelope.wrap(self.REPLY_ACTION, context.message_id, ""))
        except Exception as e:
            self.logger.exception("[DELETE] failure")
            return str(
                self.faults.directory_error(context.message_id, str(e), "DeleteFailed")
            )

    # Returns the tree-delete control when the request asked for recursion, and
    # the client's show_deleted / show_recycled / show_deactivated_link, which
    # let a deleted object be found, and deleting it makes it a recycled object.
    @staticmethod
    def _controls(context: RequestContext) -> List[str]:
        tree = context.raw_xml is not None and _TREE_DELETE_OID in context.raw_xml
        return (["tree_delete:1"] if tree else []) + visibility_controls(context.ldap_controls)
