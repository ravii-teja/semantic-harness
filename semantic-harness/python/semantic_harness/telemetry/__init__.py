"""
Telemetry and observability module for Semantic Harness.

Includes Prometheus metrics collection and OpenTelemetry SDK-bridged tracing.
"""

from semantic_harness.telemetry.metrics import MetricsCollector, get_metrics_collector
from semantic_harness.telemetry.tracing import (
    HAS_OTEL_API,
    GenAIAttributes,
    SemanticTracer,
    Span,
    configure_otlp_exporter,
    get_tracer,
)

__all__ = [
    "GenAIAttributes",
    "HAS_OTEL_API",
    "MetricsCollector",
    "SemanticTracer",
    "Span",
    "configure_otlp_exporter",
    "get_metrics_collector",
    "get_tracer",
]
