from typing import Any, Dict, List, Optional, Tuple

import ldb
from src.soap.namespaces import WST

from classes.directory.ldap_attr_builder import LdapAttrBuilder
from classes.directory.rename_target import rename_target
from classes.directory.undelete_request import RENAME_KEYS as _RENAME_KEYS
from classes.directory.undelete_request import UndeleteRequest
from classes.handlers.base import BaseHandler
from classes.parsing.body_parser import BodyParser
from classes.parsing.context import RequestContext


# Handles WS-Transfer Put: restores of deleted objects (Restore-ADObject),
# object renames/moves and ordinary attribute modifies.
class ModifyHandler(BaseHandler):

    REPLY_ACTION = f"{WST}/PutResponse"

    # Restores a deleted object, or applies a rename/move then the attribute changes.
    def handle(self, context: RequestContext) -> str:
        self.log_request(context)
        dn = context.object_reference
        if not dn:
            return str(self.faults.directory_error(
                context.message_id, "Missing target DN", "InvalidRequest"
            ))
        try:
            entries = self._read_entries(context)
            if UndeleteRequest.is_undelete(entries):
                restored = UndeleteRequest(self.db.db, context.ldap_controls).restore(dn, entries)
                self.logger.info(f"[MODIFY] Restored {dn} -> {restored}")
                return self._success(context)
            dn, attrs = self._apply_rename(dn, entries)
            self._modify_attrs(dn, attrs)
            return self._success(context)
        except Exception as e:
            self.logger.exception("[MODIFY] failure")
            return str(
                self.faults.directory_error(context.message_id, str(e), "ModifyFailed")
            )

    # Parses the ModifyRequest (or AddRequest) into attribute change entries.
    @staticmethod
    def _read_entries(context: RequestContext) -> List[Dict[str, Any]]:
        parser = BodyParser(context.raw_xml or "")
        entries: Optional[List[Dict[str, Any]]] = parser.find_modify_request()
        if entries is None:
            entries = parser.find_add_request() or []
        return entries

    # Renames/moves the object when RDN/parent change; returns (dn, other attrs).
    def _apply_rename(self, dn: str,
                      entries: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
        moves = {e["name"].lower(): str(e["values"][0]) for e in entries
                 if e["values"] and e["name"].lower() in _RENAME_KEYS}
        attrs = [e for e in entries if e["name"].lower() not in _RENAME_KEYS]
        if not moves:
            return dn, attrs
        parsed = ldb.Dn(self.db.db, dn)
        new_dn = rename_target(self.db.db, parsed,
                               moves.get(_RENAME_KEYS[0]), moves.get(_RENAME_KEYS[1]))
        self.db.db.rename(parsed, new_dn)
        self.logger.info(f"[MODIFY] Renamed {dn} -> {new_dn}")
        return str(new_dn), attrs

    # Applies the remaining attribute changes as an LDB replace, if any.
    def _modify_attrs(self, dn: str, attrs: List[Dict[str, Any]]) -> None:
        if not attrs:
            return
        msg = LdapAttrBuilder.build_message(
            self.db.db, dn, attrs, default_flag=ldb.FLAG_MOD_REPLACE
        )
        self.db.db.modify(msg)
        self.logger.info(f"[MODIFY] Modified {dn} ({len(attrs)} attrs)")

    # Wraps the empty PutResponse body in a SOAP envelope.
    def _success(self, context: RequestContext) -> str:
        return str(self.envelope.wrap(self.REPLY_ACTION, context.message_id, ""))
