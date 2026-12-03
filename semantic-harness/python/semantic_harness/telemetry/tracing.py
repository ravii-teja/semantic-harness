"""
OpenTelemetry-compatible tracing infrastructure for Semantic Harness.

Bridges `SemanticTracer` directly to the official `opentelemetry-api` / `opentelemetry-sdk`
when installed (for OTLP export to Langfuse, Arize Phoenix, Datadog, Grafana, Jaeger),
while maintaining thread-safe in-memory span storage and JSON export.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

try:
    from opentelemetry import trace as otel_trace
    from opentelemetry.trace import Status, StatusCode
    HAS_OTEL_API = True
except ImportError:  # pragma: no cover
    otel_trace = None  # type: ignore[assignment]
    Status = None  # type: ignore[assignment, misc]
    StatusCode = None  # type: ignore[assignment]
    HAS_OTEL_API = False


class GenAIAttributes:
    """OpenTelemetry Semantic Conventions for Generative AI & Procedural Execution (SH-014)."""
    SYSTEM = "gen_ai.system"
    OPERATION_NAME = "gen_ai.operation.name"
    PROCEDURE_ID = "gen_ai.procedure.id"
    PROCEDURE_VERSION = "gen_ai.procedure.version"
    PROCEDURE_TENANT_ID = "gen_ai.procedure.tenant_id"
    PROCEDURE_SIDE_EFFECT = "gen_ai.procedure.side_effect"
    DECISION_REUSED = "gen_ai.decision.reused"
    DECISION_STATUS = "gen_ai.decision.status"
    DECISION_REASON = "gen_ai.decision.rejection_reason"
    TOKENS_BYPASSED = "gen_ai.tokens.bypassed"
    COST_AVOIDED_USD = "gen_ai.cost.avoided_usd"
    LATENCY_SAVED_MS = "gen_ai.latency.saved_ms"
    VERIFIER_PASSED = "gen_ai.verifier.passed"
    VERIFIER_HOLDOUTS = "gen_ai.verifier.holdout_count"
    ISOLATION_SANDBOX = "gen_ai.execution.sandbox"


class Span:
    """Represents a discrete execution span within an agentic pipeline."""

    def __init__(
        self,
        name: str,
        trace_id: str,
        span_id: str,
        parent_id: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
        otel_span: Any = None,
    ) -> None:
        self.name: str = name
        self.trace_id: str = trace_id
        self.span_id: str = span_id
        self.parent_id: Optional[str] = parent_id
        self.start_time: float = time.time()
        self.end_time: Optional[float] = None
        self.status: str = "UNSET"
        self.attributes: Dict[str, Any] = attributes.copy() if attributes else {}
        self.events: List[Dict[str, Any]] = []
        self._otel_span: Any = otel_span

    def set_attribute(self, key: str, value: Any) -> None:
        """Assign a span attribute key-value pair."""
        self.attributes[key] = value
        if self._otel_span is not None:
            try:
                if isinstance(value, (bool, str, int, float)):
                    self._otel_span.set_attribute(key, value)
                else:
                    self._otel_span.set_attribute(key, str(value))
            except Exception:
                pass

    def record_procedural_decision(
        self,
        reused: bool,
        procedure_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        side_effect: Optional[str] = None,
        status: Optional[str] = None,
        rejection_reason: Optional[str] = None,
        tokens_bypassed: int = 0,
        cost_avoided_usd: float = 0.0,
    ) -> None:
        """Record standard OpenTelemetry GenAI procedural execution attributes (SH-014)."""
        self.set_attribute(GenAIAttributes.SYSTEM, "semantic-harness")
        self.set_attribute(GenAIAttributes.DECISION_REUSED, reused)
        if procedure_id:
            self.set_attribute(GenAIAttributes.PROCEDURE_ID, procedure_id)
        if tenant_id:
            self.set_attribute(GenAIAttributes.PROCEDURE_TENANT_ID, tenant_id)
        if side_effect:
            self.set_attribute(GenAIAttributes.PROCEDURE_SIDE_EFFECT, side_effect)
        if status:
            self.set_attribute(GenAIAttributes.DECISION_STATUS, status)
        if rejection_reason:
            self.set_attribute(GenAIAttributes.DECISION_REASON, rejection_reason)
        if tokens_bypassed > 0:
            self.set_attribute(GenAIAttributes.TOKENS_BYPASSED, tokens_bypassed)
        if cost_avoided_usd > 0.0:
            self.set_attribute(GenAIAttributes.COST_AVOIDED_USD, cost_avoided_usd)

    def record_verification_evidence(
        self,
        passed: bool,
        holdouts_count: int,
        adversarial_passed: bool,
    ) -> None:
        """Record verification telemetry on span."""
        self.set_attribute(GenAIAttributes.VERIFIER_PASSED, passed)
        self.set_attribute(GenAIAttributes.VERIFIER_HOLDOUTS, holdouts_count)
        self.set_attribute("gen_ai.verifier.adversarial_passed", adversarial_passed)

    def add_event(self, name: str, attributes: Optional[Dict[str, Any]] = None) -> None:
        """Add an event timestamped to this span."""
        self.events.append({
            "name": name,
            "timestamp": time.time(),
            "attributes": attributes or {},
        })
        if self._otel_span is not None:
            try:
                self._otel_span.add_event(name, attributes=attributes or {})
            except Exception:
                pass

    def finish(self, status: str = "OK") -> None:
        """Mark span complete with status OK or ERROR."""
        self.end_time = time.time()
        self.status = status
        if self._otel_span is not None:
            try:
                if Status is not None and StatusCode is not None:
                    code = StatusCode.OK if status == "OK" else StatusCode.ERROR
                    self._otel_span.set_status(Status(code))
                self._otel_span.end()
            except Exception:
                pass

    @property
    def duration_seconds(self) -> float:
        """Span duration in seconds."""
        end = self.end_time or time.time()
        return max(0.0, end - self.start_time)

    def to_dict(self) -> Dict[str, Any]:
        """Convert span to dictionary."""
        return {
            "name": self.name,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_id": self.parent_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_seconds": self.duration_seconds,
            "status": self.status,
            "attributes": self.attributes,
            "events": self.events,
        }


class SemanticTracer:
    """Thread-safe tracer bridging to official OpenTelemetry API when installed."""

    def __init__(
        self,
        service_name: str = "semantic-harness",
        use_otel_sdk: bool = True,
    ) -> None:
        self.service_name: str = service_name
        self.use_otel_sdk: bool = use_otel_sdk and HAS_OTEL_API
        self._lock = threading.RLock()
        self._spans: List[Span] = []
        self._local = threading.local()
        self._otel_tracer = (
            otel_trace.get_tracer(service_name)
            if self.use_otel_sdk and otel_trace is not None
            else None
        )

    def _get_current_span(self) -> Optional[Span]:
        stack = getattr(self._local, "span_stack", None)
        return stack[-1] if stack else None

    def _push_span(self, span: Span) -> None:
        if not hasattr(self._local, "span_stack"):
            self._local.span_stack = []
        self._local.span_stack.append(span)

    def _pop_span(self) -> Optional[Span]:
        if hasattr(self._local, "span_stack") and self._local.span_stack:
            return self._local.span_stack.pop()
        return None

    def start_span(
        self,
        name: str,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> Span:
        """Start a new span (mirrored to OpenTelemetry SDK if enabled)."""
        with self._lock:
            parent = self._get_current_span()
            trace_id = parent.trace_id if parent else uuid.uuid4().hex
            span_id = uuid.uuid4().hex[:16]
            parent_id = parent.span_id if parent else None

            merged_attrs = {"service.name": self.service_name}
            if attributes:
                merged_attrs.update(attributes)

            otel_span = None
            if self._otel_tracer is not None:
                try:
                    parent_ctx = (
                        otel_trace.set_span_in_context(parent._otel_span)
                        if parent and parent._otel_span is not None and otel_trace is not None
                        else None
                    )
                    otel_span = self._otel_tracer.start_span(
                        name,
                        context=parent_ctx,
                        attributes={
                            k: (v if isinstance(v, (bool, str, int, float)) else str(v))
                            for k, v in merged_attrs.items()
                        },
                    )
                except Exception:
                    otel_span = None

            span = Span(
                name=name,
                trace_id=trace_id,
                span_id=span_id,
                parent_id=parent_id,
                attributes=merged_attrs,
                otel_span=otel_span,
            )
            self._spans.append(span)
            self._push_span(span)
            return span

    @contextmanager
    def span(
        self,
        name: str,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Span]:
        """Context manager to scope a span execution."""
        active_span = self.start_span(name, attributes)
        try:
            yield active_span
            active_span.finish("OK")
        except Exception as exc:
            active_span.set_attribute("error.type", exc.__class__.__name__)
            active_span.set_attribute("error.message", str(exc))
            active_span.finish("ERROR")
            raise
        finally:
            self._pop_span()

    def get_spans(self) -> List[Span]:
        """Return a copy of all recorded spans."""
        with self._lock:
            return list(self._spans)

    def export_json(self) -> str:
        """Export all spans as JSON."""
        with self._lock:
            return json.dumps([s.to_dict() for s in self._spans], indent=2)

    def clear(self) -> None:
        """Clear all recorded spans."""
        with self._lock:
            self._spans.clear()


def configure_otlp_exporter(
    endpoint: str = "http://localhost:4318/v1/traces",
    headers: Optional[Dict[str, str]] = None,
    service_name: str = "semantic-harness",
) -> Any:
    """Configure an OTLP HTTP TracerProvider on the OpenTelemetry SDK."""
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=endpoint, headers=headers or {})
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return provider


_GLOBAL_TRACER: Optional[SemanticTracer] = None
_GLOBAL_TRACER_LOCK = threading.Lock()


def get_tracer(service_name: str = "semantic-harness") -> SemanticTracer:
    """Obtain or initialize the global SemanticTracer singleton."""
    global _GLOBAL_TRACER
    if _GLOBAL_TRACER is None:
        with _GLOBAL_TRACER_LOCK:
            if _GLOBAL_TRACER is None:
                _GLOBAL_TRACER = SemanticTracer(service_name=service_name)
    return _GLOBAL_TRACER
