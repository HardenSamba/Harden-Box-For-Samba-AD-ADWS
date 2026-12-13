from base64 import b64decode
from typing import Any, Dict, List, Optional

from src.soap.namespaces import AD, DA

NS = {"ad": AD, "da": DA}

LDB_CONTROL_BY_OID = {
    "1.2.840.113556.1.4.319": "paged_results",
    "1.2.840.113556.1.4.473": "server_sort",
    "1.2.840.113556.1.4.474": "sort_resp",
    "1.2.840.113556.1.4.529": "extended_dn",
    "1.2.840.113556.1.4.801": "sd_flags",
    "1.2.840.113556.1.4.805": "tree_delete",
    "1.2.840.113556.1.4.521": "crossdom_move_target",
    "1.2.840.113556.1.4.417": "show_deleted",
    "1.2.840.113556.1.4.1413": "permissive_modify",
    "1.2.840.113556.1.4.1339": "domain_scope",
    "1.2.840.113556.1.4.2065": "show_deactivated_link",
    "1.2.840.113556.1.4.1504": "asq",
    "1.2.840.113556.1.4.2064": "show_recycled",
    "2.16.840.1.113730.3.4.2": "manageDSAIT",
    "1.2.840.113556.1.4.1338": "verify_name",
    "1.2.840.113556.1.4.841": "dirsync",
}

VISIBILITY_CONTROLS = frozenset(("show_deleted", "show_recycled", "show_deactivated_link"))
# Controls always passed as non-critical: Samba only looks for them, so a
# critical one makes ldb refuse the operation ("Unsupported critical extension").
NON_CRITICAL_CONTROLS = frozenset(("show_deactivated_link",))


# Reads the ad:controls of a request and turns them into LDB control strings.
class ControlsParser:

    # Returns the OID, criticality and value of every ad:control of the request.
    @classmethod
    def parse(cls, root: Any) -> List[Dict[str, Any]]:
        controls: List[Dict[str, Any]] = []
        for elem in root.findall(".//ad:controls/ad:control", NS):
            entry = cls._read_one(elem)
            if entry:
                controls.append(entry)
        return controls

    # Returns the LDB form of the controls this server knows, in request order.
    @classmethod
    def to_ldb(cls, root: Any) -> List[str]:
        out: List[str] = []
        for ctrl in cls.parse(root):
            translated = cls._translate(ctrl)
            if translated:
                out.append(translated)
        return out

    # Builds a single-object read's controls: the fixed SD read plus the
    # client's deleted/recycled/deactivated-link visibility controls.
    @staticmethod
    def for_object_read(client: Optional[List[str]]) -> List[str]:
        shown = [c for c in client or [] if c.split(":", 1)[0] in VISIBILITY_CONTROLS]
        return ["sd_flags:1:0"] + shown

    # Reads one ad:control element; None when it names no OID.
    @staticmethod
    def _read_one(elem: Any) -> Optional[Dict[str, Any]]:
        oid = elem.get("type") or elem.get("OID")
        if not oid:
            return None
        critical = (elem.get("criticality") or "false").lower() == "true"
        value_elem = elem.find("ad:controlValue", NS)
        raw = value_elem.text if value_elem is not None else None
        return {"oid": oid.strip(), "critical": critical, "value": raw}

    # Returns "name:criticality[:value]" for a known control, else None.
    @staticmethod
    def _translate(ctrl: Dict[str, Any]) -> Optional[str]:
        name = LDB_CONTROL_BY_OID.get(ctrl["oid"])
        if not name:
            return None
        critical = ctrl["critical"] and name not in NON_CRITICAL_CONTROLS
        criticality = "1" if critical else "0"
        if not ctrl["value"]:
            return f"{name}:{criticality}"
        try:
            decoded = b64decode(ctrl["value"]).decode("utf-8", errors="ignore")
            decoded = decoded.replace(":", "").strip()
        except Exception:
            decoded = ""
        return f"{name}:{criticality}:{decoded}" if decoded else f"{name}:{criticality}"
