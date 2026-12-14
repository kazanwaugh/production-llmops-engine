from collections import OrderedDict
from threading import Lock

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult


class LocalSpans(SpanExporter):
    def __init__(self):
        self.spans = OrderedDict()
        self.lock = Lock()

    def export(self, spans):
        with self.lock:
            for span in spans:
                key = f"{span.context.trace_id:032x}"
                self.spans.setdefault(key, []).append({
                    "name": span.name, "id": f"{span.context.span_id:016x}",
                    "parent": f"{span.parent.span_id:016x}" if span.parent else None,
                    "start_ns": span.start_time, "duration_ms": round((span.end_time-span.start_time)/1e6, 3),
                    "attributes": dict(span.attributes),
                })
                self.spans.move_to_end(key)
                while len(self.spans) > 150:
                    self.spans.popitem(last=False)
        return SpanExportResult.SUCCESS

    def get(self, key):
        with self.lock:
            return sorted(self.spans.get(key, []), key=lambda s:s["start_ns"])


def tracing(otlp_url):
    provider=TracerProvider(sampler=ALWAYS_ON, resource=Resource.create({"service.name":"venue-ops"}))
    local=LocalSpans()
    provider.add_span_processor(SimpleSpanProcessor(local))
    if otlp_url:
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_url, timeout=3)))
    return provider.get_tracer("venue-ops"),local,provider
