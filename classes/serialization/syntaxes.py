from typing import TYPE_CHECKING, Any, Optional

from src.serialization.syntax_constants import (
    FALLBACK_SYNTAXES,
    NAME_OVERRIDES,
    SYNTAX_NAME_UNICODE,
)

if TYPE_CHECKING:
    from classes.serialization.schema_syntaxes import SchemaSyntaxes


# Names each attribute's [MS-ADDM] 2.3.4 syntax: the fixed overrides first,
# then the schema, then the fallback lists, then UnicodeString.
class SyntaxRegistry:

    # Takes the per-process schema syntaxes and the directory to read them
    # through; without both, only the overrides and the fallback lists apply.
    def __init__(self, schema: Optional["SchemaSyntaxes"] = None,
                 directory: Any = None) -> None:
        self.schema = schema
        self.directory = directory

    # The LdapSyntax token of the attribute, which also decides how its
    # values are written.
    def ldap_syntax_name_for(self, attr_name: str) -> str:
        lowered = attr_name.lower()
        override = NAME_OVERRIDES.get(lowered)
        if override is not None:
            return override
        from_schema = self._from_schema(lowered)
        if from_schema is not None:
            return from_schema
        return FALLBACK_SYNTAXES.get(lowered, SYNTAX_NAME_UNICODE)

    # The syntax the schema gives the attribute, when there is a schema to ask.
    def _from_schema(self, lowered: str) -> Optional[str]:
        if self.schema is None or self.directory is None:
            return None
        return self.schema.lookup(lowered, self.directory)
