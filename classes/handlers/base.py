import logging
from abc import ABC, abstractmethod
from typing import Any, Optional

from classes.directory import SambaDB
from classes.faults.faults import FaultBuilder
from classes.faults.typed_faults import TypedFaults
from classes.parsing.context import RequestContext
from classes.serialization.object_projector import ObjectProjector
from classes.serialization.syntaxes import SyntaxRegistry
from classes.serialization.value_codec import ValueCodec
from classes.serialization.xml_renderer import AttributeRenderer
from classes.server.service_context import ServiceContext
from classes.soap.soap_envelope import SoapEnvelope


# The base of every SOAP action handler: the caller's directory connection
# and the serializers that render what it returns.
class BaseHandler(ABC):

    # Wires the lazily opened directory and the renderers. Attribute syntaxes
    # come from the schema, read through this handler's own connection.
    def __init__(self, logger: logging.Logger, session_info: Optional[Any] = None) -> None:
        self.logger = logger
        self.db = SambaDB(logger, session_info=session_info)
        self.service = ServiceContext.get(logger)
        self.syntaxes = SyntaxRegistry(self.service.schema_syntaxes, self.db)
        self.codec = ValueCodec(self.syntaxes)
        self.renderer = AttributeRenderer(self.syntaxes, self.codec)
        self.serializer = ObjectProjector(self.renderer)
        self.envelope = SoapEnvelope
        self.faults = FaultBuilder
        self.typed_faults = TypedFaults

    # Answers one request with the SOAP response it calls for.
    @abstractmethod
    def handle(self, context: RequestContext) -> str:
        ...

    # Logs which object the request is about.
    def log_request(self, context: RequestContext) -> None:
        ref = context.object_reference or "Root DSE"
        self.logger.info(f"[{self.__class__.__name__}] Processing: {ref}")

    # Builds a receiver fault related to the request.
    def build_soap_fault(self, context: RequestContext, message: str) -> str:
        return str(SoapEnvelope.fault(context.message_id, "s:Receiver", message))
