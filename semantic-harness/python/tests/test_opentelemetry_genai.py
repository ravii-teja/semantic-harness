"""Tests for OpenTelemetry GenAI Semantic Conventions (SH-014)."""
from __future__ import annotations

from semantic_harness.telemetry import GenAIAttributes, SemanticTracer


def test_span_record_procedural_decision():
    tracer = SemanticTracer(service_name="test-harness")
    with tracer.span("execute_task") as span:
        span.record_procedural_decision(
            reused=True,
            procedure_id="proc_invoice_123",
            tenant_id="tenant_acme",
            side_effect="pure",
            status="reused",
            tokens_bypassed=450,
            cost_avoided_usd=0.0045,
        )

    spans = tracer.get_spans()
    assert len(spans) == 1
    attrs = spans[0].attributes
    assert attrs[GenAIAttributes.SYSTEM] == "semantic-harness"
    assert attrs[GenAIAttributes.DECISION_REUSED] is True
    assert attrs[GenAIAttributes.PROCEDURE_ID] == "proc_invoice_123"
    assert attrs[GenAIAttributes.PROCEDURE_TENANT_ID] == "tenant_acme"
    assert attrs[GenAIAttributes.PROCEDURE_SIDE_EFFECT] == "pure"
    assert attrs[GenAIAttributes.TOKENS_BYPASSED] == 450
    assert attrs[GenAIAttributes.COST_AVOIDED_USD] == 0.0045


def test_span_record_rejection_and_verification():
    tracer = SemanticTracer(service_name="test-harness")
    with tracer.span("execute_task_rejected") as span:
        span.record_procedural_decision(
            reused=False,
            procedure_id="proc_mutating_999",
            status="permission_denied",
            rejection_reason="Automated promotion rejected for non-idempotent write",
        )
        span.record_verification_evidence(
            passed=False,
            holdouts_count=5,
            adversarial_passed=False,
        )

    spans = tracer.get_spans()
    attrs = spans[0].attributes
    assert attrs[GenAIAttributes.DECISION_REUSED] is False
    assert attrs[GenAIAttributes.DECISION_STATUS] == "permission_denied"
    assert "Automated promotion rejected" in attrs[GenAIAttributes.DECISION_REASON]
    assert attrs[GenAIAttributes.VERIFIER_PASSED] is False
    assert attrs[GenAIAttributes.VERIFIER_HOLDOUTS] == 5
    assert attrs["gen_ai.verifier.adversarial_passed"] is False
