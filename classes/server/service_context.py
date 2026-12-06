import threading
from typing import Any

from classes.directory.instance_index import InstanceIndex
from classes.directory.ldap_session_pool import LdapSessionPool
from classes.directory.quota_ledger import QuotaLedger
from classes.serialization.schema_syntaxes import SchemaSyntaxes


# The state one server process shares across its handlers: quotas, the
# directory instances, the LDAP session pool and the schema's syntaxes.
class ServiceContext:

    _instance: "ServiceContext | None" = None
    _lock = threading.Lock()

    # Builds the shared state; nothing in it opens the directory yet.
    def __init__(self, logger: Any) -> None:
        self.logger = logger
        self.quotas: Any = QuotaLedger()
        self.instances: InstanceIndex = InstanceIndex()
        self.session_pool: Any = LdapSessionPool(logger)
        self.schema_syntaxes: SchemaSyntaxes = SchemaSyntaxes(logger)

    # The process's one context, created on first use.
    @classmethod
    def get(cls, logger: Any) -> "ServiceContext":
        with cls._lock:
            if cls._instance is None:
                cls._instance = ServiceContext(logger)
            return cls._instance
