"""The distinguished name a rename or a move of one object produces."""

from typing import Any, Optional

import ldb


# Builds the target of a modrdn: the relative name sent, or the object's own,
# under the parent sent, or the object's own. Works on parsed names only, so
# the kept half stays escaped (a value holding `+` or `,` survives a move).
def rename_target(db: Any, current: Any, rdn: Optional[str], parent: Optional[str]) -> Any:
    target = ldb.Dn(db, rdn) if rdn else current.copy()
    if not rdn and not target.remove_base_components(len(current) - 1):
        raise ValueError(f"Cannot take the relative name of {current}")
    base = ldb.Dn(db, parent) if parent else current.parent()
    if base is None or len(target) == 0 or len(base) == 0 or not target.add_base(base):
        raise ValueError(f"Cannot place {rdn or current} under {parent or base}")
    if ldb.Dn(db, str(target)) != target:
        raise ValueError(f"{target} is not a valid distinguished name")
    return target
