"""OpenTelemetry setup. Spans always go to a JSONL file; optionally also to Langfuse/any OTLP backend."""
import json
import logging
import os
from pathlib import Path

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)

log = logging.getLogger("telemetry")
_configured = False


class JsonlExporter(SpanExporter):
    def __init__(self, path: Path):
        self.path = path

    def export(self, spans) -> SpanExportResult:
        with open(self.path, "a", encoding="utf-8") as f:
            for s in spans:
                f.write(
                    json.dumps(
                        {
                            "service": s.resource.attributes.get("service.name"),
                            "name": s.name,
                            "trace_id": format(s.context.trace_id, "032x"),
                            "span_id": format(s.context.span_id, "016x"),
                            "parent_id": format(s.parent.span_id, "016x") if s.parent else None,
                            "duration_ms": round((s.end_time - s.start_time) / 1e6, 2),
                            "status": s.status.status_code.name,
                            "attributes": {k: v for k, v in (s.attributes or {}).items()},
                        },
                        default=str,
                    )
                    + "\n"
                )
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def setup_tracing(service_name: str):
    global _configured
    if not _configured:
        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        path = Path(os.getenv("TRACE_FILE", "traces/spans.jsonl"))
        path.parent.mkdir(parents=True, exist_ok=True)
        provider.add_span_processor(SimpleSpanProcessor(JsonlExporter(path)))
        if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

                provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            except ImportError:
                log.warning("OTLP exporter not installed; only writing traces to the JSONL file")
        trace.set_tracer_provider(provider)
        _configured = True
    return trace.get_tracer(service_name)
