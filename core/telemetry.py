import json
import os
import sys

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.propagate import inject
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from core.config import GATEWAY_HEADERS

provider = TracerProvider(resource=Resource.create({"service.name": "ogryzok-agent"}))
endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
if endpoint:
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=5)))
tracer = provider.get_tracer(__name__)


def log_event(event: str, **fields: object) -> None:
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        fields["trace_id"] = f"{context.trace_id:032x}"
    print(json.dumps({"event": event, **fields}, ensure_ascii=False), file=sys.stderr)


def gateway_headers() -> dict[str, str]:
    headers = GATEWAY_HEADERS.copy()
    inject(headers)
    return headers
